"""Runs health checks and the background scheduler."""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

import alerts
from db import connect

log = logging.getLogger("pingpulse.checker")

# A monitor is only marked DOWN after this many failed checks in a row.
# This avoids noisy alerts from a single network blip.
FAILURE_THRESHOLD = 2
REQUEST_TIMEOUT = 10


def check_url(url: str, timeout: float = REQUEST_TIMEOUT):
    """Return (status_code, response_ms, error). error is None on a completed request."""
    start = time.perf_counter()
    try:
        resp = requests.get(url, timeout=timeout, allow_redirects=True,
                            headers={"User-Agent": "PingPulse/1.0"})
        elapsed = (time.perf_counter() - start) * 1000
        return resp.status_code, round(elapsed, 1), None
    except requests.RequestException as exc:
        elapsed = (time.perf_counter() - start) * 1000
        return None, round(elapsed, 1), type(exc).__name__


def run_check(db_path: str, monitor_id: int):
    """Check one monitor, store the result, and send alerts on state changes."""
    with connect(db_path) as conn:
        m = conn.execute("SELECT * FROM monitors WHERE id = ?", (monitor_id,)).fetchone()
        if m is None:
            return None

        status_code, ms, error = check_url(m["url"])
        ok = error is None and status_code == m["expected_status"]
        if error is None and not ok:
            error = f"Expected {m['expected_status']}, got {status_code}"

        now = time.time()
        conn.execute(
            "INSERT INTO checks (monitor_id, checked_at, status_code, response_ms, ok, error) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (monitor_id, now, status_code, ms, int(ok), error),
        )

        failures = 0 if ok else m["consecutive_failures"] + 1
        old_status = m["status"]
        if ok:
            new_status = "up"
        elif failures >= FAILURE_THRESHOLD:
            new_status = "down"
        else:
            new_status = old_status  # one failure is not enough to flip state

        conn.execute(
            "UPDATE monitors SET status = ?, consecutive_failures = ?, last_checked = ? WHERE id = ?",
            (new_status, failures, now, monitor_id),
        )

    if new_status == "down" and old_status != "down":
        alerts.notify(f"DOWN: {m['name']} ({m['url']}) - {error}")
    elif new_status == "up" and old_status == "down":
        alerts.notify(f"RECOVERED: {m['name']} ({m['url']}) is back up")

    return {"ok": ok, "status_code": status_code, "response_ms": ms, "error": error,
            "status": new_status}


class Scheduler(threading.Thread):
    """Wakes up every few seconds and checks whichever monitors are due."""

    def __init__(self, db_path: str, tick: float = 5.0, workers: int = 8):
        super().__init__(daemon=True, name="pingpulse-scheduler")
        self.db_path = db_path
        self.tick = tick
        self.pool = ThreadPoolExecutor(max_workers=workers)
        self._stop_event = threading.Event()
        self._in_flight = set()
        self._lock = threading.Lock()

    def stop(self):
        self._stop_event.set()
        self.pool.shutdown(wait=False)

    def _job(self, monitor_id):
        try:
            run_check(self.db_path, monitor_id)
        except Exception:  # keep the scheduler alive no matter what
            log.exception("Check failed for monitor %s", monitor_id)
        finally:
            with self._lock:
                self._in_flight.discard(monitor_id)

    def run(self):
        while not self._stop_event.is_set():
            now = time.time()
            with connect(self.db_path) as conn:
                rows = conn.execute("SELECT id, interval_seconds, last_checked FROM monitors").fetchall()
            for r in rows:
                due = r["last_checked"] is None or now - r["last_checked"] >= r["interval_seconds"]
                with self._lock:
                    if due and r["id"] not in self._in_flight:
                        self._in_flight.add(r["id"])
                        self.pool.submit(self._job, r["id"])
            self._stop_event.wait(self.tick)
