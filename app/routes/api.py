import json
from datetime import datetime, date
from flask import Blueprint, request, jsonify
from loguru import logger

from app.models import Settings, Trade, TradeLog, DailyStats, db, BacktestSession
import app.broker as broker
import app.alerts.telegram as telegram
from app.scheduler import get_scheduler

api_bp = Blueprint("api", __name__)


def _ok(data=None, message="ok"):
    return jsonify({"status": "ok", "message": message, "data": data})


def _err(message, code=400):
    return jsonify({"status": "error", "message": message}), code


# ── Settings ──────────────────────────────────────────────────────────────────

@api_bp.route("/settings", methods=["GET"])
def get_settings():
    return _ok(Settings.get_all())


@api_bp.route("/settings", methods=["POST"])
def save_settings():
    data = request.get_json(force=True, silent=True) or {}
    if not data:
        return _err("No data provided")

    # Type coercions
    bool_fields = [
        "trading_enabled", "paper_trading", "live_trading",
        "ce_enabled", "pe_enabled",
    ]
    int_fields = ["num_lots", "max_trades_per_day", "max_open_positions"]
    float_fields = ["entry_buffer", "max_daily_loss", "max_daily_profit"]

    for field in bool_fields:
        if field in data:
            val = data[field]
            if isinstance(val, str):
                data[field] = val.lower() in ("true", "1", "yes", "on")
            else:
                data[field] = bool(val)

    for field in int_fields:
        if field in data:
            try:
                data[field] = int(data[field])
            except (ValueError, TypeError):
                pass

    for field in float_fields:
        if field in data:
            try:
                data[field] = float(data[field])
            except (ValueError, TypeError):
                pass

    # Validate: can't have both paper and live enabled simultaneously
    if data.get("live_trading") and data.get("paper_trading"):
        data["paper_trading"] = False

    for key, value in data.items():
        Settings.set(key, value)

    # Emit to connected clients
    try:
        from app import socketio
        socketio.emit("settings_update", Settings.get_all())
    except Exception:
        pass

    return _ok(Settings.get_all(), "Settings saved")


# ── Trades ────────────────────────────────────────────────────────────────────

@api_bp.route("/trades/open", methods=["GET"])
def get_open_trades():
    trades = Trade.query.filter(
        Trade.status.in_(["OPEN", "PARTIAL", "PENDING"])
    ).order_by(Trade.created_at.desc()).all()
    return _ok([t.to_dict() for t in trades])


@api_bp.route("/trades/history", methods=["GET"])
def get_trade_history():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 50, type=int)
    mode = request.args.get("mode", None)

    query = Trade.query.filter(Trade.status.in_(["CLOSED", "CANCELLED"]))
    if mode:
        query = query.filter_by(mode=mode)

    trades = query.order_by(Trade.created_at.desc()).limit(per_page).offset((page - 1) * per_page).all()
    total = Trade.query.filter(Trade.status.in_(["CLOSED", "CANCELLED"])).count()

    return _ok({
        "trades": [t.to_dict() for t in trades],
        "total": total,
        "page": page,
        "per_page": per_page,
    })


@api_bp.route("/trades/<trade_id>/exit", methods=["POST"])
def manual_exit(trade_id):
    trade = Trade.query.filter_by(trade_id=trade_id).first()
    if not trade:
        return _err("Trade not found", 404)

    if trade.status not in ("OPEN", "PARTIAL", "PENDING"):
        return _err(f"Trade is already {trade.status}")

    mode = trade.mode

    if trade.status == "PENDING":
        trade.status = "CANCELLED"
        db.session.commit()
        return _ok(trade.to_dict(), "Trade cancelled")

    # Get current price
    from app.broker.symbols import find_option_token, expiry_from_setting
    info = find_option_token(
        trade.underlying, trade.strike, trade.option_type,
        expiry_from_setting("current_weekly"),
    )
    exit_price = 0.0
    if info and mode == "live":
        exit_price = broker.get_ltp(info["token"], info.get("exchange", "NFO"))
    elif trade.entry_price:
        exit_price = trade.entry_price  # Paper fallback

    if exit_price <= 0:
        exit_price = trade.entry_price or 0

    from app.strategy.engine import _exit_trade, _log
    _exit_trade(trade, exit_price, "MANUAL", mode)

    return _ok(trade.to_dict(), "Trade exited manually")


