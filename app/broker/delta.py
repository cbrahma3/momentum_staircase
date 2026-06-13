"""
Delta Exchange BTC Options Paper Trading Module
================================================
Provides live BTC option data and simulated paper trading.
No real orders are placed - all trades are simulated.

Diagnostics:
- Auto-verifies Delta API connectivity
- Auto-verifies candle download
- Auto-verifies option chain retrieval
- Logs all errors for dashboard display
"""
import os
import json
import hmac
import hashlib
import time
import threading
from datetime import datetime, timedelta
from loguru import logger

try:
    import requests
    REQUESTS_AVAILABLE = True
except Exception:
    REQUESTS_AVAILABLE = False
    logger.warning("requests library not available")


# Global state
_connected = False
_last_price = 0.0
_option_chains = {}
_paper_positions = {}
_paper_trades = []
_lock = threading.Lock()
_current_timeframe = "3m"  # Default timeframe
_last_error = None
_diagnostics = {
    "api_connected": False,
    "candles_fetched": False,
    "option_chain_fetched": False,
    "last_candle_time": None,
    "last_error": None,
}


def get_diagnostics():
    """Return current diagnostic status."""
    return _diagnostics.copy()


def set_timeframe(tf: str):
    """Set the current timeframe for candle fetching."""
    global _current_timeframe
    from app.config import Config
    if tf in Config.DELTA_TIMEFRAME_MAP:
        _current_timeframe = tf
        logger.info(f"Delta Exchange timeframe set to {tf}")
        return True
    return False


def get_timeframe() -> str:
    """Get the current timeframe."""
    return _current_timeframe


def connect():
    """Initialize connection to Delta Exchange API."""
    global _connected, _diagnostics
    
    if not REQUESTS_AVAILABLE:
        logger.warning("Delta Exchange: requests not available")
        _diagnostics["api_connected"] = False
        _diagnostics["last_error"] = "requests library not available"
        return False
    
    api_key = os.environ.get("DELTA_API_KEY", "")
    api_secret = os.environ.get("DELTA_API_SECRET", "")
    
    if not api_key or not api_secret:
        logger.info("Delta Exchange: credentials not configured, running in offline mode")
        _connected = True  # Allow offline/paper mode
        _diagnostics["api_connected"] = True
        _diagnostics["last_error"] = None
        return True
    
    try:
        # Test connection with public endpoint
        resp = requests.get("https://api.delta.exchange/v2/tickers/BTCUSD", timeout=10)
        if resp.status_code == 200:
            _connected = True
            _diagnostics["api_connected"] = True
            _diagnostics["last_error"] = None
            logger.info("Delta Exchange connected (paper trading mode)")
            return True
        else:
            error_msg = f"Delta Exchange connection test failed: {resp.status_code}"
            logger.warning(error_msg)
            _diagnostics["api_connected"] = False
            _diagnostics["last_error"] = error_msg
            _connected = True  # Still allow paper mode
            return True
    except Exception as e:
        error_msg = f"Delta Exchange connection error: {e}"
        logger.warning(error_msg)
        _diagnostics["api_connected"] = False
        _diagnostics["last_error"] = str(e)
        _connected = True  # Allow offline paper mode
        return True


def is_connected():
    """Check if Delta Exchange module is ready."""
    return _connected


def get_btc_spot_price():
    """Get current BTC/USD spot price from Delta Exchange."""
    global _last_price
    
    if not REQUESTS_AVAILABLE:
        return _last_price if _last_price > 0 else 65000.0  # Default fallback
    
    try:
        resp = requests.get("https://api.delta.exchange/v2/tickers/BTCUSD", timeout=5)
        if resp.status_code == 200:
            data = resp.json()
            result = data.get("result")
            if result and "last_price" in result:
                _last_price = float(result["last_price"])
                return _last_price
    except Exception as e:
        logger.debug(f"BTC price fetch error: {e}")
    
    # Return last known price or default
    return _last_price if _last_price > 0 else 65000.0


