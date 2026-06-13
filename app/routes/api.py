import json
from datetime import datetime, date
from flask import Blueprint, request, jsonify
from loguru import logger

from app.models import Settings, Trade, TradeLog, DailyStats, db
import app.broker as broker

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
