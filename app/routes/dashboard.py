from flask import Blueprint, render_template, redirect, url_for
from app.models import Settings, DailyStats, Trade
from datetime import date

dashboard_bp = Blueprint("dashboard", __name__)


def _get_daily_stats():
    today = date.today().isoformat()
    stats = DailyStats.query.filter_by(date=today).first()
    if not stats:
        return {
            "trades_taken": 0,
            "winning_trades": 0,
            "losing_trades": 0,
            "realized_pnl": 0.0,
            "mode": "paper",
        }
    return stats.to_dict()


@dashboard_bp.route("/")
def index():
    return redirect(url_for("dashboard.overview"))


@dashboard_bp.route("/overview")
def overview():
    settings = Settings.get_all()
    daily = _get_daily_stats()
    open_trades = Trade.query.filter(Trade.status.in_(["OPEN", "PARTIAL", "PENDING"])).all()
    return render_template(
        "pages/overview.html",
        page="overview",
        settings=settings,
        daily=daily,
        open_trades=[t.to_dict() for t in open_trades],
    )


@dashboard_bp.route("/open-trades")
def open_trades():
    settings = Settings.get_all()
    trades = Trade.query.filter(
        Trade.status.in_(["OPEN", "PARTIAL", "PENDING"])
    ).order_by(Trade.created_at.desc()).all()
    return render_template(
        "pages/open_trades.html",
        page="open_trades",
        settings=settings,
        trades=[t.to_dict() for t in trades],
    )


@dashboard_bp.route("/trade-history")
def trade_history():
    settings = Settings.get_all()
    trades = Trade.query.filter(
        Trade.status.in_(["CLOSED", "CANCELLED"])
    ).order_by(Trade.created_at.desc()).limit(200).all()
    return render_template(
        "pages/trade_history.html",
        page="trade_history",
        settings=settings,
        trades=[t.to_dict() for t in trades],
    )


@dashboard_bp.route("/backtest")
def backtest_page():
    settings = Settings.get_all()
    from app.models import BacktestSession
    sessions = BacktestSession.query.order_by(
        BacktestSession.created_at.desc()
    ).limit(20).all()
    return render_template(
        "pages/backtest.html",
        page="backtest",
        settings=settings,
        sessions=[s.to_dict() for s in sessions],
    )


@dashboard_bp.route("/settings")
def settings_page():
    settings = Settings.get_all()
    from app.broker import is_connected
    broker_connected = is_connected()
    return render_template(
        "pages/settings.html",
        page="settings",
        settings=settings,
        broker_connected=broker_connected,
    )


@dashboard_bp.route("/logs")
def logs_page():
    settings = Settings.get_all()
    from app.models import TradeLog
    logs = TradeLog.query.order_by(TradeLog.timestamp.desc()).limit(200).all()
    return render_template(
        "pages/logs.html",
        page="logs",
        settings=settings,
        logs=[l.to_dict() for l in logs],
    )


@dashboard_bp.route("/health")
def health():
    return {"status": "ok", "service": "momentum-staircase"}, 200


@dashboard_bp.route("/system-health")
def system_health_page():
    settings = Settings.get_all()
    return render_template(
        "pages/health.html",
        page="health",
        settings=settings,
    )
