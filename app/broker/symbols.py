"""
Option symbol resolution utilities.
Converts underlying + strike + option_type + expiry -> Angel One trading symbol + token.
"""
import math
import requests
import json
import os
import threading
from datetime import datetime, date, timedelta
from loguru import logger

_instruments_cache = {}
_cache_lock = threading.Lock()
_cache_date = None


# ── Expiry Utilities ──────────────────────────────────────────────────────────

def _thursday_of_week(ref_date: date) -> date:
    """Return the Thursday of the same week as ref_date."""
    days_ahead = 3 - ref_date.weekday()  # Thursday = 3
    if days_ahead < 0:
        days_ahead += 7
    return ref_date + timedelta(days=days_ahead)


def get_current_weekly_expiry() -> date:
    """Return the current week's Thursday expiry. If today is Thursday, use today."""
    today = date.today()
    thu = _thursday_of_week(today)
    if today > thu:
        # This week's expiry passed, move to next Thursday
        thu = thu + timedelta(weeks=1)
    return thu


def get_next_weekly_expiry() -> date:
    """Return next week's Thursday expiry."""
    current = get_current_weekly_expiry()
    return current + timedelta(weeks=1)


def expiry_from_setting(expiry_type: str) -> date:
    if expiry_type == "next_weekly":
        return get_next_weekly_expiry()
    return get_current_weekly_expiry()


def format_expiry_angel(expiry_date: date) -> str:
    """Format expiry as Angel One expects: DDMMMYYYY e.g. 27JUN2024"""
    return expiry_date.strftime("%d%b%Y").upper()


def format_expiry_short(expiry_date: date) -> str:
    """Short expiry for display: 27-Jun-2024"""
    return expiry_date.strftime("%d-%b-%Y")


# ── Strike Utilities ──────────────────────────────────────────────────────────

def round_to_strike(price: float, gap: int) -> int:
    """Round price to nearest strike gap."""
    return int(round(price / gap) * gap)


def calculate_strike(spot_price: float, selection: str, underlying: str) -> int:
    """
    Convert selection string to actual strike integer.
    selection: ATM | 1 ITM | 2 ITM | 3 ITM | 1 OTM | 2 OTM | 3 OTM
    For a CE: ITM = below spot, OTM = above spot
    For a PE: ITM = above spot, OTM = below spot
    We return the base ATM strike — option_type direction is handled at symbol level.
    """
    from app.config import Config
    gap = Config.STRIKE_GAPS.get(underlying, 50)
    atm = round_to_strike(spot_price, gap)

    strike_map = {
        "ATM": 0,
        "1 ITM": -1,
        "2 ITM": -2,
        "3 ITM": -3,
        "1 OTM": 1,
        "2 OTM": 2,
        "3 OTM": 3,
    }
    offset = strike_map.get(selection, 0)
    # For CE: ITM means lower strike (below spot), OTM = higher strike
    # We compute CE strike here; PE strike is inverse
    return atm + (offset * gap)


def calculate_strike_for_option(spot_price: float, selection: str, underlying: str, option_type: str) -> int:
    """
    Calculate the correct strike for the given option type.
    CE: ITM = strike below spot, OTM = strike above spot
    PE: ITM = strike above spot, OTM = strike below spot
    """
    from app.config import Config
    gap = Config.STRIKE_GAPS.get(underlying, 50)
    atm = round_to_strike(spot_price, gap)

    strike_offsets = {
        "ATM": 0,
        "1 ITM": 1,
        "2 ITM": 2,
        "3 ITM": 3,
        "1 OTM": 1,
        "2 OTM": 2,
        "3 OTM": 3,
    }
    n = strike_offsets.get(selection, 0)
    is_itm = "ITM" in selection or selection == "ATM"

    if option_type == "CE":
        # CE ITM = lower strike, CE OTM = higher strike
        if "ITM" in selection:
            return atm - (n * gap)
        elif "OTM" in selection:
            return atm + (n * gap)
        else:
            return atm  # ATM
    else:  # PE
        # PE ITM = higher strike, PE OTM = lower strike
        if "ITM" in selection:
            return atm + (n * gap)
        elif "OTM" in selection:
            return atm - (n * gap)
        else:
            return atm  # ATM


