import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    # Flask
    SECRET_KEY = os.environ.get("SECRET_KEY", "momentum-staircase-2024")
    DEBUG = os.environ.get("DEBUG", "false").lower() == "true"

    # Database - SQLite file stored in data/
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    DATA_DIR = os.path.join(BASE_DIR, "data")
    os.makedirs(DATA_DIR, exist_ok=True)
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        f"sqlite:///{os.path.join(DATA_DIR, 'trading.db')}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Angel One SmartAPI
    ANGEL_API_KEY = os.environ.get("ANGEL_API_KEY", "")
    ANGEL_CLIENT_ID = os.environ.get("ANGEL_CLIENT_ID", "")
    ANGEL_PASSWORD = os.environ.get("ANGEL_PASSWORD", "")
    ANGEL_TOTP_SECRET = os.environ.get("ANGEL_TOTP_SECRET", "")

    # Telegram
    TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

    # Timezone
    TIMEZONE = "Asia/Kolkata"

    # Market hours
    MARKET_OPEN_HOUR = 9
    MARKET_OPEN_MINUTE = 15
    MARKET_CLOSE_HOUR = 15
    MARKET_CLOSE_MINUTE = 30

    # Candle timeframe
    CANDLE_TIMEFRAME_MINUTES = 3

    # Default trading settings (overridden by DB settings)
    DEFAULT_SETTINGS = {
        "trading_enabled": False,
        "paper_trading": True,
        "live_trading": False,
        "underlying": "NIFTY",
        "expiry_type": "current_weekly",
        "strike_selection": "ATM",
        "num_lots": 1,
        "entry_buffer": 1.0,
        "start_time": "09:15",
        "end_time": "15:00",
        "max_trades_per_day": 5,
        "max_open_positions": 2,
        "max_daily_loss": 5000.0,
        "max_daily_profit": 10000.0,
        "ce_enabled": True,
        "pe_enabled": True,
    }

    # Underlying to lot size mapping
    LOT_SIZES = {
        "NIFTY": 25,
        "BANKNIFTY": 15,
        "MIDCPNIFTY": 75,
        "FINNIFTY": 40,
    }

    # Underlying to strike gap mapping
    STRIKE_GAPS = {
        "NIFTY": 50,
        "BANKNIFTY": 100,
        "MIDCPNIFTY": 25,
        "FINNIFTY": 50,
    }
