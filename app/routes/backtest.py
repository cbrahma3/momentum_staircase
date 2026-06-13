import threading
from datetime import datetime
from flask import Blueprint, request, jsonify, current_app
from loguru import logger

from app.models import BacktestSession, Trade, db

backtest_bp = Blueprint("backtest", __name__)


def _ok(data=None, message="ok"):
    return jsonify({"status": "ok", "message": message, "data": data})


def _err(message, code=400):
    return jsonify({"status": "error", "message": message}), code


@backtest_bp.route("/run", methods=["POST"])
def run_backtest():
    data = request.get_json(force=True, silent=True) or {}

    required = ["underlying", "strike_selection", "option_type", "start_date", "end_date"]
    for field in required:
        if not data.get(field):
            return _err(f"Missing required field: {field}")

    # Validate dates
    try:
        start = datetime.strptime(data["start_date"], "%Y-%m-%d").date()
        end = datetime.strptime(data["end_date"], "%Y-%m-%d").date()
    except ValueError:
        return _err("Invalid date format. Use YYYY-MM-DD")

    if start > end:
        return _err("start_date must be before end_date")

    name = data.get(
        "name",
        f"{data['underlying']} {data['strike_selection']} {data['option_type']} {data['start_date']} to {data['end_date']}"
    )

    session = BacktestSession(
        name=name,
        underlying=data["underlying"],
        strike_selection=data["strike_selection"],
        option_type=data["option_type"],
        start_date=data["start_date"],
        end_date=data["end_date"],
        entry_buffer=float(data.get("entry_buffer", 1.0)),
        num_lots=int(data.get("num_lots", 1)),
        status="RUNNING",
    )
    db.session.add(session)
    db.session.commit()

    # Run in background thread
    from app.backtest.engine import run_backtest as _run
    app = current_app._get_current_object()

    thread = threading.Thread(
        target=_run,
        args=(session.id, app),
        daemon=True,
        name=f"backtest-{session.id}",
    )
    thread.start()

    return _ok(session.to_dict(), "Backtest started")


@backtest_bp.route("/list", methods=["GET"])
def list_sessions():
    sessions = BacktestSession.query.order_by(
        BacktestSession.created_at.desc()
    ).limit(50).all()
    return _ok([s.to_dict() for s in sessions])


@backtest_bp.route("/<int:session_id>", methods=["GET"])
def get_session(session_id):
    session = BacktestSession.query.get(session_id)
    if not session:
        return _err("Session not found", 404)

    result = session.to_dict()

    # Include trades for this session
    trades = Trade.query.filter_by(
        backtest_session_id=session_id, status="CLOSED"
    ).order_by(Trade.entry_time).all()
    result["trades"] = [t.to_dict() for t in trades]

    return _ok(result)


@backtest_bp.route("/<int:session_id>/delete", methods=["POST"])
def delete_session(session_id):
    session = BacktestSession.query.get(session_id)
    if not session:
        return _err("Session not found", 404)

    if session.status == "RUNNING":
        return _err("Cannot delete a running session")

    Trade.query.filter_by(backtest_session_id=session_id).delete()
    db.session.delete(session)
    db.session.commit()

    return _ok(None, "Session deleted")
