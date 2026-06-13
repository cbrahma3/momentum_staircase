from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_socketio import SocketIO
from app.config import Config

db = SQLAlchemy()
socketio = SocketIO()


def create_app():
    app = Flask(
        __name__,
        template_folder="../templates",
        static_folder="../static",
    )
    app.config.from_object(Config)

    db.init_app(app)
    socketio.init_app(app, cors_allowed_origins="*", async_mode="threading")

    with app.app_context():
        # Import models to register them
        from app import models  # noqa: F401

        db.create_all()

        # Seed default settings if not present
        from app.models import Settings
        from app.config import Config as C
        for key, value in C.DEFAULT_SETTINGS.items():
            if Settings.get(key) is None:
                Settings.set(key, value)

        # Register blueprints
        from app.routes.dashboard import dashboard_bp
        from app.routes.api import api_bp
        from app.routes.backtest import backtest_bp

        app.register_blueprint(dashboard_bp)
        app.register_blueprint(api_bp, url_prefix="/api")
        app.register_blueprint(backtest_bp, url_prefix="/backtest")

        # Start scheduler
        from app.scheduler import start_scheduler
        start_scheduler(app)

    return app
