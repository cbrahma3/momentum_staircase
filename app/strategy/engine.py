"""
Live / Paper Trading Engine
============================
Runs on a 3-minute schedule aligned to market candle closes.
Manages the full trade lifecycle: signal → entry → management → exit.
"""
import uuid
import json
import threading
from datetime import datetime, date, time as dtime
from loguru import logger
import pytz

from app.config import Config
from app.models import Settings, Trade, TradeLog, DailyStats, db
from app.strategy import (
    Candle,
    check_entry_conditions,
    calculate_r_levels,
    calculate_r_multiple,
    should_trail_sl,
    is_sl_hit,
)
from app.broker.symbols import (
    expiry_from_setting,
    calculate_strike_for_option,
    find_option_token,
    get_spot_token,
    format_expiry_short,
)
import app.broker as broker
import app.alerts as alerts

_engine_lock = threading.Lock()
IST = pytz.timezone(Config.TIMEZONE)


# ── Logging Helpers ───────────────────────────────────────────────────────────

def _log(event_type: str, message: str, trade_id: str = None, data: dict = None, app=None):
    entry = TradeLog(
        trade_id=trade_id,
        event_type=event_type,
        message=message,
        data=json.dumps(data) if data else None,
        timestamp=datetime.utcnow(),
    )
    db.session.add(entry)
    db.session.commit()
    logger.info(f"[{event_type}] {message}")

    # Emit to dashboard via socketio
    try:
        from app import socketio
        socketio.emit("trade_log", {
            "event_type": event_type,
            "message": message,
            "trade_id": trade_id,
            "timestamp": datetime.now(IST).isoformat(),
        })
    except Exception:
        pass


# ── Settings Helpers ──────────────────────────────────────────────────────────

def _get_settings() -> dict:
    return Settings.get_all()


def _is_trading_active(s: dict) -> bool:
    return bool(s.get("trading_enabled", False))


def _is_market_hours(s: dict) -> bool:
    now = datetime.now(IST).time()
    try:
        start = dtime(*map(int, s.get("start_time", "09:15").split(":")))
        end = dtime(*map(int, s.get("end_time", "15:00").split(":")))
    except Exception:
        start, end = dtime(9, 15), dtime(15, 0)
    return start <= now <= end


def _get_mode(s: dict) -> str:
    if s.get("live_trading") and not s.get("paper_trading"):
        return "live"
    return "paper"


def _get_daily_stats(today_str: str, mode: str) -> DailyStats:
    stats = DailyStats.query.filter_by(date=today_str).first()
    if not stats:
        stats = DailyStats(date=today_str, mode=mode)
        db.session.add(stats)
        db.session.commit()
    return stats


def _check_daily_limits(s: dict, stats: DailyStats) -> tuple:
    """Returns (can_trade: bool, reason: str)"""
    if stats.trades_taken >= s.get("max_trades_per_day", 5):
        return False, f"Max trades/day reached ({stats.trades_taken})"
    if stats.realized_pnl <= -abs(s.get("max_daily_loss", 5000)):
        return False, f"Max daily loss hit (₹{stats.realized_pnl:.2f})"
    if stats.realized_pnl >= s.get("max_daily_profit", 10000):
        return False, f"Max daily profit hit (₹{stats.realized_pnl:.2f})"

    # Count open positions
    open_trades = Trade.query.filter(
        Trade.status.in_(["OPEN", "PARTIAL", "PENDING"])
    ).count()
    if open_trades >= s.get("max_open_positions", 2):
        return False, f"Max open positions reached ({open_trades})"

    return True, ""


# ── Candle Fetching ───────────────────────────────────────────────────────────

