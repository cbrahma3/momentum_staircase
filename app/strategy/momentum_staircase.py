"""
MOMENTUM STAIRCASE STRATEGY
============================
Timeframe: 3-minute option premium chart
No indicators. Pure price action.

Entry conditions (all 7 must be TRUE):
  1. High0 > High1         - Higher high
  2. High1 > High2         - Sequential higher high
  3. Low0 > Low1           - Higher low
  4. Low1 > Low2           - Sequential higher low
  5. Close0 > High1        - Current close breaks above prior high
  6. Close2 > Open2        - Candle 2 is bullish
  7. Close0 > Open0        - Candle 0 is bullish

Candle indexing: 0 = most recent completed candle, 1 = prior, 2 = two back.
"""
from dataclasses import dataclass
from typing import Optional


@dataclass
class Candle:
    time: str
    open: float
    high: float
    low: float
    close: float
    volume: int = 0

    @classmethod
    def from_dict(cls, d: dict) -> "Candle":
        return cls(
            time=str(d.get("time", "")),
            open=float(d.get("open", 0)),
            high=float(d.get("high", 0)),
            low=float(d.get("low", 0)),
            close=float(d.get("close", 0)),
            volume=int(d.get("volume", 0)),
        )


@dataclass
class Signal:
    triggered: bool
    entry_trigger: float    # High0 + buffer
    initial_sl: float       # Low1
    candle0: Optional[Candle] = None
    candle1: Optional[Candle] = None
    candle2: Optional[Candle] = None
    reason: str = ""


def check_entry_conditions(candles: list, entry_buffer: float = 1.0) -> Signal:
    """
    Evaluate Momentum Staircase entry conditions on 3 completed candles.
    candles: list of Candle or dict objects, newest first [c0, c1, c2, ...]
    Returns Signal with triggered=True if all 7 conditions pass.
    """
    if len(candles) < 3:
        return Signal(triggered=False, entry_trigger=0, initial_sl=0, reason="Not enough candles")

    # Normalize to Candle objects
    c = []
    for x in candles[:3]:
        if isinstance(x, dict):
            c.append(Candle.from_dict(x))
        else:
            c.append(x)

    c0, c1, c2 = c[0], c[1], c[2]

    # Validate no zero values
    for candle in [c0, c1, c2]:
        if candle.high == 0 or candle.low == 0 or candle.open == 0 or candle.close == 0:
            return Signal(triggered=False, entry_trigger=0, initial_sl=0, reason="Zero price in candle data")

    conditions = {
        "High0 > High1": c0.high > c1.high,
        "High1 > High2": c1.high > c2.high,
        "Low0 > Low1": c0.low > c1.low,
        "Low1 > Low2": c1.low > c2.low,
        "Close0 > High1": c0.close > c1.high,
        "Close2 > Open2": c2.close > c2.open,
        "Close0 > Open0": c0.close > c0.open,
    }

    failed = [k for k, v in conditions.items() if not v]

    if failed:
        return Signal(
            triggered=False,
            entry_trigger=0,
            initial_sl=0,
            candle0=c0,
            candle1=c1,
            candle2=c2,
            reason=f"Failed: {', '.join(failed)}",
        )

    entry_trigger = round(c0.high + entry_buffer, 2)
    initial_sl = round(c1.low, 2)

    return Signal(
        triggered=True,
        entry_trigger=entry_trigger,
        initial_sl=initial_sl,
        candle0=c0,
        candle1=c1,
        candle2=c2,
        reason="All 7 conditions met",
    )


def calculate_r_levels(entry_price: float, initial_sl: float) -> dict:
    """
    Calculate 1R and 2R targets.
    Risk = entry_price - initial_sl
    1R target = entry_price + 1 * risk
    2R target = entry_price + 2 * risk
    """
    risk = entry_price - initial_sl
    if risk <= 0:
        return {"risk": 0, "target_1r": entry_price, "target_2r": entry_price}
    return {
        "risk": round(risk, 2),
        "target_1r": round(entry_price + risk, 2),
        "target_2r": round(entry_price + 2 * risk, 2),
    }


def calculate_r_multiple(entry_price: float, initial_sl: float, exit_price: float) -> float:
    """Calculate R-multiple for a closed trade."""
    risk = entry_price - initial_sl
    if risk <= 0:
        return 0.0
    return round((exit_price - entry_price) / risk, 2)


def should_trail_sl(current_price: float, new_sl_candidate: float, current_sl: float) -> bool:
    """
    Trail SL only if new candidate is HIGHER than existing SL.
    Prevents SL from moving backwards.
    """
    return new_sl_candidate > current_sl


def is_sl_hit(current_price: float, stop_loss: float) -> bool:
    """Check if current price has hit or gone below stop loss."""
    return current_price <= stop_loss
