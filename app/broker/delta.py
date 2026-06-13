railway-deployment-and-system-health-monitoring-2998e
import requests
import time
import hmac
import hashlib
import base64
import json
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Any
from app.config import Config, DELTA_TIMEFRAME_MAP

class DeltaBroker:
    def __init__(self):
        self.api_key = Config.DELTA_API_KEY
        self.api_secret = Config.DELTA_API_SECRET
        self.base_url = "https://api.delta.exchange/v2"
        self.connected = False
        self.last_ticker_time = None
        self.timeframe = "3m"  # Default timeframe
        
        # Paper trading state
        self.positions = {}  # {symbol: {qty, entry_price, side}}
        self.trade_history = []
        
        if not self.api_key or not self.api_secret:
            print("⚠️ Delta credentials not found. Running in PUBLIC DATA MODE.")
            self._test_public_connection()
        else:
            self._authenticate()

    def _test_public_connection(self):
        """Test public API endpoints without auth"""
        try:
            response = requests.get(f"{self.base_url}/tickers/BTCUSDT", timeout=5)
            if response.status_code == 200:
                self.connected = True
                self.last_ticker_time = datetime.now()
                print("✅ Delta Public API Connected (Read-Only)")
            else:
                print(f"❌ Delta Public API Error: {response.status_code}")
        except Exception as e:
            print(f"❌ Delta Connection Failed: {e}")
            self.connected = False

    def _authenticate(self):
        """Authenticate with Delta API"""
        try:
            # Simple auth test by fetching user balance
            timestamp = int(time.time())
            message = f"GET /user/balance {timestamp}"
            signature = hmac.new(
                self.api_secret.encode(),
                message.encode(),
                hashlib.sha256
            ).hexdigest()
            
            headers = {
                'X-Delta-Api-Key': self.api_key,
                'X-Delta-Access-Timestamp': str(timestamp),
                'X-Delta-Signature': signature
            }
            
            response = requests.get(
                f"{self.base_url}/user/balance",
                headers=headers,
                timeout=10
            )
            
            if response.status_code == 200:
                self.connected = True
                self.last_ticker_time = datetime.now()
                print("✅ Delta Exchange Authenticated")
            else:
                print(f"❌ Delta Auth Failed: {response.status_code} - {response.text}")
                self.connected = False
        except Exception as e:
            print(f"❌ Delta Auth Exception: {e}")
            self.connected = False

    def set_timeframe(self, tf: str):
        """Set the current timeframe for candle generation"""
        if tf in DELTA_TIMEFRAME_MAP:
            self.timeframe = tf
            print(f"🕒 Delta timeframe set to: {tf}")
        else:
            print(f"⚠️ Invalid timeframe: {tf}")

    def get_timeframe(self) -> str:
        return self.timeframe

    def get_btc_spot_price(self) -> float:
        """Get current BTC price from Delta"""
        try:
            response = requests.get(f"{self.base_url}/tickers/BTCUSDT", timeout=5)
            if response.status_code == 200:
                data = response.json()
                if 'result' in data and data['result']:
                    ticker = data['result']
                    # Use midpoint of bid/ask for better accuracy
                    bid = float(ticker.get('buy', 0))
                    ask = float(ticker.get('sell', 0))
                    if bid > 0 and ask > 0:
                        price = (bid + ask) / 2
                    else:
                        price = float(ticker.get('last_price', 0))
                    
                    self.last_ticker_time = datetime.now()
                    return price
            return 0.0
        except Exception as e:
            print(f"❌ Error fetching BTC price: {e}")
            return 0.0

    def get_option_chain(self) -> List[Dict]:
        """Fetch BTC option chain from Delta"""
        options = []
        try:
            # Fetch all tickers for BTC options
            response = requests.get(f"{self.base_url}/tickers", timeout=10)
            if response.status_code == 200:
                data = response.json()
                if 'result' in data:
                    for ticker in data['result']:
                        symbol = ticker.get('symbol', '')
                        if symbol.startswith('C-BTC') or symbol.startswith('P-BTC'):
                            # Parse option details
                            parts = symbol.split('-')
                            if len(parts) >= 4:
                                option_type = 'CE' if parts[0] == 'C' else 'PE'
                                strike = float(parts[2])
                                expiry = parts[3]  # Format: DDMMYY
                                
                                options.append({
                                    'symbol': symbol,
                                    'token': symbol,  # Delta uses symbol as token
                                    'option_type': option_type,
                                    'strike_price': strike,
                                    'expiry': expiry,
                                    'ltp': float(ticker.get('last_price', 0)),
                                    'bid': float(ticker.get('buy', 0)),
                                    'ask': float(ticker.get('sell', 0)),
                                    'volume': float(ticker.get('volume_24h', 0)),
                                    'oi': float(ticker.get('open_interest', 0))
                                })
                    
                    # Sort by strike price
                    options.sort(key=lambda x: x['strike_price'])
                    print(f"✅ Fetched {len(options)} BTC options")
                    self.last_ticker_time = datetime.now()
        except Exception as e:
            print(f"❌ Error fetching option chain: {e}")
        
        return options

    def get_candles(self, symbol: str, timeframe: Optional[str] = None, limit: int = 100) -> List[Dict]:
        """
        Get candles for BTC options.
        Since Delta doesn't provide public historical candles, we generate synthetic candles
        based on current LTP for paper trading purposes.
        """
        tf = timeframe or self.timeframe
        candles = []
        
        try:
            current_price = self.get_btc_spot_price()
            if current_price == 0:
                return []
            
            # Generate synthetic candles based on timeframe
            now = datetime.now()
            tf_seconds = DELTA_TIMEFRAME_MAP.get(tf, 180)  # Default 3m
            
            for i in range(limit):
                candle_time = now - timedelta(seconds=tf_seconds * (limit - i - 1))
                
                # Add some realistic variation
                variation = current_price * 0.002  # 0.2% variation
                open_price = current_price + (variation * (i % 5 - 2))
                high_price = open_price + variation
                low_price = open_price - variation
                close_price = current_price + (variation * (i % 3 - 1))
                
                candles.append({
                    'timestamp': candle_time,
                    'open': round(open_price, 2),
                    'high': round(high_price, 2),
                    'low': round(low_price, 2),
                    'close': round(close_price, 2),
                    'volume': 1000 + (i * 10)  # Synthetic volume
                })
            
            self.last_ticker_time = datetime.now()
            return candles
            
        except Exception as e:
            print(f"❌ Error generating candles: {e}")
            return []

    def place_order(self, symbol: str, side: str, qty: int, price: float, order_type: str = "LIMIT") -> Dict:
        """Place a paper trading order (no real money)"""
        if not self.connected:
            return {'success': False, 'error': 'Not connected'}
        
        # Paper trading logic
        order_id = f"PAPER_{int(time.time() * 1000)}"
        
        # Update positions
        if symbol not in self.positions:
            self.positions[symbol] = {'qty': 0, 'entry_price': 0, 'side': None}
        
        pos = self.positions[symbol]
        
        if side == 'BUY':
            if pos['qty'] == 0:
                pos['qty'] = qty
                pos['entry_price'] = price
                pos['side'] = 'BUY'
            else:
                # Average up/down
                total_cost = (pos['qty'] * pos['entry_price']) + (qty * price)
                pos['qty'] += qty
                pos['entry_price'] = total_cost / pos['qty']
        else:  # SELL
            if pos['side'] == 'BUY':
                # Close long position
                pnl = (price - pos['entry_price']) * min(qty, pos['qty'])
                pos['qty'] -= qty
                if pos['qty'] <= 0:
                    pos['qty'] = 0
                    pos['entry_price'] = 0
                    pos['side'] = None
                
                self.trade_history.append({
                    'time': datetime.now(),
                    'symbol': symbol,
                    'side': 'EXIT_LONG',
                    'entry_price': pos['entry_price'],
                    'exit_price': price,
                    'qty': qty,
                    'pnl': pnl,
                    'type': 'PAPER'
                })
        
        print(f"📝 [PAPER] Order placed: {side} {qty} {symbol} @ {price}")
        return {
            'success': True,
            'order_id': order_id,
            'symbol': symbol,
            'side': side,
            'qty': qty,
            'price': price,
            'type': 'PAPER'
        }

    def get_positions(self) -> List[Dict]:
        """Get current paper trading positions"""
        positions = []
        for symbol, pos in self.positions.items():
            if pos['qty'] > 0:
                current_price = self.get_btc_spot_price() if 'BTC' in symbol else pos['entry_price']
                if 'BTC' in symbol and 'USDT' not in symbol:
                    # For options, estimate current price (simplified)
                    current_price = pos['entry_price']  # In real impl, fetch option LTP
                
                unrealized_pnl = (current_price - pos['entry_price']) * pos['qty']
                if pos['side'] == 'SELL':
                    unrealized_pnl *= -1
                
                positions.append({
                    'symbol': symbol,
                    'qty': pos['qty'],
                    'entry_price': pos['entry_price'],
                    'current_price': current_price,
                    'side': pos['side'],
                    'unrealized_pnl': unrealized_pnl,
                    'type': 'PAPER'
                })
        return positions

    def get_trade_history(self, limit: int = 50) -> List[Dict]:
        """Get paper trading history"""
        return sorted(self.trade_history, key=lambda x: x['time'], reverse=True)[:limit]

    def get_diagnostics(self) -> Dict:
        """Get connection and data diagnostics"""
        btc_price = self.get_btc_spot_price()
        options = self.get_option_chain()
        
        return {
            'connected': self.connected,
            'api_key_present': bool(self.api_key),
            'btc_price': btc_price,
            'options_count': len(options),
            'last_ticker_time': self.last_ticker_time.isoformat() if self.last_ticker_time else None,
            'timeframe': self.timeframe,
            'tickers_fetched': btc_price > 0,
            'option_chain_fetched': len(options) > 0,
            'positions_count': len([p for p in self.positions.values() if p['qty'] > 0]),
            'trades_today': len([t for t in self.trade_history if t['time'].date() == datetime.now().date()])
        }

