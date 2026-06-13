"""
Backtest Engine
===============
Runs the same Momentum Staircase strategy logic against historical candle data.
Uses Angel One historical API if available, otherwise uses synthetic data for testing.
"""
import uuid
import json
from datetime import datetime, date, timedelta, time as dtime
from loguru import logger
import pytz

from app.config import Config
from app.models import Trade, TradeLog, BacktestSession, db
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
    find_option_token,
    get_spot_token,
    format_expiry_short,
    calculate_strike_for_option,
)
import app.broker as broker

IST = pytz.timezone(Config.TIMEZONE)

MARKET_OPEN = dtime(9, 15)
MARKET_CLOSE = dtime(15, 30)
CANDLE_MINUTES = 3


def _generate_candle_times(day: date) -> list:
    """Generate all 3-min candle start times for a trading day."""
    times = []
    current = datetime.combine(day, MARKET_OPEN)
    end = datetime.combine(day, MARKET_CLOSE)
    while current < end:
        times.append(current)
        current += timedelta(minutes=CANDLE_MINUTES)
    return times


def _fetch_historical_candles(token: str, exchange: str, day: date) -> list:
    """
    Fetch complete 3-min candle history for a trading day.
    Returns list of Candle objects sorted ascending (oldest first).
    """
    from_date = datetime.combine(day, MARKET_OPEN).strftime("%Y-%m-%d %H:%M")
    to_date = datetime.combine(day, MARKET_CLOSE).strftime("%Y-%m-%d %H:%M")

    logger.info(f"Fetching candles for {token} on {day}: {from_date} to {to_date}")
    
    raw = broker.get_candles(token, exchange, "THREE_MINUTE", from_date, to_date)
    
    if not raw:
        logger.warning(f"No candles returned for {token} on {day}")
        # Log diagnostic info
        if broker.is_connected():
            logger.warning(f"Broker is connected but no data returned - API may have no data for this date")
        else:
            logger.warning(f"Broker is NOT connected - cannot fetch historical data")
        return []

    logger.info(f"Fetched {len(raw)} candles for {token} on {day}")
    
    # Validate candle data
    if raw:
        first_candle = raw[0]
        last_candle = raw[-1]
        logger.debug(f"First candle: {first_candle.get('time')} | Last candle: {last_candle.get('time')}")
    
    raw.sort(key=lambda x: x["time"])
    candles = [Candle.from_dict(c) for c in raw]
    return candles