def _fetch_candles_for_token(token: str, exchange: str, timeframe: str = None) -> list:
    """
    Fetch last 5 completed candles for a symbol token.
    For NIFTY strategies, always uses 3-minute timeframe.
    For DELTA_PAPER (BTC), uses the configured timeframe.
    """
    from datetime import timedelta
    from app.config import Config
    
    # Determine timeframe - NIFTY is fixed at 3m, DELTA_PAPER uses settings
    tf = timeframe
    if not tf:
        # Check if this is for BTC/Delta
        if "BTC" in token.upper() or exchange == "DELTA":
            from app.models import Settings
            tf = Settings.get("timeframe", "3m")
        else:
            tf = "3m"  # Default for NIFTY
    
    # Map timeframe to API interval
    interval = Config.TIMEFRAME_MAP.get(tf, "THREE_MINUTE")
    
    now = datetime.now(IST)
    to_date = now.strftime("%Y-%m-%d %H:%M")
    from_date = (now - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M")
    
    raw = broker.get_candles(token, exchange, interval, from_date, to_date)
    if not raw or len(raw) < 3:
        return []
    
    # Sort ascending, drop the last candle if it's still forming
    raw.sort(key=lambda x: x["time"])
    
    # Calculate candle window based on timeframe
    tf_minutes = int(tf.replace("m", "").replace("h", "60")) if "m" in tf else int(tf.replace("h", "")) * 60
    current_minute = now.minute
    candle_start_minute = (current_minute // tf_minutes) * tf_minutes if tf_minutes <= 60 else (current_minute // tf_minutes) * tf_minutes
    
    # Be conservative: use all but last as "completed"
    completed = raw[:-1]
    if len(completed) < 3:
        return []
    # Return newest first
    return list(reversed(completed))


# ── Paper Trade Simulation ───────────────────────────────────────────────────

class PaperFill:
    """Simulates order fills at exact price for paper trading."""

    @staticmethod
    def buy(current_price: float, trigger: float) -> float:
        """Return fill price — fills at trigger if current_price >= trigger."""
        if current_price >= trigger:
            return trigger
        return 0.0  # Not triggered

    @staticmethod
    def sell(current_price: float, sl: float) -> float:
        """Return fill at SL (or current_price if gap-down below SL)."""
        return min(current_price, sl)


# ── Core Engine Functions ─────────────────────────────────────────────────────

def _resolve_option_info(s: dict, option_type: str) -> dict:
    """
    Determine the current option to monitor.
    Returns dict with symbol info or empty dict on failure.
    """
    underlying = s.get("underlying", "NIFTY")
    selection = s.get("strike_selection", "ATM")
    expiry_type = s.get("expiry_type", "current_weekly")

    # Get spot price
    spot_info = get_spot_token(underlying)
    if not spot_info:
        return {}

    spot_price = broker.get_ltp(spot_info["token"], spot_info["exchange"])
    if spot_price <= 0:
        logger.warning(f"Could not get spot for {underlying}")
        return {}

    expiry = expiry_from_setting(expiry_type)
    strike = calculate_strike_for_option(spot_price, selection, underlying, option_type)
    info = find_option_token(underlying, strike, option_type, expiry)
    if not info:
        logger.warning(f"No token found for {underlying} {strike} {option_type} {expiry}")
        return {}

    info["spot_price"] = spot_price
    info["underlying"] = underlying
    return info


def _get_or_create_pending_trade(
    s: dict, option_type: str, signal, option_info: dict, mode: str
) -> Trade:
    """Find existing PENDING trade for this symbol or create a new one."""
    symbol = option_info.get("symbol", "")
    existing = Trade.query.filter_by(
        symbol=symbol, status="PENDING", mode=mode
    ).first()

    if existing:
        # Update trigger in case candle changed
        existing.entry_trigger = signal.entry_trigger
        existing.initial_sl = signal.initial_sl
        existing.current_sl = signal.initial_sl
        db.session.commit()
        return existing

    underlying = s.get("underlying", "NIFTY")
    from app.config import Config as C
    lot_size = C.LOT_SIZES.get(underlying, 25)
    num_lots = s.get("num_lots", 1)
    quantity = lot_size * num_lots
    expiry_date = expiry_from_setting(s.get("expiry_type", "current_weekly"))

    r_levels = calculate_r_levels(signal.entry_trigger, signal.initial_sl)

    trade = Trade(
        trade_id=str(uuid.uuid4())[:12].upper(),
        mode=mode,
        underlying=underlying,
        symbol=symbol,
        strike=option_info.get("strike", 0),
        option_type=option_type,
        expiry=format_expiry_short(expiry_date),
        lot_size=lot_size,
        num_lots=num_lots,
        quantity=quantity,
        entry_trigger=signal.entry_trigger,
        initial_sl=signal.initial_sl,
        current_sl=signal.initial_sl,
        target_1r=r_levels["target_1r"],
        target_2r=r_levels["target_2r"],
        status="PENDING",
        signal_candle_data=json.dumps({
            "c0": signal.candle0.__dict__ if signal.candle0 else {},
            "c1": signal.candle1.__dict__ if signal.candle1 else {},
            "c2": signal.candle2.__dict__ if signal.candle2 else {},
        }),
    )
    db.session.add(trade)
    db.session.commit()
    return trade


def _enter_trade(trade: Trade, fill_price: float, mode: str):
    """Mark trade as OPEN after fill."""
    trade.entry_price = fill_price
    trade.status = "OPEN"
    trade.entry_time = datetime.utcnow()

    # Recalculate R levels with actual entry
    r_levels = calculate_r_levels(fill_price, trade.initial_sl)
    trade.target_1r = r_levels["target_1r"]
    trade.target_2r = r_levels["target_2r"]
    db.session.commit()

    # Get timeframe for DELTA_PAPER mode
    timeframe = None
    if trade.underlying == "BTCUSD" or mode == "paper":
        from app.models import Settings
        timeframe = Settings.get("timeframe", "3m")

    _log("ENTRY", f"Trade entered: {trade.symbol} @ {fill_price:.2f}", trade_id=trade.trade_id)
    alerts.alert_entry(trade.symbol, trade.option_type, fill_price, trade.current_sl, trade.quantity, mode, timeframe)

    try:
        from app import socketio
        socketio.emit("trade_update", trade.to_dict())
    except Exception:
        pass


def _manage_open_trade(trade: Trade, current_price: float, last_completed_candle: Candle, mode: str):
    """Handle SL management and exit logic for an open trade."""

    # 1. Check SL hit
    if is_sl_hit(current_price, trade.current_sl):
        _exit_trade(trade, trade.current_sl, "SL", mode)
        return

    # 2. Check 1R → move SL to breakeven
    if not trade.sl_moved_to_be and current_price >= trade.target_1r:
        trade.current_sl = trade.entry_price
        trade.sl_moved_to_be = True
        db.session.commit()
        _log("SL_TO_BE", f"SL moved to breakeven @ {trade.entry_price:.2f}", trade_id=trade.trade_id)
        alerts.alert_sl_to_be(trade.symbol, trade.entry_price, mode)

    # 3. Check 2R → partial exit 50%
    if trade.status == "OPEN" and current_price >= trade.target_2r and trade.partial_exit_qty == 0:
        half_qty = trade.quantity // 2
        if half_qty > 0:
            partial_pnl = (current_price - trade.entry_price) * half_qty
            trade.partial_exit_price = current_price
            trade.partial_exit_time = datetime.utcnow()
            trade.partial_exit_qty = half_qty
            trade.realized_pnl += partial_pnl
            trade.status = "PARTIAL"

            if mode == "live":
                broker.place_order(
                    symbol_token="",
                    trading_symbol=trade.symbol,
                    exchange="NFO",
                    transaction_type="SELL",
                    quantity=half_qty,
                )
            db.session.commit()
            _log("PARTIAL_EXIT", f"50% exit @ {current_price:.2f}, P&L: ₹{partial_pnl:.2f}", trade_id=trade.trade_id)
            alerts.alert_partial_exit(trade.symbol, current_price, half_qty, partial_pnl, mode)

    # 4. Trail SL after 2R: use previous candle low
    if trade.status == "PARTIAL" and last_completed_candle:
        new_sl = last_completed_candle.low
        if should_trail_sl(current_price, new_sl, trade.current_sl):
            old_sl = trade.current_sl
            trade.current_sl = new_sl
            db.session.commit()
            _log("TRAIL_SL", f"SL trailed: {old_sl:.2f} → {new_sl:.2f}", trade_id=trade.trade_id)
            alerts.alert_trail_sl(trade.symbol, new_sl, mode)

        # Check SL after trail
        if is_sl_hit(current_price, trade.current_sl):
            remaining_qty = trade.quantity - trade.partial_exit_qty
            _exit_trade(trade, trade.current_sl, "SL", mode, qty=remaining_qty)


def _exit_trade(trade: Trade, exit_price: float, reason: str, mode: str, qty: int = None):
    """Close trade fully."""
    remaining_qty = qty if qty else (trade.quantity - trade.partial_exit_qty)
    pnl = (exit_price - trade.entry_price) * remaining_qty
    trade.realized_pnl += pnl
    trade.exit_price = exit_price
    trade.exit_time = datetime.utcnow()
    trade.exit_reason = reason
    trade.status = "CLOSED"

    # Calculate R-multiple on full trade
    if trade.entry_price and trade.initial_sl:
        trade.r_multiple = calculate_r_multiple(trade.entry_price, trade.initial_sl, exit_price)

    if mode == "live":
        broker.place_order(
            symbol_token="",
            trading_symbol=trade.symbol,
            exchange="NFO",
            transaction_type="SELL",
            quantity=remaining_qty,
        )
    db.session.commit()

    _log("EXIT", f"Trade closed: {reason} @ {exit_price:.2f} | P&L: ₹{trade.realized_pnl:.2f}", trade_id=trade.trade_id)
    alerts.alert_trade_closed(trade.symbol, exit_price, reason, trade.realized_pnl, trade.r_multiple or 0, mode)

    # Update daily stats
    today_str = date.today().isoformat()
    stats = _get_daily_stats(today_str, mode)
    stats.trades_taken += 1
    stats.realized_pnl += trade.realized_pnl
    if trade.realized_pnl >= 0:
        stats.winning_trades += 1
    else:
        stats.losing_trades += 1
    db.session.commit()

    try:
        from app import socketio
        socketio.emit("trade_update", trade.to_dict())
        socketio.emit("stats_update", stats.to_dict())
    except Exception:
        pass


def _time_exit_open_trades(mode: str):
    """Exit all open trades at end-of-day time."""
    open_trades = Trade.query.filter(
        Trade.status.in_(["OPEN", "PARTIAL"]),
        Trade.mode == mode,
    ).all()

    for trade in open_trades:
        # Get current LTP
        info = find_option_token(
            trade.underlying,
            trade.strike,
            trade.option_type,
            expiry_from_setting("current_weekly"),
        )
        if info:
            ltp = broker.get_ltp(info["token"], info.get("exchange", "NFO"))
        else:
            ltp = trade.entry_price or 0

        _exit_trade(trade, ltp if ltp > 0 else (trade.entry_price or 0), "TIME", mode)


def _cancel_pending_trades(mode: str):
    """Cancel all pending (unconfirmed) trades."""
    pendings = Trade.query.filter_by(status="PENDING", mode=mode).all()
    for t in pendings:
        t.status = "CANCELLED"
    db.session.commit()


# ── Main Engine Tick ──────────────────────────────────────────────────────────

def run_engine_tick(app):
    """
    Called every 3 minutes by the scheduler.
    Complete trading cycle: signal detection + trade management.
    """
    with app.app_context():
        with _engine_lock:
            try:
                _engine_cycle(app)
            except Exception as e:
                logger.exception(f"Engine tick error: {e}")
                alerts.alert_error(f"Engine tick error: {str(e)[:200]}")


def _engine_cycle(app):
    s = _get_settings()

    if not _is_trading_active(s):
        return

    mode = _get_mode(s)
    today_str = date.today().isoformat()
    stats = _get_daily_stats(today_str, mode)
    now = datetime.now(IST)
    now_time = now.time()

    # End of day: time-exit all open trades
    try:
        end_time = dtime(*map(int, s.get("end_time", "15:00").split(":")))
    except Exception:
        end_time = dtime(15, 0)

    if now_time >= end_time:
        _time_exit_open_trades(mode)
        _cancel_pending_trades(mode)
        return

    if not _is_market_hours(s):
        return

    # Connect broker for live mode
    if mode == "live" and not broker.is_connected():
        if not broker.connect():
            _log("ERROR", "Failed to connect to Angel One", app=app)
            return

    # Check daily limits
    can_trade, reason = _check_daily_limits(s, stats)

    # --- Manage existing open/partial trades first ---
    open_trades = Trade.query.filter(
        Trade.status.in_(["OPEN", "PARTIAL"]),
        Trade.mode == mode,
    ).all()

    for trade in open_trades:
        try:
            # Get current LTP
            info = find_option_token(
                trade.underlying, trade.strike, trade.option_type,
                expiry_from_setting(s.get("expiry_type", "current_weekly")),
            )
            if not info:
                continue

            if mode == "live":
                current_price = broker.get_ltp(info["token"], info.get("exchange", "NFO"))
            else:
                # Paper mode: use candles for simulation
                candles = _fetch_candles_for_token(info["token"], info.get("exchange", "NFO"))
                if not candles or len(candles) == 0:
                    continue
                current_price = candles[0].get("close", 0) if isinstance(candles[0], dict) else candles[0].close

            if current_price <= 0:
                continue

            # Get last completed candle for trailing
            candles_raw = _fetch_candles_for_token(info["token"], info.get("exchange", "NFO"))
            last_candle = None
            if candles_raw and len(candles_raw) >= 1:
                c = candles_raw[0]
                last_candle = Candle.from_dict(c) if isinstance(c, dict) else c

            _manage_open_trade(trade, current_price, last_candle, mode)

        except Exception as e:
            logger.error(f"Error managing trade {trade.trade_id}: {e}")

    # --- Check pending trades (entry trigger) ---
    pending_trades = Trade.query.filter_by(status="PENDING", mode=mode).all()
    for trade in pending_trades:
        try:
            info = find_option_token(
                trade.underlying, trade.strike, trade.option_type,
                expiry_from_setting(s.get("expiry_type", "current_weekly")),
            )
            if not info:
                trade.status = "CANCELLED"
                db.session.commit()
                continue

            if mode == "live":
                current_price = broker.get_ltp(info["token"], info.get("exchange", "NFO"))
            else:
                candles = _fetch_candles_for_token(info["token"], info.get("exchange", "NFO"))
                if not candles:
                    trade.status = "CANCELLED"
                    db.session.commit()
                    continue
                c = candles[0]
                current_price = c.get("high", 0) if isinstance(c, dict) else c.high

            if current_price <= 0:
                trade.status = "CANCELLED"
                db.session.commit()
                continue

            # Check if trigger was hit (current candle high >= trigger)
            if current_price >= trade.entry_trigger:
                if mode == "paper":
                    fill_price = trade.entry_trigger  # Paper fill at trigger
                else:
                    # Live: place market order
                    resp = broker.place_order(
                        symbol_token=info["token"],
                        trading_symbol=trade.symbol,
                        exchange=info.get("exchange", "NFO"),
                        transaction_type="BUY",
                        quantity=trade.quantity,
                    )
                    fill_price = trade.entry_trigger  # Use trigger as approximation
                _enter_trade(trade, fill_price, mode)
            else:
                # Pending trigger not hit in this candle — cancel setup
                trade.status = "CANCELLED"
                db.session.commit()
                _log("SYSTEM", f"Pending entry cancelled — trigger not hit: {trade.symbol}", trade_id=trade.trade_id)

        except Exception as e:
            logger.error(f"Error checking pending trade {trade.trade_id}: {e}")

    # --- Scan for new signals if limits allow ---
    if not can_trade:
        return

    for option_type in ["CE", "PE"]:
        if option_type == "CE" and not s.get("ce_enabled", True):
            continue
        if option_type == "PE" and not s.get("pe_enabled", True):
            continue

        try:
            option_info = _resolve_option_info(s, option_type)
            if not option_info:
                continue

            token = option_info.get("token", "")
            exchange = option_info.get("exchange", "NFO")

            candles_raw = _fetch_candles_for_token(token, exchange)
            if not candles_raw or len(candles_raw) < 3:
                continue

            signal = check_entry_conditions(candles_raw, s.get("entry_buffer", 1.0))

            if signal.triggered:
                _log("SIGNAL", f"Signal: {option_info['symbol']} | Trigger: {signal.entry_trigger} | SL: {signal.initial_sl}")
                alerts.alert_signal(option_info["symbol"], option_type, signal.entry_trigger, signal.initial_sl, mode)

                # Create pending trade
                _get_or_create_pending_trade(s, option_type, signal, option_info, mode)

        except Exception as e:
            logger.error(f"Signal scan error [{option_type}]: {e}")
