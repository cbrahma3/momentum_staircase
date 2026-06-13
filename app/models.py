from datetime import datetime
from app import db
import json


class Settings(db.Model):
    __tablename__ = "settings"

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(100), unique=True, nullable=False)
    value = db.Column(db.Text, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    @staticmethod
    def get(key, default=None):
        record = Settings.query.filter_by(key=key).first()
        if record is None:
            return default
        try:
            return json.loads(record.value)
        except Exception:
            return record.value

    @staticmethod
    def set(key, value):
        record = Settings.query.filter_by(key=key).first()
        if record is None:
            record = Settings(key=key, value=json.dumps(value))
            db.session.add(record)
        else:
            record.value = json.dumps(value)
            record.updated_at = datetime.utcnow()
        db.session.commit()

    @staticmethod
    def get_all():
        records = Settings.query.all()
        result = {}
        for r in records:
            try:
                result[r.key] = json.loads(r.value)
            except Exception:
                result[r.key] = r.value
        return result


class Trade(db.Model):
    __tablename__ = "trades"

    id = db.Column(db.Integer, primary_key=True)
    trade_id = db.Column(db.String(50), unique=True, nullable=False)
    mode = db.Column(db.String(20), nullable=False)  # paper / live / backtest

    underlying = db.Column(db.String(20), nullable=False)
    symbol = db.Column(db.String(50), nullable=False)
    strike = db.Column(db.Integer, nullable=False)
    option_type = db.Column(db.String(5), nullable=False)  # CE / PE
    expiry = db.Column(db.String(20), nullable=False)
    lot_size = db.Column(db.Integer, nullable=False)
    num_lots = db.Column(db.Integer, nullable=False)
    quantity = db.Column(db.Integer, nullable=False)

    entry_price = db.Column(db.Float, nullable=True)
    entry_trigger = db.Column(db.Float, nullable=True)  # High0 + buffer
    initial_sl = db.Column(db.Float, nullable=True)  # Low1 at entry
    current_sl = db.Column(db.Float, nullable=True)
    target_1r = db.Column(db.Float, nullable=True)
    target_2r = db.Column(db.Float, nullable=True)

    status = db.Column(db.String(20), default="PENDING")
    # PENDING -> OPEN -> PARTIAL -> CLOSED / CANCELLED

    entry_time = db.Column(db.DateTime, nullable=True)
    exit_time = db.Column(db.DateTime, nullable=True)

    exit_price = db.Column(db.Float, nullable=True)
    exit_reason = db.Column(db.String(50), nullable=True)  # SL / TIME / MANUAL / PARTIAL

    realized_pnl = db.Column(db.Float, default=0.0)
    r_multiple = db.Column(db.Float, nullable=True)

    # Partial exit tracking
    partial_exit_price = db.Column(db.Float, nullable=True)
    partial_exit_time = db.Column(db.DateTime, nullable=True)
    partial_exit_qty = db.Column(db.Integer, default=0)
    sl_moved_to_be = db.Column(db.Boolean, default=False)

    # Raw signal candle data stored as JSON
    signal_candle_data = db.Column(db.Text, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Backtest session reference
    backtest_session_id = db.Column(db.Integer, db.ForeignKey("backtest_sessions.id"), nullable=True)

    def to_dict(self):
        return {
            "id": self.id,
            "trade_id": self.trade_id,
            "mode": self.mode,
            "underlying": self.underlying,
            "symbol": self.symbol,
            "strike": self.strike,
            "option_type": self.option_type,
            "expiry": self.expiry,
            "lot_size": self.lot_size,
            "num_lots": self.num_lots,
            "quantity": self.quantity,
            "entry_price": self.entry_price,
            "entry_trigger": self.entry_trigger,
            "initial_sl": self.initial_sl,
            "current_sl": self.current_sl,
            "target_1r": self.target_1r,
            "target_2r": self.target_2r,
            "status": self.status,
            "entry_time": self.entry_time.isoformat() if self.entry_time else None,
            "exit_time": self.exit_time.isoformat() if self.exit_time else None,
            "exit_price": self.exit_price,
            "exit_reason": self.exit_reason,
            "realized_pnl": self.realized_pnl,
            "r_multiple": self.r_multiple,
            "partial_exit_price": self.partial_exit_price,
            "partial_exit_qty": self.partial_exit_qty,
            "sl_moved_to_be": self.sl_moved_to_be,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class TradeLog(db.Model):
    __tablename__ = "trade_logs"

    id = db.Column(db.Integer, primary_key=True)
    trade_id = db.Column(db.String(50), nullable=True)
    event_type = db.Column(db.String(50), nullable=False)
    # SIGNAL / ENTRY / SL_HIT / SL_TO_BE / PARTIAL_EXIT / TRAIL_SL / EXIT / ERROR / SYSTEM
    message = db.Column(db.Text, nullable=False)
    data = db.Column(db.Text, nullable=True)  # JSON
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "trade_id": self.trade_id,
            "event_type": self.event_type,
            "message": self.message,
            "data": self.data,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }


class BacktestSession(db.Model):
    __tablename__ = "backtest_sessions"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    underlying = db.Column(db.String(20), nullable=False)
    strike_selection = db.Column(db.String(20), nullable=False)
    option_type = db.Column(db.String(5), nullable=False)
    start_date = db.Column(db.String(20), nullable=False)
    end_date = db.Column(db.String(20), nullable=False)
    entry_buffer = db.Column(db.Float, default=1.0)
    num_lots = db.Column(db.Integer, default=1)

    # Results
    total_trades = db.Column(db.Integer, default=0)
    winning_trades = db.Column(db.Integer, default=0)
    losing_trades = db.Column(db.Integer, default=0)
    win_rate = db.Column(db.Float, default=0.0)
    avg_win = db.Column(db.Float, default=0.0)
    avg_loss = db.Column(db.Float, default=0.0)
    profit_factor = db.Column(db.Float, default=0.0)
    expectancy = db.Column(db.Float, default=0.0)
    max_drawdown = db.Column(db.Float, default=0.0)
    total_pnl = db.Column(db.Float, default=0.0)
    avg_r_multiple = db.Column(db.Float, default=0.0)

    equity_curve = db.Column(db.Text, nullable=True)  # JSON list
    status = db.Column(db.String(20), default="RUNNING")  # RUNNING / DONE / FAILED
    error_message = db.Column(db.Text, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    completed_at = db.Column(db.DateTime, nullable=True)

    trades = db.relationship("Trade", backref="backtest_session", lazy=True)

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "underlying": self.underlying,
            "strike_selection": self.strike_selection,
            "option_type": self.option_type,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "entry_buffer": self.entry_buffer,
            "num_lots": self.num_lots,
            "total_trades": self.total_trades,
            "winning_trades": self.winning_trades,
            "losing_trades": self.losing_trades,
            "win_rate": self.win_rate,
            "avg_win": self.avg_win,
            "avg_loss": self.avg_loss,
            "profit_factor": self.profit_factor,
            "expectancy": self.expectancy,
            "max_drawdown": self.max_drawdown,
            "total_pnl": self.total_pnl,
            "avg_r_multiple": self.avg_r_multiple,
            "equity_curve": json.loads(self.equity_curve) if self.equity_curve else [],
            "status": self.status,
            "error_message": self.error_message,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }


class DailyStats(db.Model):
    __tablename__ = "daily_stats"

    id = db.Column(db.Integer, primary_key=True)
    date = db.Column(db.String(20), unique=True, nullable=False)
    trades_taken = db.Column(db.Integer, default=0)
    winning_trades = db.Column(db.Integer, default=0)
    losing_trades = db.Column(db.Integer, default=0)
    realized_pnl = db.Column(db.Float, default=0.0)
    mode = db.Column(db.String(20), default="paper")
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "date": self.date,
            "trades_taken": self.trades_taken,
            "winning_trades": self.winning_trades,
            "losing_trades": self.losing_trades,
            "realized_pnl": self.realized_pnl,
            "mode": self.mode,
        }