def _simulate_day(
    session_id: int,
    day: date,
    candles: list,
    underlying: str,
    strike: int,
    option_type: str,
    expiry: date,
    entry_buffer: float,
    num_lots: int,
    lot_size: int,
) -> list:
    """
    Simulate one trading day.
    Returns list of Trade records created.
    """
    from app.config import Config as C

    trades_today = []
    open_trade = None  # Only 1 trade at a time per session per day
    pending_signal = None  # Signal waiting for next candle entry
    pending_trigger = None
    pending_sl = None
    pending_candle_index = None

    quantity = num_lots * lot_size

    for i in range(2, len(candles)):  # Need at least 3 candles
        c0 = candles[i]      # Current (most recently completed)
        c1 = candles[i - 1]
        c2 = candles[i - 2]

        candle_time = c0.time

        # Parse candle time
        try:
            if isinstance(candle_time, str):
                ct = datetime.fromisoformat(candle_time.replace("Z", "+00:00"))
            else:
                ct = candle_time
            ct_time = ct.time() if hasattr(ct, "time") else dtime(15, 30)
        except Exception:
            ct_time = dtime(9, 15)

        # End of day time exit
        if ct_time >= dtime(15, 0):
            if open_trade and open_trade.status in ("OPEN", "PARTIAL"):
                remaining_qty = open_trade.quantity - open_trade.partial_exit_qty
                pnl = (c0.close - open_trade.entry_price) * remaining_qty
                open_trade.realized_pnl += pnl
                open_trade.exit_price = c0.close
                open_trade.exit_time = datetime.utcnow()
                open_trade.exit_reason = "TIME"
                open_trade.status = "CLOSED"
                open_trade.r_multiple = calculate_r_multiple(
                    open_trade.entry_price, open_trade.initial_sl, c0.close
                )
                db.session.commit()
                trades_today.append(open_trade)
                open_trade = None
            break

        # --- Check pending entry from previous signal ---
        if pending_signal and open_trade is None:
            # Entry valid only for the NEXT candle after signal
            # Check if high of this candle >= trigger
            if c0.high >= pending_trigger:
                fill_price = pending_trigger
                r_levels = calculate_r_levels(fill_price, pending_sl)
                trade = Trade(
                    trade_id=f"BT-{session_id}-{str(uuid.uuid4())[:8].upper()}",
                    mode="backtest",
                    underlying=underlying,
                    symbol=f"{underlying}{strike}{option_type}",
                    strike=strike,
                    option_type=option_type,
                    expiry=format_expiry_short(expiry),
                    lot_size=lot_size,
                    num_lots=num_lots,
                    quantity=quantity,
                    entry_price=fill_price,
                    entry_trigger=pending_trigger,
                    initial_sl=pending_sl,
                    current_sl=pending_sl,
                    target_1r=r_levels["target_1r"],
                    target_2r=r_levels["target_2r"],
                    status="OPEN",
                    entry_time=datetime.utcnow(),
                    backtest_session_id=session_id,
                )
                db.session.add(trade)
                db.session.commit()
                open_trade = trade
            else:
                # Trigger not hit — cancel setup
                pass
            pending_signal = None
            pending_trigger = None
            pending_sl = None

        # --- Manage open trade ---
        if open_trade and open_trade.status in ("OPEN", "PARTIAL"):
            # Use OHLC of current candle to check SL and targets

            # Check SL on candle low
            if open_trade.current_sl and c0.low <= open_trade.current_sl:
                remaining_qty = open_trade.quantity - open_trade.partial_exit_qty
                exit_price = open_trade.current_sl  # Filled at SL
                # If gap down below SL, fill at open
                if c0.open < open_trade.current_sl:
                    exit_price = c0.open
                pnl = (exit_price - open_trade.entry_price) * remaining_qty
                open_trade.realized_pnl += pnl
                open_trade.exit_price = exit_price
                open_trade.exit_time = datetime.utcnow()
                open_trade.exit_reason = "SL"
                open_trade.status = "CLOSED"
                open_trade.r_multiple = calculate_r_multiple(
                    open_trade.entry_price, open_trade.initial_sl, exit_price
                )
                db.session.commit()
                trades_today.append(open_trade)
                open_trade = None
                pending_signal = None
                continue

            # Check 1R target
            if not open_trade.sl_moved_to_be and open_trade.target_1r and c0.high >= open_trade.target_1r:
                open_trade.current_sl = open_trade.entry_price
                open_trade.sl_moved_to_be = True
                db.session.commit()

            # Check 2R target → partial exit
            if (open_trade.status == "OPEN" and open_trade.target_2r
                    and c0.high >= open_trade.target_2r and open_trade.partial_exit_qty == 0):
                half_qty = open_trade.quantity // 2
                if half_qty > 0:
                    partial_pnl = (open_trade.target_2r - open_trade.entry_price) * half_qty
                    open_trade.partial_exit_price = open_trade.target_2r
                    open_trade.partial_exit_time = datetime.utcnow()
                    open_trade.partial_exit_qty = half_qty
                    open_trade.realized_pnl += partial_pnl
                    open_trade.status = "PARTIAL"
                    db.session.commit()

            # Trail SL on PARTIAL trades: previous completed candle low
            if open_trade.status == "PARTIAL" and c1:
                new_sl = c1.low
                if should_trail_sl(c0.close, new_sl, open_trade.current_sl):
                    open_trade.current_sl = new_sl
                    db.session.commit()

        # --- Scan for new signal if no open trade ---
        if open_trade is None and pending_signal is None:
            signal = check_entry_conditions([c0, c1, c2], entry_buffer)
            if signal.triggered:
                pending_signal = signal
                pending_trigger = signal.entry_trigger
                pending_sl = signal.initial_sl

    return trades_today


def run_backtest(session_id: int, app):
    """
    Main backtest runner — called in background thread.
    Iterates each trading day, fetches candles, simulates trades.
    """
    with app.app_context():
        session = BacktestSession.query.get(session_id)
        if not session:
            logger.error(f"Backtest session {session_id} not found")
            return

        try:
            _run_backtest_internal(session, app)
        except Exception as e:
            logger.exception(f"Backtest {session_id} failed: {e}")
            session.status = "FAILED"
            session.error_message = str(e)[:500]
            db.session.commit()


