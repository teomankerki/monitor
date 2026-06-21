from __future__ import annotations

import logging
import threading
import time

from monitor.checks import CheckResult
from monitor.config import AppConfig
from monitor.main import run_once
from monitor.telegram import TelegramNotifier

LOGGER = logging.getLogger("vps-monitor.runner")

Snapshot = tuple[float, list[CheckResult]]


class MonitorRunner:
    """Runs the check loop in a background thread and caches the latest results.

    Reuses ``run_once`` so the existing state-change Telegram alerting keeps working
    exactly as in headless mode; the web layer only reads the cached snapshot.
    """

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._notifier = TelegramNotifier(config.telegram)
        self._lock = threading.Lock()
        self._latest: Snapshot | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="monitor-runner", daemon=True)
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        if self.config.alerts.startup_message:
            self._send_startup()
        self._thread.start()

    def _send_startup(self) -> None:
        import html

        message = f"<b>Monitor started: {html.escape(self.config.server_name)}</b>"
        try:
            self._notifier.send(message)
        except Exception:
            LOGGER.exception("Failed to send startup message")

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                results = run_once(self.config, self._notifier)
                with self._lock:
                    self._latest = (time.time(), results)
            except Exception:
                LOGGER.exception("Check cycle failed")
            self._stop.wait(self.config.interval_seconds)

    def latest(self) -> Snapshot | None:
        with self._lock:
            return self._latest

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=5)