# ── Instrument File ───────────────────────────────────────────────────────────

INSTRUMENT_URL = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
INSTRUMENT_LOCAL = os.path.join(os.path.dirname(__file__), "instruments.json")


def _download_instruments():
    """Download instrument master from Angel One."""
    try:
        logger.info("Downloading instrument master...")
        resp = requests.get(INSTRUMENT_URL, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        with open(INSTRUMENT_LOCAL, "w") as f:
            json.dump(data, f)
        logger.info(f"Instrument master downloaded: {len(data)} symbols")
        return data
    except Exception as e:
        logger.error(f"Instrument download failed: {e}")
        return []


def _load_instruments() -> list:
    global _instruments_cache, _cache_date

    today = date.today()
    with _cache_lock:
        if _cache_date == today and _instruments_cache:
            return list(_instruments_cache.values())

    # Try local file first
    data = []
    if os.path.exists(INSTRUMENT_LOCAL):
        try:
            mtime = datetime.fromtimestamp(os.path.getmtime(INSTRUMENT_LOCAL)).date()
            if mtime == today:
                with open(INSTRUMENT_LOCAL) as f:
                    data = json.load(f)
        except Exception:
            pass

    if not data:
        data = _download_instruments()

    with _cache_lock:
        _instruments_cache = {item.get("token"): item for item in data}
        _cache_date = today

    return data


def find_option_token(underlying: str, strike: int, option_type: str, expiry: date) -> dict:
    """
    Find the Angel One symbol token for an option contract.
    Returns dict with 'token', 'symbol', 'exchange' or empty dict if not found.
    """
    instruments = _load_instruments()
    expiry_str = format_expiry_angel(expiry)

    # Build candidate symbol names
    # Angel One format examples:
    # NIFTY27JUN202425000CE
    # BANKNIFTY27JUN202451000CE
    symbol_candidate = f"{underlying}{expiry_str}{strike}{option_type}"

    for item in instruments:
        sym = item.get("symbol", "")
        exch = item.get("exch_seg", "")
        if sym == symbol_candidate and exch in ("NFO", "BFO"):
            return {
                "token": item.get("token", ""),
                "symbol": sym,
                "exchange": exch,
                "lot_size": int(item.get("lotsize", 0)),
                "strike": strike,
                "option_type": option_type,
                "expiry": format_expiry_short(expiry),
            }

    # Fallback: fuzzy search
    prefix = f"{underlying}"
    suffix = f"{strike}{option_type}"
    for item in instruments:
        sym = item.get("symbol", "")
        exch = item.get("exch_seg", "")
        if sym.startswith(prefix) and sym.endswith(suffix) and exch in ("NFO", "BFO"):
            # Check expiry in symbol
            if expiry_str in sym:
                return {
                    "token": item.get("token", ""),
                    "symbol": sym,
                    "exchange": exch,
                    "lot_size": int(item.get("lotsize", 0)),
                    "strike": strike,
                    "option_type": option_type,
                    "expiry": format_expiry_short(expiry),
                }

    logger.warning(f"Option token not found: {symbol_candidate}")
    return {}


# ── Underlying spot token map ─────────────────────────────────────────────────

UNDERLYING_TOKENS = {
    "NIFTY": {"token": "26000", "exchange": "NSE", "symbol": "Nifty 50"},
    "BANKNIFTY": {"token": "26009", "exchange": "NSE", "symbol": "Nifty Bank"},
    "MIDCPNIFTY": {"token": "26074", "exchange": "NSE", "symbol": "NIFTY MID SELECT"},
    "FINNIFTY": {"token": "26037", "exchange": "NSE", "symbol": "Nifty Fin Services"},
}


def get_spot_token(underlying: str) -> dict:
    """Return token/exchange info for underlying index."""
    return UNDERLYING_TOKENS.get(underlying, {})