def _run_backtest_internal(session: BacktestSession, app):
    from app.config import Config as C

    underlying = session.underlying
    strike_selection = session.strike_selection
    option_type = session.option_type
    entry_buffer = session.entry_buffer
    num_lots = session.num_lots
    lot_size = C.LOT_SIZES.get(underlying, 25)

    start = date.fromisoformat(session.start_date)
    end = date.fromisoformat(session.end_date)

    # Collect all trading days
    all_days = []
    current = start
    while current <= end:
        if current.weekday() < 5:  # Monday=0 ... Friday=4
            all_days.append(current)
        current += timedelta(days=1)

    all_trades = []
    equity = 0.0
    equity_curve = []

    spot_info = get_spot_token(underlying)

    for day in all_days:
        # Determine expiry for this day
        expiry = expiry_from_setting("current_weekly")
        # Use the Thursday on or after this day
        days_to_thu = (3 - day.weekday()) % 7
        if days_to_thu == 0:
            expiry = day
        else:
            expiry = day + timedelta(days=days_to_thu)

        # Try to get spot to determine strike
        # In backtest, we approximate spot from index candle data
        spot_price = 0.0
        if spot_info and broker.is_connected():
            from_date = datetime.combine(day, MARKET_OPEN).strftime("%Y-%m-%d %H:%M")
            to_date = (datetime.combine(day, MARKET_OPEN) + timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M")
            logger.info(f"Fetching spot candles for {underlying} on {day}")
            spot_candles = broker.get_candles(spot_info["token"], spot_info["exchange"], "THREE_MINUTE", from_date, to_date)
            if spot_candles:
                spot_price = spot_candles[0].get("close", 0)
                logger.info(f"Spot price for {underlying} on {day}: {spot_price}")
            else:
                logger.warning(f"No spot candles for {underlying} on {day} - API returned empty")
        
        if not broker.is_connected():
            logger.error(f"Broker not connected - cannot fetch spot data for backtest")
            session.status = "FAILED"
            session.error_message = f"Broker not connected. Please connect to Angel One before running backtest."
            db.session.commit()
            return

        if spot_price <= 0:
            logger.warning(f"No spot for {underlying} on {day} — skipping")
            continue

        strike = calculate_strike_for_option(spot_price, strike_selection, underlying, option_type)
        option_info = find_option_token(underlying, strike, option_type, expiry)

        if not option_info:
            logger.warning(f"No option token for {underlying} {strike} {option_type} {expiry} on {day}")
            continue

        candles = _fetch_historical_candles(option_info["token"], option_info.get("exchange", "NFO"), day)
        if len(candles) < 3:
            logger.warning(f"Not enough candles for {day}: {len(candles)}")
            continue

        day_trades = _simulate_day(
            session_id=session.id,
            day=day,
            candles=candles,
            underlying=underlying,
            strike=strike,
            option_type=option_type,
            expiry=expiry,
            entry_buffer=entry_buffer,
            num_lots=num_lots,
            lot_size=lot_size,
        )

        for t in day_trades:
            if t.status == "CLOSED":
                equity += t.realized_pnl
                equity_curve.append({
                    "date": day.isoformat(),
                    "pnl": round(t.realized_pnl, 2),
                    "equity": round(equity, 2),
                    "trade_id": t.trade_id,
                })
                all_trades.append(t)

    # Calculate statistics
    _update_session_stats(session, all_trades, equity_curve)
    logger.info(f"Backtest {session.id} complete: {len(all_trades)} trades")


def _update_session_stats(session: BacktestSession, trades: list, equity_curve: list):
    closed = [t for t in trades if t.status == "CLOSED"]
    total = len(closed)

    if total == 0:
        session.total_trades = 0
        session.status = "DONE"
        session.equity_curve = json.dumps([])
        session.completed_at = datetime.utcnow()
        db.session.commit()
        return

    winners = [t for t in closed if t.realized_pnl > 0]
    losers = [t for t in closed if t.realized_pnl <= 0]

    win_pnls = [t.realized_pnl for t in winners]
    loss_pnls = [abs(t.realized_pnl) for t in losers]

    total_win = sum(win_pnls)
    total_loss = sum(loss_pnls)
    avg_win = total_win / len(winners) if winners else 0
    avg_loss = total_loss / len(losers) if losers else 0
    profit_factor = total_win / total_loss if total_loss > 0 else float("inf")
    win_rate = len(winners) / total * 100

    r_multiples = [t.r_multiple for t in closed if t.r_multiple is not None]
    avg_r = sum(r_multiples) / len(r_multiples) if r_multiples else 0

    # Expectancy = (win_rate * avg_win) - (loss_rate * avg_loss)
    loss_rate = (total - len(winners)) / total
    expectancy = (win_rate / 100 * avg_win) - (loss_rate * avg_loss)

    # Max drawdown from equity curve
    max_drawdown = 0.0
    peak = 0.0
    running = 0.0
    for point in equity_curve:
        running = point["equity"]
        if running > peak:
            peak = running
        dd = peak - running
        if dd > max_drawdown:
            max_drawdown = dd

    session.total_trades = total
    session.winning_trades = len(winners)
    session.losing_trades = len(losers)
    session.win_rate = round(win_rate, 2)
    session.avg_win = round(avg_win, 2)
    session.avg_loss = round(avg_loss, 2)
    session.profit_factor = round(profit_factor, 2) if profit_factor != float("inf") else 9999.0
    session.expectancy = round(expectancy, 2)
    session.max_drawdown = round(max_drawdown, 2)
    session.total_pnl = round(sum(t.realized_pnl for t in closed), 2)
    session.avg_r_multiple = round(avg_r, 2)
    session.equity_curve = json.dumps(equity_curve)
    session.status = "DONE"
    session.completed_at = datetime.utcnow()
    db.session.commit()
