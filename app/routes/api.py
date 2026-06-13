railway-deployment-and-system-health-monitoring-2998e
from flask import Blueprint, jsonify, request
from app.broker.angel import angel_broker
from app.broker.delta import delta_broker
from app.alerts.telegram import telegram_bot
from app.strategy.engine import strategy_engine
from app.models import db, Settings, Trade, Signal
from datetime import datetime
import logging

api = Blueprint('api', __name__)
logger = logging.getLogger(__name__)

@api.route('/health')
def health_check():
    """System health check"""
    return jsonify({
        'status': 'healthy',
        'timestamp': datetime.now().isoformat(),
        'services': {
            'database': 'connected' if db else 'disconnected',
            'engine': 'running' if strategy_engine.running else 'stopped'
        }
    })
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
main

@api.route('/angel/status')
def angel_status():
    """Get Angel One connection status"""
    try:
        diag = angel_broker.get_diagnostics()
        return jsonify(diag)
    except Exception as e:
        logger.error(f"Angel status error: {e}")
        return jsonify({'connected': False, 'error': str(e)}), 500

@api.route('/delta/status')
def delta_status():
    """Get Delta Exchange connection status"""
    try:
        diag = delta_broker.get_diagnostics()
        return jsonify(diag)
    except Exception as e:
        logger.error(f"Delta status error: {e}")
        return jsonify({'connected': False, 'error': str(e)}), 500

@api.route('/delta/timeframe', methods=['POST'])
def set_delta_timeframe():
    """Set Delta Exchange timeframe"""
    try:
        data = request.json
        tf = data.get('timeframe', '3m')
        
        # Validate timeframe
        valid_tfs = ['1m', '3m', '5m', '15m', '30m', '1h', '4h']
        if tf not in valid_tfs:
            return jsonify({'success': False, 'error': 'Invalid timeframe'}), 400
        
        # Update in database
        setting = Settings.query.filter_by(key='timeframe').first()
        if not setting:
            setting = Settings(key='timeframe', value=tf)
            db.session.add(setting)
        else:
            setting.value = tf
        
        db.session.commit()
        
        # Update delta broker
        delta_broker.set_timeframe(tf)
        
        logger.info(f"Timeframe changed to: {tf}")
        return jsonify({'success': True, 'timeframe': tf})
    except Exception as e:
        logger.error(f"Set timeframe error: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500

@api.route('/delta/candles/<symbol>')
def get_delta_candles(symbol):
    """Get candles for a symbol"""
    try:
        tf = request.args.get('timeframe', delta_broker.timeframe)
        limit = int(request.args.get('limit', 50))
        
        candles = delta_broker.get_candles(symbol, timeframe=tf, limit=limit)
        
        return jsonify({
            'symbol': symbol,
            'timeframe': tf,
            'count': len(candles),
            'candles': [
                {
                    'time': c['timestamp'].isoformat(),
                    'open': c['open'],
                    'high': c['high'],
                    'low': c['low'],
                    'close': c['close'],
                    'volume': c['volume']
                } for c in candles
            ]
        })
    except Exception as e:
        logger.error(f"Get candles error: {e}")
        return jsonify({'error': str(e)}), 500

@api.route('/telegram/test', methods=['POST'])
def send_telegram_test():
    """Send a test Telegram message"""
    try:
        if not telegram_bot:
            return jsonify({'success': False, 'error': 'Telegram bot not initialized'}), 500
        
        message = (
            "🧪 *TEST ALERT*\n\n"
            "System is working correctly.\n"
            f"Time: {datetime.now().strftime('%H:%M:%S')}\n"
            "Mode: PAPER TRADING"
        )
        
        result = telegram_bot.send_message(message)
        return jsonify({'success': result, 'message': 'Test sent' if result else 'Failed to send'})
    except Exception as e:
        logger.error(f"Telegram test error: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500

@api.route('/telegram/status', methods=['GET'])
def get_telegram_status():
    """Get Telegram bot status"""
    try:
        if not telegram_bot:
            return jsonify({'connected': False, 'error': 'Bot not initialized'})
        
        return jsonify({
            'connected': telegram_bot.connected,
            'chat_id_set': bool(telegram_bot.chat_id),
            'last_message_time': telegram_bot.last_message_time.isoformat() if telegram_bot.last_message_time else None
        })
    except Exception as e:
        return jsonify({'connected': False, 'error': str(e)}), 500

@api.route('/engine/status')
def engine_status():
    """Get strategy engine status"""
    try:
        stats = strategy_engine.get_stats()
        return jsonify(stats)
    except Exception as e:
        logger.error(f"Engine status error: {e}")
        return jsonify({'error': str(e)}), 500

@api.route('/engine/start', methods=['POST'])
def start_engine():
    """Start strategy engine"""
    try:
        strategy_engine.start()
        return jsonify({'success': True, 'message': 'Engine started'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@api.route('/engine/stop', methods=['POST'])
def stop_engine():
    """Stop strategy engine"""
    try:
        strategy_engine.stop()
        return jsonify({'success': True, 'message': 'Engine stopped'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@api.route('/trades/open')
def get_open_trades():
    """Get open trades"""
    try:
        trades = Trade.query.filter_by(is_closed=False).order_by(Trade.entry_time.desc()).all()
        return jsonify({
            'count': len(trades),
            'trades': [t.to_dict() for t in trades]
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@api.route('/trades/history')
def get_trade_history():
    """Get trade history"""
    try:
        limit = int(request.args.get('limit', 50))
        trades = Trade.query.filter_by(is_closed=True).order_by(Trade.exit_time.desc()).limit(limit).all()
        return jsonify({
            'count': len(trades),
            'trades': [t.to_dict() for t in trades]
        })
railway-deployment-and-system-health-monitoring-2998e
    except Exception as e:
        return jsonify({'error': str(e)}), 500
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


# ── Delta Exchange (BTC Paper Trading) ────────────────────────────────────────

@api_bp.route("/delta/status", methods=["GET"])
def delta_status():
    from app.broker.delta import is_connected, get_paper_pnl, get_btc_spot_price, get_timeframe
    connected = is_connected()
    pnl = get_paper_pnl()
    spot = get_btc_spot_price()
    return _ok({
        "connected": connected,
        "spot_price": spot,
        "realized_pnl": pnl["realized_pnl"],
        "unrealized_pnl": pnl["unrealized_pnl"],
        "total_pnl": pnl["total_pnl"],
        "timeframe": get_timeframe(),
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
main

@api.route('/settings', methods=['GET'])
def get_settings():
    """Get all settings"""
    try:
        settings = Settings.query.all()
        result = {s.key: s.value for s in settings}
        return jsonify(result)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@api.route('/settings', methods=['POST'])
def save_settings():
    """Save settings"""
    try:
        data = request.json
        for key, value in data.items():
            setting = Settings.query.filter_by(key=key).first()
            if not setting:
                setting = Settings(key=key, value=str(value))
                db.session.add(setting)
            else:
                setting.value = str(value)
        
        db.session.commit()
        
        # Apply specific settings
        if 'timeframe' in data:
            delta_broker.set_timeframe(data['timeframe'])
        
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
