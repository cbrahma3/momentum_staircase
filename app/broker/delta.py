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
