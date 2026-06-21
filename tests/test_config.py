from monitor.config import parse_config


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
