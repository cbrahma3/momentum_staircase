"""
Angel One SmartAPI broker interface.
Handles authentication, market data, and order management.
"""
import os
import pyotp
import threading
import time
from datetime import datetime, timedelta
from loguru import logger

try:
    from SmartApi import SmartConnect
    SMARTAPI_AVAILABLE = True
except Exception:
    SMARTAPI_AVAILABLE = False
    logger.warning("SmartAPI not available — running in paper-only mode")


_lock = threading.Lock()
_smart = None
_auth_token = None
_refresh_token = None
_token_expiry = None


def _get_totp():
    secret = os.environ.get("ANGEL_TOTP_SECRET", "")
    if not secret:
        return ""
    return pyotp.TOTP(secret).now()


def connect():
    """Establish connection to Angel One. Returns True on success."""
    global _smart, _auth_token, _refresh_token, _token_expiry

    if not SMARTAPI_AVAILABLE:
        logger.warning("SmartAPI library not available")
        return False

    api_key = os.environ.get("ANGEL_API_KEY", "")
    client_id = os.environ.get("ANGEL_CLIENT_ID", "")
    password = os.environ.get("ANGEL_PASSWORD", "")

    if not all([api_key, client_id, password]):
        logger.warning("Angel One credentials missing in environment variables")
        return False

    try:
        with _lock:
            _smart = SmartConnect(api_key=api_key)
            totp = _get_totp()
            data = _smart.generateSession(client_id, password, totp)

            if data and data.get("status"):
                _auth_token = data["data"]["jwtToken"]
                _refresh_token = data["data"]["refreshToken"]
                _token_expiry = datetime.now() + timedelta(hours=6)
                logger.info(f"Angel One connected: {client_id}")
                return True
            else:
                logger.error(f"Angel One login failed: {data}")
                return False
    except Exception as e:
        logger.error(f"Angel One connection error: {e}")
        return False


def ensure_connected():
    """Re-connect if session expired."""
    global _token_expiry
    if _smart is None or _auth_token is None:
        return connect()
    if _token_expiry and datetime.now() >= _token_expiry:
        logger.info("Token expired, reconnecting...")
        return connect()
    return True


def get_ltp(symbol_token: str, exchange: str = "NSE") -> float:
    """Get last traded price for a symbol token."""
    if not ensure_connected():
        return 0.0
    try:
        with _lock:
            data = _smart.ltpData(exchange, symbol_token, symbol_token)
        if data and data.get("status") and data.get("data"):
            return float(data["data"].get("ltp", 0))
        return 0.0
    except Exception as e:
        logger.error(f"LTP fetch error for {symbol_token}: {e}")
        return 0.0


def get_candles(symbol_token: str, exchange: str, interval: str, from_date: str, to_date: str) -> list:
    """
    Fetch OHLCV candle data.
    interval: ONE_MINUTE, THREE_MINUTE, FIVE_MINUTE, etc.
    from_date / to_date: 'YYYY-MM-DD HH:MM'
    Returns list of dicts: {time, open, high, low, close, volume}
    """
    if not ensure_connected():
        return []
    try:
        params = {
            "exchange": exchange,
            "symboltoken": symbol_token,
            "interval": interval,
            "fromdate": from_date,
            "todate": to_date,
        }
        with _lock:
            data = _smart.getCandleData(params)

        if data and data.get("status") and data.get("data"):
            candles = []
            for row in data["data"]:
                # row format: [timestamp, open, high, low, close, volume]
                candles.append({
                    "time": row[0],
                    "open": float(row[1]),
                    "high": float(row[2]),
                    "low": float(row[3]),
                    "close": float(row[4]),
                    "volume": int(row[5]) if len(row) > 5 else 0,
                })
            return candles
        return []
    except Exception as e:
        logger.error(f"Candle fetch error for {symbol_token}: {e}")
        return []


def place_order(
    symbol_token: str,
    trading_symbol: str,
    exchange: str,
    transaction_type: str,  # BUY / SELL
    quantity: int,
    order_type: str = "MARKET",
    price: float = 0.0,
    product_type: str = "INTRADAY",
) -> dict:
    """Place order. Returns order response dict."""
    if not ensure_connected():
        return {"status": False, "message": "Not connected"}
    try:
        params = {
            "variety": "NORMAL",
            "tradingsymbol": trading_symbol,
            "symboltoken": symbol_token,
            "transactiontype": transaction_type,
            "exchange": exchange,
            "ordertype": order_type,
            "producttype": product_type,
            "duration": "DAY",
            "price": str(price),
            "squareoff": "0",
            "stoploss": "0",
            "quantity": str(quantity),
        }
        with _lock:
            response = _smart.placeOrder(params)
        logger.info(f"Order placed: {trading_symbol} {transaction_type} {quantity} -> {response}")
        return response
    except Exception as e:
        logger.error(f"Order placement error: {e}")
        return {"status": False, "message": str(e)}


def get_order_book() -> list:
    """Return current order book."""
    if not ensure_connected():
        return []
    try:
        with _lock:
            data = _smart.orderBook()
        if data and data.get("status") and data.get("data"):
            return data["data"]
        return []
    except Exception as e:
        logger.error(f"Order book fetch error: {e}")
        return []


def get_positions() -> list:
    """Return open positions."""
    if not ensure_connected():
        return []
    try:
        with _lock:
            data = _smart.position()
        if data and data.get("status") and data.get("data"):
            return data["data"]
        return []
    except Exception as e:
        logger.error(f"Positions fetch error: {e}")
        return []


def is_connected() -> bool:
    """Check if broker is connected."""
    return _smart is not None and _auth_token is not None


def disconnect():
    """Logout from Angel One."""
    global _smart, _auth_token, _refresh_token, _token_expiry
    if _smart and _auth_token:
        try:
            client_id = os.environ.get("ANGEL_CLIENT_ID", "")
            with _lock:
                _smart.terminateSession(client_id)
        except Exception:
            pass
    _smart = None
    _auth_token = None
    _refresh_token = None
    _token_expiry = None
    logger.info("Angel One disconnected")
