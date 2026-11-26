"""Student Calculator - Flask application factory, routes and runner."""
from __future__ import annotations

import logging
import sqlite3
import sys
from typing import Optional

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

import config
import database

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
MAX_CONTENT_LENGTH = 16 * 1024


def configure_logging(level: str = config.DEFAULT_LOG_LEVEL) -> None:
    """Configure the root logger. Idempotent: adds at most one handler."""
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
        root.addHandler(handler)
    root.setLevel(level)


def _is_json_path(path: str) -> bool:
    return path.startswith("/api/") or path == "/health"


def create_app(test_config: Optional[dict] = None) -> Flask:
    """Create and configure the Flask application.

    Precedence: defaults < environment (``CALCULATOR_*``) < ``test_config``.
    """
    settings = config.load_config()

    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=settings["DATABASE"],
        LOG_LEVEL=settings["LOG_LEVEL"],
        MAX_CONTENT_LENGTH=MAX_CONTENT_LENGTH,
    )
    if test_config:
        app.config.update(test_config)
    app.json.ensure_ascii = False
    app.logger.setLevel(app.config["LOG_LEVEL"])

    db_path = app.config["DATABASE"]
    database.init_db(db_path)
    app.logger.info("Database initialised at %s", db_path)

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/health")
    def health():
        try:
            database.ping(app.config["DATABASE"])
        except sqlite3.Error:
            app.logger.exception("Health check failed: database unavailable")
            return jsonify(status="error", database="unavailable"), 503
        return jsonify(status="ok", database="ok")

    @app.errorhandler(HTTPException)
    def handle_http_exception(error: HTTPException):
        if _is_json_path(request.path):
            return jsonify(error=error.name), error.code
        return error

    @app.errorhandler(Exception)
    def handle_unexpected_exception(error: Exception):
        app.logger.exception(
            "Unhandled exception on %s %s", request.method, request.path
        )
        if _is_json_path(request.path):
            return jsonify(error="Internal server error"), 500
        return "Internal server error", 500, {"Content-Type": "text/plain; charset=utf-8"}

    return app


def main() -> None:
    """Entry point for ``python app.py``."""
    try:
        settings = config.load_config()
    except config.ConfigError as exc:
        print("Configuration error: {}".format(exc), file=sys.stderr)
        raise SystemExit(2)

    configure_logging(settings["LOG_LEVEL"])
    logger = logging.getLogger(__name__)

    try:
        app = create_app()
    except (sqlite3.Error, OSError) as exc:
        logger.error("Could not initialise database %s: %s", settings["DATABASE"], exc)
        raise SystemExit(1)

    logger.info(
        "Starting Student Calculator on http://%s:%d/", settings["HOST"], settings["PORT"]
    )
    # Debug is hard-coded off: the Werkzeug debugger allows code execution.
    app.run(host=settings["HOST"], port=settings["PORT"], debug=False)


if __name__ == "__main__":
    main()
