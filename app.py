"""PingPulse - a small uptime monitor (Flask + SQLite)."""
import ipaddress
import os
import socket
import time
from urllib.parse import urlparse

from flask import Flask, jsonify, render_template, request

import checker
from db import connect, init_db

MIN_INTERVAL = 10
MAX_INTERVAL = 3600
HISTORY_BARS = 40


def is_private_host(hostname: str) -> bool:
    """True if the hostname is (or resolves to) a loopback/private/link-local address."""
    try:
        addrs = [ipaddress.ip_address(hostname)]
    except ValueError:
        try:
            infos = socket.getaddrinfo(hostname, None)
        except socket.gaierror:
            return False  # cannot resolve: the check itself will report the error
        addrs = [ipaddress.ip_address(i[4][0]) for i in infos]
    return any(a.is_private or a.is_loopback or a.is_link_local or a.is_reserved for a in addrs)


def validate_monitor(data: dict, allow_private: bool):
    errors = []
    name = (data.get("name") or "").strip()
    url = (data.get("url") or "").strip()

    if not name:
        errors.append("name is required.")
    elif len(name) > 80:
        errors.append("name must be 80 characters or fewer.")

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        errors.append("url must start with http:// or https:// and include a host.")
    elif not allow_private and is_private_host(parsed.hostname):
        errors.append("url points to a private or local address, which is not allowed.")

    interval = data.get("interval_seconds", 60)
    if not isinstance(interval, int) or isinstance(interval, bool) \
            or not MIN_INTERVAL <= interval <= MAX_INTERVAL:
        errors.append(f"interval_seconds must be a whole number from {MIN_INTERVAL} to {MAX_INTERVAL}.")

    expected = data.get("expected_status", 200)
    if not isinstance(expected, int) or isinstance(expected, bool) or not 100 <= expected <= 599:
        errors.append("expected_status must be an HTTP status code (100-599).")

    clean = {"name": name, "url": url, "interval_seconds": interval, "expected_status": expected}
    return clean, errors


def create_app(db_path=None, start_scheduler=True, allow_private=None):
    app = Flask(__name__)
    app.config["DB_PATH"] = db_path or os.environ.get("PINGPULSE_DB", "pingpulse.db")
    if allow_private is None:
        allow_private = os.environ.get("ALLOW_PRIVATE_HOSTS", "false").lower() == "true"
    app.config["ALLOW_PRIVATE"] = allow_private
    init_db(app.config["DB_PATH"])

    if start_scheduler:
        scheduler = checker.Scheduler(app.config["DB_PATH"])
        scheduler.start()
        app.config["SCHEDULER"] = scheduler

    def db():
        return connect(app.config["DB_PATH"])

    def summarize(conn, m):
        since = time.time() - 24 * 3600
        agg = conn.execute(
            "SELECT COUNT(*) AS total, SUM(ok) AS up, AVG(response_ms) AS avg_ms "
            "FROM checks WHERE monitor_id = ? AND checked_at >= ?", (m["id"], since)).fetchone()
        recent = conn.execute(
            "SELECT ok FROM checks WHERE monitor_id = ? ORDER BY checked_at DESC LIMIT ?",
            (m["id"], HISTORY_BARS)).fetchall()
        total = agg["total"] or 0
        return {
            "id": m["id"], "name": m["name"], "url": m["url"],
            "interval_seconds": m["interval_seconds"], "expected_status": m["expected_status"],
            "status": m["status"], "last_checked": m["last_checked"],
            "uptime_24h": round(100 * (agg["up"] or 0) / total, 2) if total else None,
            "avg_response_ms": round(agg["avg_ms"], 1) if agg["avg_ms"] is not None else None,
            "recent": [bool(r["ok"]) for r in reversed(recent)],
        }

    @app.get("/")
    def dashboard():
        return render_template("index.html")

    @app.get("/health")
    def health():
        return jsonify(status="ok")

    @app.get("/api/monitors")
    def list_monitors():
        with db() as conn:
            rows = conn.execute("SELECT * FROM monitors ORDER BY id").fetchall()
            return jsonify(success=True, data=[summarize(conn, m) for m in rows])

    @app.post("/api/monitors")
    def create_monitor():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(success=False, message="Request body must be valid JSON."), 400
        clean, errors = validate_monitor(body, app.config["ALLOW_PRIVATE"])
        if errors:
            return jsonify(success=False, message="Validation failed.", errors=errors), 400
        with db() as conn:
            cur = conn.execute(
                "INSERT INTO monitors (name, url, interval_seconds, expected_status, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (clean["name"], clean["url"], clean["interval_seconds"],
                 clean["expected_status"], time.time()))
            m = conn.execute("SELECT * FROM monitors WHERE id = ?", (cur.lastrowid,)).fetchone()
            return jsonify(success=True, data=summarize(conn, m)), 201

    @app.delete("/api/monitors/<int:monitor_id>")
    def delete_monitor(monitor_id):
        with db() as conn:
            cur = conn.execute("DELETE FROM monitors WHERE id = ?", (monitor_id,))
        if cur.rowcount == 0:
            return jsonify(success=False, message="Monitor not found."), 404
        return jsonify(success=True, message="Monitor deleted.")

    @app.get("/api/monitors/<int:monitor_id>/checks")
    def monitor_checks(monitor_id):
        try:
            limit = min(max(int(request.args.get("limit", 50)), 1), 500)
        except ValueError:
            return jsonify(success=False, message="limit must be a number."), 400
        with db() as conn:
            if conn.execute("SELECT 1 FROM monitors WHERE id = ?", (monitor_id,)).fetchone() is None:
                return jsonify(success=False, message="Monitor not found."), 404
            rows = conn.execute(
                "SELECT checked_at, status_code, response_ms, ok, error FROM checks "
                "WHERE monitor_id = ? ORDER BY checked_at DESC LIMIT ?", (monitor_id, limit)).fetchall()
        return jsonify(success=True, data=[dict(r) | {"ok": bool(r["ok"])} for r in rows])

    @app.post("/api/monitors/<int:monitor_id>/check")
    def check_now(monitor_id):
        result = checker.run_check(app.config["DB_PATH"], monitor_id)
        if result is None:
            return jsonify(success=False, message="Monitor not found."), 404
        return jsonify(success=True, data=result)

    @app.errorhandler(404)
    def not_found(_):
        return jsonify(success=False, message="Route not found."), 404

    return app


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    create_app().run(host="0.0.0.0", port=port)
