from monitor.checks import run_docker_checks
from monitor.config import DockerConfig


class FakeContainer:
    def __init__(self, name: str, status: str, health: str | None = None) -> None:
        self.name = name
        self.status = status
        state = {"Health": {"Status": health}} if health else {}
        self.attrs = {"State": state}


class FakeContainers:
    def __init__(self, containers: list[FakeContainer]) -> None:
        self._containers = containers

    def list(self, all: bool = False) -> list[FakeContainer]:
        return self._containers


class FakeDockerClient:
    def __init__(self, containers: list[FakeContainer]) -> None:
        self.containers = FakeContainers(containers)


def test_flags_missing_expected_container() -> None:
    results = run_docker_checks(
        DockerConfig(expected_containers=("web",)),
        client=FakeDockerClient([]),
    )

    missing = [result for result in results if result.key == "docker.container.web"][0]
    assert missing.ok is False
    assert "missing" in missing.detail


def test_flags_unhealthy_container() -> None:
    results = run_docker_checks(
        DockerConfig(),
        client=FakeDockerClient([FakeContainer("web", "running", "unhealthy")]),
    )

    web = [result for result in results if result.key == "docker.container.web"][0]
    assert web.ok is False
    assert "health=unhealthy" in web.detail


def test_ignores_configured_container() -> None:
    results = run_docker_checks(
        DockerConfig(ignore_containers=("watchtower",)),
        client=FakeDockerClient([FakeContainer("watchtower", "exited")]),
    )

    assert all(result.key != "docker.container.watchtower" for result in results)