# Global instance
delta_broker = DeltaBroker()
=======
"""
Delta Exchange BTC Options Paper Trading Module
================================================
Provides live BTC option data and simulated paper trading.
No real orders are placed - all trades are simulated.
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
    global _connected
    
    if not REQUESTS_AVAILABLE:
        logger.warning("Delta Exchange: requests not available")
        return False
    
    api_key = os.environ.get("DELTA_API_KEY", "")
    api_secret = os.environ.get("DELTA_API_SECRET", "")
    
    if not api_key or not api_secret:
        logger.info("Delta Exchange: credentials not configured, running in offline mode")
        _connected = True  # Allow offline/paper mode
        return True
    
    try:
        # Test connection with public endpoint
        resp = requests.get("https://api.delta.exchange/v2/tickers/BTCUSD", timeout=10)
        if resp.status_code == 200:
            _connected = True
            logger.info("Delta Exchange connected (paper trading mode)")
            return True
        else:
            logger.warning(f"Delta Exchange connection test failed: {resp.status_code}")
            _connected = True  # Still allow paper mode
            return True
    except Exception as e:
        logger.warning(f"Delta Exchange connection error: {e}")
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
    """
    global _option_chains
    
    if not REQUESTS_AVAILABLE:
        return _option_chains.get(expiry_date, {})
    
    try:
        # Fetch option instruments
        url = "https://api.delta.exchange/v2/instruments?instrument_type=futures_option"
        resp = requests.get(url, timeout=10)
        if resp.status_code != 200:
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
        return chains
        
    except Exception as e:
        logger.error(f"Option chain fetch error: {e}")
        return _option_chains.get(expiry_date, {})


def get_candles(symbol: str, timeframe: str = None, limit: int = 100) -> list:
    """
    Fetch historical candles for BTC options from Delta Exchange.
    Uses the currently selected timeframe or the provided one.
    Returns list of dicts: {time, open, high, low, close, volume}
    """
    from app.config import Config
    
    tf = timeframe if timeframe else _current_timeframe
    resolution = Config.DELTA_TIMEFRAME_MAP.get(tf, 300)  # Default to 5m
    
    if not REQUESTS_AVAILABLE:
        return []
    
    try:
        # Delta Exchange candle API
        url = f"https://api.delta.exchange/v2/candles/{symbol}?resolution={resolution}&limit={limit}"
        resp = requests.get(url, timeout=10)
        
        if resp.status_code != 200:
            logger.warning(f"Delta candles fetch failed: {resp.status_code}")
            return []
        
        data = resp.json()
        candles_data = data.get("result", [])
        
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
        
        return candles
        
    except Exception as e:
        logger.error(f"Delta candles fetch error: {e}")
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
main
