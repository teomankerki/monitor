from __future__ import annotations

import argparse
import html
import logging
import signal
import sys
import time
from collections.abc import Callable, Iterable

from monitor.checks import CheckResult, run_docker_checks, run_host_checks
from monitor.config import AppConfig, load_config
from monitor.state import load_state, save_state
from monitor.telegram import TelegramNotifier, format_alert

LOGGER = logging.getLogger("vps-monitor")


def run_once(config: AppConfig, notifier: TelegramNotifier | None = None) -> list[CheckResult]:
    notifier = notifier or TelegramNotifier(config.telegram)
    results = collect_results(config)
    previous_state = load_state(config.state_file)
    next_state = {result.key: result.ok for result in results}

    for result in results:
        was_ok = previous_state.get(result.key, True)
        if not result.ok and was_ok:
            send_or_log(notifier, format_alert(config.server_name, result.title, result.detail))
        elif result.ok and not was_ok and config.alerts.send_recovery:
            send_or_log(
                notifier,
                format_alert(config.server_name, result.title, result.detail, recovered=True),
            )

    save_state(config.state_file, next_state)
    return results


def collect_results(config: AppConfig) -> list[CheckResult]:
    results: list[CheckResult] = []
    results.extend(run_host_checks(config.checks.host))
    results.extend(run_docker_checks(config.checks.docker))
    return results


def send_or_log(notifier: TelegramNotifier, message: str) -> None:
    try:
        notifier.send(message)
    except Exception:
        LOGGER.exception("Failed to send Telegram message")


def run_forever(config: AppConfig) -> None:
    notifier = TelegramNotifier(config.telegram)
    stop = False

    def request_stop(signum: int, _frame: object) -> None:
        nonlocal stop
        LOGGER.info("Received signal %s, stopping after current check", signum)
        stop = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    if config.alerts.startup_message:
        send_or_log(notifier, f"<b>Monitor started: {html.escape(config.server_name)}</b>")

    while not stop:
        run_once(config, notifier)
        sleep_for(config.interval_seconds, lambda: stop)


def sleep_for(seconds: int, should_stop: Callable[[], bool]) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and not should_stop():
        time.sleep(min(1, deadline - time.monotonic()))


def print_results(results: Iterable[CheckResult]) -> int:
    exit_code = 0
    for result in results:
        status = "OK" if result.ok else "FAIL"
        print(f"[{status}] {result.title}: {result.detail}")
        if not result.ok:
            exit_code = 1
    return exit_code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Monitor VPS and Docker health.")
    parser.add_argument(
        "-c",
        "--config",
        default="config.yaml",
        help="Path to config YAML. Defaults to config.yaml.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run one check cycle and print results.",
    )
    parser.add_argument(
        "--no-alerts",
        action="store_true",
        help="Print results without sending Telegram messages.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    return parser


class NullNotifier(TelegramNotifier):
    def __init__(self) -> None:
        pass

    def send(self, message: str) -> None:
        LOGGER.info("Alert suppressed: %s", message)


def run_cli() -> int:
    args = build_parser().parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    config = load_config(args.config)
    if args.once:
        notifier = NullNotifier() if args.no_alerts else TelegramNotifier(config.telegram)
        return print_results(run_once(config, notifier))

    if args.no_alerts:
        LOGGER.warning("--no-alerts only applies to --once mode.")
    run_forever(config)
    return 0


if __name__ == "__main__":
    sys.exit(run_cli())
