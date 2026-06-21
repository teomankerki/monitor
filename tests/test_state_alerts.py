from pathlib import Path

from monitor.checks import CheckResult
from monitor.config import AppConfig, ChecksConfig, DockerConfig, HostConfig
from monitor.main import run_once


class FakeNotifier:
    def __init__(self) -> None:
        self.messages: list[str] = []

    def send(self, message: str) -> None:
        self.messages.append(message)


def test_alerts_only_on_state_change(tmp_path: Path, monkeypatch) -> None:
    config = AppConfig(
        server_name="prod",
        state_file=str(tmp_path / "state.json"),
        checks=ChecksConfig(
            host=HostConfig(enabled=False),
            docker=DockerConfig(enabled=False),
        ),
    )
    notifier = FakeNotifier()

    monkeypatch.setattr(
        "monitor.main.collect_results",
        lambda _config: [CheckResult("host.cpu", False, "CPU usage", "99% observed")],
    )

    run_once(config, notifier)  # type: ignore[arg-type]
    run_once(config, notifier)  # type: ignore[arg-type]

    assert len(notifier.messages) == 1
    assert "ALERT" in notifier.messages[0]