# ── Stats ─────────────────────────────────────────────────────────────────────

@api_bp.route("/stats/daily", methods=["GET"])
def daily_stats():
    today_str = date.today().isoformat()
    stats = DailyStats.query.filter_by(date=today_str).first()
    if not stats:
        return _ok({
            "date": today_str,
            "trades_taken": 0,
            "winning_trades": 0,
            "losing_trades": 0,
            "realized_pnl": 0.0,
            "mode": Settings.get("paper_trading", True) and "paper" or "live",
        })
    return _ok(stats.to_dict())


@api_bp.route("/stats/weekly", methods=["GET"])
def weekly_stats():
    from datetime import timedelta
    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    stats = DailyStats.query.filter(
        DailyStats.date >= week_start.isoformat()
    ).order_by(DailyStats.date).all()
    return _ok([s.to_dict() for s in stats])


# ── Broker ────────────────────────────────────────────────────────────────────

@api_bp.route("/broker/status", methods=["GET"])
def broker_status():
    connected = broker.is_connected()
    return _ok({
        "connected": connected,
        "mode": "live" if not Settings.get("paper_trading", True) else "paper",
    })


@api_bp.route("/broker/connect", methods=["POST"])
def broker_connect():
    success = broker.connect()
    if success:
        return _ok({"connected": True}, "Connected to Angel One")
    return _err("Failed to connect to Angel One")


@api_bp.route("/broker/disconnect", methods=["POST"])
def broker_disconnect():
    broker.disconnect()
    return _ok({"connected": False}, "Disconnected")


# ── Telegram ──────────────────────────────────────────────────────────────────

@api_bp.route("/telegram/status", methods=["GET"])
def telegram_status():
    configured = telegram.is_configured()
    connected = telegram.is_connected() if configured else False
    return _ok({
        "configured": configured,
        "connected": connected,
    })


@api_bp.route("/telegram/test", methods=["POST"])
def telegram_test():
    """Send a test message to Telegram."""
    success, message = telegram.test_connection()
    if success:
        return _ok({"success": True}, message)
    return _err(message)


@api_bp.route("/telegram/send_status", methods=["POST"])
def telegram_send_status():
    """Send current system status to Telegram."""
    from app.broker import is_connected as broker_connected
    from app.broker.delta import get_btc_spot_price, get_timeframe
    from app.models import Settings
    
    settings = Settings.get_all()
    mode = "LIVE" if settings.get("live_trading") else "PAPER"
    delta_tf = get_timeframe()
    btc_price = get_btc_spot_price()
    
    msg = (
        f"📊 <b>System Status Report</b>\n\n"
        f"🔹 Angel One: {'✓ Connected' if broker_connected() else '✗ Disconnected'}\n"
        f"🔹 Mode: {mode}\n"
        f"🔹 Delta BTC: ${btc_price:,.2f}\n"
        f"🔹 Timeframe: {delta_tf}\n"
        f"🔹 Trading: {'Enabled' if settings.get('trading_enabled') else 'Disabled'}"
    )
    
    try:
        telegram._send(msg)
        return _ok({"success": True}, "Status sent to Telegram")
    except Exception as e:
        return _err(f"Failed to send: {str(e)}")


@api_bp.route("/telegram/send_btc_price", methods=["POST"])
def telegram_send_btc_price():
    """Send current BTC price to Telegram."""
    from app.broker.delta import get_btc_spot_price
    
    price = get_btc_spot_price()
    msg = f"💰 <b>BTC/USD Price Update</b>\n\nCurrent Price: ${price:,.2f}"
    
    try:
        telegram._send(msg)
        return _ok({"success": True}, "BTC price sent to Telegram")
    except Exception as e:
        return _err(f"Failed to send: {str(e)}")


# ── Delta Exchange (BTC Paper Trading) ────────────────────────────────────────

@api_bp.route("/delta/status", methods=["GET"])
def delta_status():
    from app.broker.delta import is_connected, get_paper_pnl, get_btc_spot_price, get_timeframe, get_diagnostics
    connected = is_connected()
    pnl = get_paper_pnl()
    spot = get_btc_spot_price()
    diag = get_diagnostics()
    return _ok({
        "connected": connected,
        "spot_price": spot,
        "realized_pnl": pnl["realized_pnl"],
        "unrealized_pnl": pnl["unrealized_pnl"],
        "total_pnl": pnl["total_pnl"],
        "timeframe": get_timeframe(),
        "diagnostics": diag,
    })


