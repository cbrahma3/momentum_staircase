# Momentum Staircase — NIFTY Options Trading Platform

Cloud-hosted trading platform for NIFTY options using the Momentum Staircase strategy.
Supports paper trading, live trading, and backtesting. Runs on Railway.

---

## Strategy: Momentum Staircase

**Timeframe:** 3-minute option premium chart
**No indicators. Pure price action.**

All 7 conditions must be true on the last 3 completed candles:

| # | Condition | Meaning |
|---|-----------|---------|
| 1 | High0 > High1 | Higher high |
| 2 | High1 > High2 | Sequential higher high |
| 3 | Low0 > Low1 | Higher low |
| 4 | Low1 > Low2 | Sequential higher low |
| 5 | Close0 > High1 | Breakout close |
| 6 | Close2 > Open2 | Candle 2 bullish |
| 7 | Close0 > Open0 | Candle 0 bullish |

**Entry:** High0 + Entry Buffer (default: +1 pt). Valid for next candle only.
**Initial SL:** Low1 at signal time.
**1R reached:** SL moves to breakeven.
**2R reached:** Exit 50% quantity.
**Remaining:** Trail SL = previous candle low.

---

## Project Structure

```
momentum_staircase/
├── app/
│   ├── __init__.py          # Flask app factory
│   ├── config.py            # Configuration & env vars
│   ├── models.py            # SQLAlchemy models
│   ├── scheduler.py         # APScheduler (3-min engine tick)
│   ├── broker/
│   │   ├── angel.py         # Angel One SmartAPI wrapper
│   │   └── symbols.py       # Strike/expiry/token resolution
│   ├── strategy/
│   │   ├── momentum_staircase.py  # Core strategy logic
│   │   └── engine.py              # Live/paper execution engine
│   ├── backtest/
│   │   └── engine.py        # Backtesting engine
│   ├── alerts/
│   │   └── telegram.py      # Telegram notifications
│   └── routes/
│       ├── dashboard.py     # HTML page routes
│       ├── api.py           # JSON API endpoints
│       └── backtest.py      # Backtest API
├── templates/
│   ├── base.html
│   └── pages/
│       ├── overview.html
│       ├── open_trades.html
│       ├── trade_history.html
│       ├── backtest.html
│       ├── settings.html
│       └── logs.html
├── static/
│   ├── css/main.css
│   └── js/
│       ├── main.js
│       └── charts.js
├── data/                    # SQLite DB (auto-created)
├── main.py                  # Local dev entry
├── wsgi.py                  # Gunicorn entry
├── Procfile                 # Railway start command
├── railway.json             # Railway config
└── requirements.txt
```

---

## Railway Deployment

### Step 1 — Create Railway Project

1. Go to [railway.app](https://railway.app) and create a new project
2. Choose **Deploy from GitHub repo** or **Empty project**

### Step 2 — Set Environment Variables

In Railway → your service → Variables, add:

```
ANGEL_API_KEY        = <your Angel One API key>
ANGEL_CLIENT_ID      = <your Angel One client ID>
ANGEL_PASSWORD       = <your trading password>
ANGEL_TOTP_SECRET    = <your TOTP authenticator secret>
TELEGRAM_BOT_TOKEN   = <your Telegram bot token>   (optional)
TELEGRAM_CHAT_ID     = <your Telegram chat ID>     (optional)
SECRET_KEY           = <any random string, 32+ chars>
```

### Step 3 — Deploy

**Option A: GitHub**
1. Push this project to a GitHub repo
2. Connect Railway to the repo
3. Railway auto-deploys on push

**Option B: Railway CLI**
```bash
npm install -g @railway/cli
railway login
railway init
railway up
```

### Step 4 — Verify

- Dashboard: `https://your-app.up.railway.app`
- Health check: `https://your-app.up.railway.app/health`

---

## Local Development

```bash
# Install dependencies
pip install -r requirements.txt

# Copy env file
cp .env.example .env
# Fill in your credentials in .env

# Run locally
python main.py
# Visit http://localhost:5000
```

---

## Dashboard Pages

| Page | URL | Purpose |
|------|-----|---------|
| Overview | / | P&L summary, quick controls, open positions |
| Open Trades | /open-trades | All active positions with EXIT button |
| History | /trade-history | Closed trades with P&L and R-multiples |
| Backtest | /backtest | Run backtests, view equity curve |
| Settings | /settings | Full control panel |
| Logs | /logs | Real-time trade and system log stream |

---

## API Reference

```
GET  /api/settings              Get all settings
POST /api/settings              Save settings (JSON body)
GET  /api/trades/open           Open + partial + pending trades
GET  /api/trades/history        Closed trade history
POST /api/trades/<id>/exit      Manually exit a trade
GET  /api/stats/daily           Today's stats
GET  /api/stats/weekly          This week's stats
GET  /api/broker/status         Broker connection status
POST /api/broker/connect        Connect to Angel One
POST /api/broker/disconnect     Disconnect
GET  /api/logs                  Trade logs (paginated)
POST /api/logs/clear            Clear all logs
GET  /api/spot/<UNDERLYING>     Get live spot price
POST /api/engine/tick           Manually trigger engine cycle
POST /backtest/run              Start a backtest session
GET  /backtest/list             List all sessions
GET  /backtest/<id>             Get session results
POST /backtest/<id>/delete      Delete a session
```

---

## Environment Variables Reference

| Variable | Required | Description |
|----------|----------|-------------|
| ANGEL_API_KEY | Yes (live) | Angel One SmartAPI key |
| ANGEL_CLIENT_ID | Yes (live) | Angel One client ID |
| ANGEL_PASSWORD | Yes (live) | Angel One trading password |
| ANGEL_TOTP_SECRET | Yes (live) | TOTP authenticator secret (base32) |
| TELEGRAM_BOT_TOKEN | No | Telegram bot token for alerts |
| TELEGRAM_CHAT_ID | No | Telegram chat/channel ID |
| SECRET_KEY | Yes | Flask session secret key |
| DEBUG | No | Set to `true` for debug mode (dev only) |
| DATABASE_URL | No | Override SQLite path (default: data/trading.db) |

---

## Notes

- **Paper trading** works without Angel One credentials
- **Live trading** requires valid Angel One SmartAPI credentials
- **Backtest** requires Angel One connection for historical data
- Engine ticks every 3 minutes aligned to candle closes (9:18, 9:21 ... 15:00 IST)
- Session token auto-renews every 5 hours
- Daily limits reset at midnight IST
- All trades stored in SQLite — persistent across restarts on Railway volumes
