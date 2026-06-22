from pathlib import Path

from monitor.config import load_config, parse_config


def test_parse_config_defaults() -> None:
    config = parse_config({})

    assert config.server_name == "vps"
    assert config.interval_seconds == 60
    assert config.checks.host.enabled is True
    assert config.checks.docker.require_docker is True


def test_parse_config_expected_containers() -> None:
    config = parse_config(
        {
            "server_name": "prod",
            "checks": {
                "docker": {
                    "expected_containers": ["web", "db"],
                    "ignore_containers": ["watchtower"],
                }
            },
        }
    )

    assert config.server_name == "prod"
    assert config.checks.docker.expected_containers == ("web", "db")
    assert config.checks.docker.ignore_containers == ("watchtower",)


def test_load_config_missing_file_uses_defaults(tmp_path: Path) -> None:
    config = load_config(tmp_path / "does-not-exist.yaml")

    assert config.server_name == "vps"
    assert config.web.port == 8080


def test_load_config_env_overrides(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("MONITOR_SERVER_NAME", "coolify-box")
    monkeypatch.setenv("MONITOR_EXPECTED_CONTAINERS", "nginx, postgres ,api")

    config = load_config(tmp_path / "missing.yaml")

    assert config.server_name == "coolify-box"
    assert config.checks.docker.expected_containers == ("nginx", "postgres", "api")