@api_bp.route("/delta/positions", methods=["GET"])
def delta_positions():
    from app.broker.delta import get_paper_positions
    positions = get_paper_positions()
    return _ok(positions)


@api_bp.route("/delta/timeframe", methods=["POST"])
def set_delta_timeframe():
    """Set the timeframe for DELTA_PAPER mode."""
    from app.broker.delta import set_timeframe
    from app.models import Settings
    
    data = request.get_json(force=True, silent=True) or {}
    tf = data.get("timeframe", "3m")
    
    # Validate timeframe
    valid_tfs = ["1m", "3m", "5m", "15m", "30m", "1h", "4h"]
    if tf not in valid_tfs:
        return _err(f"Invalid timeframe. Must be one of: {valid_tfs}")
    
    # Set in delta module
    set_timeframe(tf)
    
    # Store in database settings
    Settings.set("timeframe", tf)
    
    return _ok({"timeframe": tf}, f"Timeframe set to {tf}")


@api_bp.route("/delta/candles/<symbol>", methods=["GET"])
def get_delta_candles(symbol):
    """Get candles for a BTC option symbol."""
    from app.broker.delta import get_candles, get_timeframe
    
    limit = request.args.get("limit", 100, type=int)
    tf = request.args.get("timeframe", None)
    
    candles = get_candles(symbol, timeframe=tf, limit=limit)
    return _ok({
        "symbol": symbol,
        "timeframe": tf or get_timeframe(),
        "candles": candles,
    })


# ── System Health ─────────────────────────────────────────────────────────────

@api_bp.route("/health/system", methods=["GET"])
def system_health():
    """Get complete system health status."""
    scheduler = get_scheduler()
    scheduler_running = scheduler is not None and getattr(scheduler, 'running', False)
    
    # Get last scan/alert times from logs
    last_scan_log = TradeLog.query.filter_by(event_type="SYSTEM").order_by(TradeLog.timestamp.desc()).first()
    last_alert_log = TradeLog.query.filter_by(event_type="SIGNAL").order_by(TradeLog.timestamp.desc()).first()
    
    return _ok({
        "angel_connected": broker.is_connected(),
        "telegram_configured": telegram.is_configured(),
        "telegram_connected": telegram.is_connected() if telegram.is_configured() else False,
        "scheduler_running": scheduler_running,
        "last_scan_time": last_scan_log.timestamp.isoformat() if last_scan_log else None,
        "last_alert_time": last_alert_log.timestamp.isoformat() if last_alert_log else None,
    })


# ── Logs ──────────────────────────────────────────────────────────────────────

@api_bp.route("/logs", methods=["GET"])
def get_logs():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 100, type=int)
    event_type = request.args.get("event_type", None)
    trade_id = request.args.get("trade_id", None)

    query = TradeLog.query
    if event_type:
        query = query.filter_by(event_type=event_type)
    if trade_id:
        query = query.filter_by(trade_id=trade_id)

    logs = query.order_by(TradeLog.timestamp.desc()).limit(per_page).offset((page - 1) * per_page).all()
    total = TradeLog.query.count()

    return _ok({
        "logs": [l.to_dict() for l in logs],
        "total": total,
        "page": page,
    })


@api_bp.route("/logs/clear", methods=["POST"])
def clear_logs():
    TradeLog.query.delete()
    db.session.commit()
    return _ok(None, "Logs cleared")


# ── Engine Control ────────────────────────────────────────────────────────────

@api_bp.route("/engine/tick", methods=["POST"])
def manual_tick():
    """Manually trigger one engine cycle (for testing/debugging)."""
    from flask import current_app
    from app.strategy.engine import run_engine_tick
    try:
        run_engine_tick(current_app._get_current_object())
        return _ok(None, "Engine tick complete")
    except Exception as e:
        return _err(str(e))


# ── Spot Price ────────────────────────────────────────────────────────────────

@api_bp.route("/spot/<underlying>", methods=["GET"])
def get_spot(underlying):
    from app.broker.symbols import get_spot_token
    info = get_spot_token(underlying.upper())
    if not info:
        return _err("Unknown underlying")
    ltp = broker.get_ltp(info["token"], info["exchange"])
    return _ok({"underlying": underlying, "ltp": ltp})