def get_option_chain(expiry_date=None):
    """
    Get BTC option chain for given expiry.
    Returns dict of strikes -> {call_token, put_token, call_ltp, put_ltp}
    
    Updates diagnostics on success/failure.
    """
    global _option_chains
    
    if not REQUESTS_AVAILABLE:
        _diagnostics["option_chain_fetched"] = False
        _diagnostics["last_error"] = "requests library not available"
        return _option_chains.get(expiry_date, {})
    
    try:
        # Fetch option instruments
        url = "https://api.delta.exchange/v2/instruments?instrument_type=futures_option"
        resp = requests.get(url, timeout=10)
        if resp.status_code != 200:
            error_msg = f"Option chain fetch failed: {resp.status_code}"
            logger.warning(error_msg)
            _diagnostics["option_chain_fetched"] = False
            _diagnostics["last_error"] = error_msg
            return _option_chains.get(expiry_date, {})
        
        data = resp.json()
        instruments = data.get("result", [])
        
        chains = {}
        for inst in instruments:
            if inst.get("underlying_instrument_id") != "BTCUSD":
                continue
            
            strike = float(inst.get("strike_price", 0))
            option_type = inst.get("option_type", "").upper()  # CALL or PUT
            expiry = inst.get("expiry_date", "")
            
            if expiry_date and expiry != expiry_date:
                continue
            
            if strike not in chains:
                chains[strike] = {"call_token": None, "put_token": None}
            
            token = inst.get("id")
            if option_type == "CALL":
                chains[strike]["call_token"] = token
            elif option_type == "PUT":
                chains[strike]["put_token"] = token
        
        # Fetch LTPs for tokens
        tokens = []
        for s in chains.values():
            if s["call_token"]:
                tokens.append(s["call_token"])
            if s["put_token"]:
                tokens.append(s["put_token"])
        
        if tokens:
            ltp_data = get_tickers(tokens)
            for strike, opts in chains.items():
                if opts["call_token"] and opts["call_token"] in ltp_data:
                    opts["call_ltp"] = ltp_data[opts["call_token"]]
                if opts["put_token"] and opts["put_token"] in ltp_data:
                    opts["put_ltp"] = ltp_data[opts["put_token"]]
        
        _option_chains[expiry_date] = chains
        
        # Update diagnostics on success
        _diagnostics["option_chain_fetched"] = True
        _diagnostics["last_error"] = None
        
        return chains
        
    except Exception as e:
        error_msg = f"Option chain fetch error: {e}"
        logger.error(error_msg)
        _diagnostics["option_chain_fetched"] = False
        _diagnostics["last_error"] = str(e)
        return _option_chains.get(expiry_date, {})


def get_candles(symbol: str, timeframe: str = None, limit: int = 100) -> list:
    """
    Fetch historical candles for BTC options from Delta Exchange.
    Uses the currently selected timeframe or the provided one.
    Returns list of dicts: {time, open, high, low, close, volume}
    
    Updates diagnostics on success/failure.
    """
    from app.config import Config
    
    tf = timeframe if timeframe else _current_timeframe
    resolution = Config.DELTA_TIMEFRAME_MAP.get(tf, 300)  # Default to 5m
    
    if not REQUESTS_AVAILABLE:
        _diagnostics["candles_fetched"] = False
        _diagnostics["last_error"] = "requests library not available"
        return []
    
    try:
        # Delta Exchange candle API
        url = f"https://api.delta.exchange/v2/candles/{symbol}?resolution={resolution}&limit={limit}"
        resp = requests.get(url, timeout=10)
        
        if resp.status_code != 200:
            error_msg = f"Delta candles fetch failed: {resp.status_code}"
            logger.warning(error_msg)
            _diagnostics["candles_fetched"] = False
            _diagnostics["last_error"] = error_msg
            return []
        
        data = resp.json()
        candles_data = data.get("result", [])
        
        if not candles_data:
            logger.warning(f"No candles returned for {symbol}")
            _diagnostics["candles_fetched"] = False
            _diagnostics["last_error"] = "Empty candle data from API"
            return []
        
        candles = []
        for c in candles_data:
            # Delta format: [timestamp, open, high, low, close, volume]
            candles.append({
                "time": datetime.utcfromtimestamp(c[0]).isoformat(),
                "open": float(c[1]),
                "high": float(c[2]),
                "low": float(c[3]),
                "close": float(c[4]),
                "volume": float(c[5]) if len(c) > 5 else 0,
            })
        
        # Update diagnostics on success
        _diagnostics["candles_fetched"] = True
        _diagnostics["last_candle_time"] = candles[0]["time"] if candles else None
        _diagnostics["last_error"] = None
        
        return candles
        
    except Exception as e:
        error_msg = f"Delta candles fetch error: {e}"
        logger.error(error_msg)
        _diagnostics["candles_fetched"] = False
        _diagnostics["last_error"] = str(e)
        return []


