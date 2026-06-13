"""
Telegram notification module.
Sends alerts for all trading events.
"""
import os
import requests
from loguru import logger

_BOT_TOKEN = None
_CHAT_ID = None


def _get_credentials():
    global _BOT_TOKEN, _CHAT_ID
    _BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    _CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")


def _send(message: str):
    _get_credentials()
    if not _BOT_TOKEN or not _CHAT_ID:
        logger.debug("Telegram not configured — skipping alert")
        return

    url = f"https://api.telegram.org/bot{_BOT_TOKEN}/sendMessage"
    try:
        resp = requests.post(
            url,
            json={"chat_id": _CHAT_ID, "text": message, "parse_mode": "HTML"},
            timeout=10,
        )
        if not resp.ok:
            logger.warning(f"Telegram send failed: {resp.text}")
    except Exception as e:
        logger.error(f"Telegram error: {e}")


def alert_signal(symbol: str, option_type: str, entry_trigger: float, initial_sl: float, mode: str):
    emoji = "🟢" if option_type == "CE" else "🔴"
    _send(
        f"{emoji} <b>SIGNAL [{mode.upper()}]</b>\n"
        f"Symbol: <code>{symbol}</code>\n"
        f"Type: {option_type}\n"
        f"Entry Trigger: {entry_trigger:.2f}\n"
        f"Initial SL: {initial_sl:.2f}"
    )


def alert_entry(symbol: str, option_type: str, entry_price: float, sl: float, qty: int, mode: str):
    emoji = "🟢" if option_type == "CE" else "🔴"
    _send(
        f"{emoji} <b>ENTRY [{mode.upper()}]</b>\n"
        f"Symbol: <code>{symbol}</code>\n"
        f"Entry: {entry_price:.2f}\n"
        f"SL: {sl:.2f}\n"
        f"Qty: {qty}"
    )


def alert_sl_to_be(symbol: str, entry_price: float, mode: str):
    _send(
        f"🔵 <b>SL → BREAKEVEN [{mode.upper()}]</b>\n"
        f"Symbol: <code>{symbol}</code>\n"
        f"SL moved to entry: {entry_price:.2f}"
    )


def alert_partial_exit(symbol: str, exit_price: float, qty: int, pnl: float, mode: str):
    _send(
        f"🟡 <b>PARTIAL EXIT [{mode.upper()}]</b>\n"
        f"Symbol: <code>{symbol}</code>\n"
        f"Exit Price: {exit_price:.2f}\n"
        f"Qty: {qty}\n"
        f"P&L: ₹{pnl:.2f}"
    )


def alert_trail_sl(symbol: str, new_sl: float, mode: str):
    _send(
        f"🔄 <b>TRAIL SL [{mode.upper()}]</b>\n"
        f"Symbol: <code>{symbol}</code>\n"
        f"New SL: {new_sl:.2f}"
    )


def alert_trade_closed(symbol: str, exit_price: float, exit_reason: str, pnl: float, r_multiple: float, mode: str):
    sign = "✅" if pnl >= 0 else "❌"
    _send(
        f"{sign} <b>TRADE CLOSED [{mode.upper()}]</b>\n"
        f"Symbol: <code>{symbol}</code>\n"
        f"Exit: {exit_price:.2f}\n"
        f"Reason: {exit_reason}\n"
        f"P&L: ₹{pnl:.2f}\n"
        f"R-Multiple: {r_multiple:.2f}R"
    )


def alert_error(message: str):
    _send(
        f"🚨 <b>SYSTEM ERROR</b>\n"
        f"<code>{message}</code>"
    )


def alert_system(message: str):
    _send(f"ℹ️ <b>SYSTEM</b>\n{message}")
