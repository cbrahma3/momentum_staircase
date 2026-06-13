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
    except Exception as e:
        return jsonify({'error': str(e)}), 500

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