def get_tickers(tokens):
    """Get LTP for multiple option tokens."""
    if not tokens or not REQUESTS_AVAILABLE:
        return {}
    
    result = {}
    for token in tokens:
        try:
            resp = requests.get(f"https://api.delta.exchange/v2/tickers/{token}", timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                if "result" in data and "last_price" in data["result"]:
                    result[token] = float(data["result"]["last_price"])
        except Exception:
            pass
    
    return result


def place_paper_order(
    trade_id: str,
    symbol: str,
    option_type: str,
    strike: float,
    quantity: int,
    side: str,  # BUY or SELL
    price: float = None,
) -> dict:
    """
    Place a simulated paper order.
    No real money involved - records trade in memory.
    """
    with _lock:
        # Use current market price if not specified
        if price is None:
            price = get_btc_spot_price() * 0.01  # Approximate option premium
        
        trade_record = {
            "trade_id": trade_id,
            "symbol": symbol,
            "option_type": option_type,
            "strike": strike,
            "quantity": quantity,
            "side": side,
            "entry_price": price,
            "entry_time": datetime.utcnow().isoformat(),
            "status": "OPEN",
            "realized_pnl": 0.0,
            "unrealized_pnl": 0.0,
        }
        
        _paper_trades.append(trade_record)
        _paper_positions[trade_id] = trade_record
        
        logger.info(f"[DELTA PAPER] Order placed: {side} {quantity} {symbol} @ {price}")
        
        return {
            "status": "success",
            "trade_id": trade_id,
            "message": "Paper order placed",
            "data": trade_record,
        }


def close_paper_position(trade_id: str, exit_price: float = None) -> dict:
    """Close a paper position and calculate P&L."""
    global _paper_trades, _paper_positions
    
    with _lock:
        if trade_id not in _paper_positions:
            return {"status": "error", "message": "Trade not found"}
        
        position = _paper_positions[trade_id]
        
        # Get current price if not specified
        if exit_price is None:
            exit_price = get_btc_spot_price() * 0.01
        
        # Calculate P&L
        entry_price = position["entry_price"]
        quantity = position["quantity"]
        
        if position["side"] == "BUY":
            pnl = (exit_price - entry_price) * quantity
        else:
            pnl = (entry_price - exit_price) * quantity
        
        position["status"] = "CLOSED"
        position["exit_price"] = exit_price
        position["exit_time"] = datetime.utcnow().isoformat()
        position["realized_pnl"] = pnl
        
        logger.info(f"[DELTA PAPER] Position closed: {trade_id}, P&L: ${pnl:.2f}")
        
        return {
            "status": "success",
            "trade_id": trade_id,
            "exit_price": exit_price,
            "realized_pnl": pnl,
        }


def update_paper_positions():
    """Update unrealized P&L for all open positions."""
    with _lock:
        for trade_id, position in _paper_positions.items():
            if position["status"] != "OPEN":
                continue
            
            # Get current price
            current_price = get_btc_spot_price() * 0.01
            entry_price = position["entry_price"]
            quantity = position["quantity"]
            
            if position["side"] == "BUY":
                pnl = (current_price - entry_price) * quantity
            else:
                pnl = (entry_price - current_price) * quantity
            
            position["unrealized_pnl"] = pnl


def get_paper_positions():
    """Get all paper trading positions."""
    with _lock:
        return list(_paper_positions.values())


def get_paper_trades():
    """Get all paper trade history."""
    with _lock:
        return list(_paper_trades)


def get_paper_pnl():
    """Get total realized P&L from paper trading."""
    with _lock:
        total_realized = sum(t.get("realized_pnl", 0) for t in _paper_trades if t.get("status") == "CLOSED")
        total_unrealized = sum(t.get("unrealized_pnl", 0) for t in _paper_positions.values() if t.get("status") == "OPEN")
        return {
            "realized_pnl": total_realized,
            "unrealized_pnl": total_unrealized,
            "total_pnl": total_realized + total_unrealized,
        }


def disconnect():
    """Disconnect from Delta Exchange."""
    global _connected
    _connected = False
    logger.info("Delta Exchange disconnected")
