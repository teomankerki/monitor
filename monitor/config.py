from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import yaml

LOGGER = logging.getLogger("vps-monitor.config")


@dataclass(frozen=True)
class TelegramConfig:
    bot_token_env: str = "TELEGRAM_BOT_TOKEN"
    chat_id_env: str = "TELEGRAM_CHAT_ID"
    disable_notifications: bool = False


@dataclass(frozen=True)
class HostConfig:
    enabled: bool = True
    cpu_percent_max: float = 90
    memory_percent_max: float = 90
    disk_percent_max: float = 90
    disk_paths: tuple[str, ...] = ("/",)
    load_1m_per_cpu_max: float = 2.0


@dataclass(frozen=True)
class DockerConfig:
    enabled: bool = True
    require_docker: bool = True
    expected_containers: tuple[str, ...] = ()
    ignore_containers: tuple[str, ...] = ()
    alert_on_unhealthy: bool = True
    alert_on_restarting: bool = True


@dataclass(frozen=True)
class ChecksConfig:
    host: HostConfig = field(default_factory=HostConfig)
    docker: DockerConfig = field(default_factory=DockerConfig)


@dataclass(frozen=True)
class AlertsConfig:
    send_recovery: bool = True
    startup_message: bool = True


@dataclass(frozen=True)
class WebConfig:
    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 8080
    password_env: str = "MONITOR_PASSWORD"
    secret_key_env: str = "MONITOR_SECRET_KEY"
    session_ttl_seconds: int = 86400
    cookie_secure: bool = False
    poll_seconds: int = 10


@dataclass(frozen=True)
class AppConfig:
    server_name: str = "vps"
    interval_seconds: int = 60
    state_file: str = "state.json"
    telegram: TelegramConfig = field(default_factory=TelegramConfig)
    checks: ChecksConfig = field(default_factory=ChecksConfig)
    alerts: AlertsConfig = field(default_factory=AlertsConfig)
    web: WebConfig = field(default_factory=WebConfig)


def load_config(path: str | Path) -> AppConfig:
    config_path = Path(path)
    if config_path.exists():
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict):
            raise ValueError("Config file must contain a YAML mapping at the top level.")
    else:
        LOGGER.warning(
            "Config file %s not found; using built-in defaults plus environment overrides "
            "(MONITOR_SERVER_NAME, MONITOR_EXPECTED_CONTAINERS, MONITOR_IGNORE_CONTAINERS).",
            config_path,
        )
        raw = {}
    return apply_env_overrides(parse_config(raw))


def _split_csv(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in value.split(",") if item.strip())


def apply_env_overrides(config: AppConfig) -> AppConfig:
    """Allow the most useful fields to be set via env vars, for file-less deployments
    (e.g. Coolify) where mounting a config.yaml is inconvenient."""
    server_name = os.getenv("MONITOR_SERVER_NAME")
    expected = os.getenv("MONITOR_EXPECTED_CONTAINERS")
    ignore = os.getenv("MONITOR_IGNORE_CONTAINERS")
    if server_name is None and expected is None and ignore is None:
        return config

    docker = config.checks.docker
    if expected is not None:
        docker = replace(docker, expected_containers=_split_csv(expected))
    if ignore is not None:
        docker = replace(docker, ignore_containers=_split_csv(ignore))

    return replace(
        config,
        server_name=server_name if server_name is not None else config.server_name,
        checks=replace(config.checks, docker=docker),
    )


def parse_config(raw: dict[str, Any]) -> AppConfig:
    checks = raw.get("checks") or {}
    if not isinstance(checks, dict):
        raise ValueError("checks must be a mapping.")

    host = checks.get("host") or {}
    docker = checks.get("docker") or {}
    telegram = raw.get("telegram") or {}
    alerts = raw.get("alerts") or {}
    web = raw.get("web") or {}

    return AppConfig(
        server_name=str(raw.get("server_name", "vps")),
        interval_seconds=int(raw.get("interval_seconds", 60)),
        state_file=str(raw.get("state_file", "state.json")),
        telegram=TelegramConfig(
            bot_token_env=str(telegram.get("bot_token_env", "TELEGRAM_BOT_TOKEN")),
            chat_id_env=str(telegram.get("chat_id_env", "TELEGRAM_CHAT_ID")),
            disable_notifications=bool(telegram.get("disable_notifications", False)),
        ),
        checks=ChecksConfig(
            host=HostConfig(
                enabled=bool(host.get("enabled", True)),
                cpu_percent_max=float(host.get("cpu_percent_max", 90)),
                memory_percent_max=float(host.get("memory_percent_max", 90)),
                disk_percent_max=float(host.get("disk_percent_max", 90)),
                disk_paths=tuple(str(path) for path in host.get("disk_paths", ["/"])),
                load_1m_per_cpu_max=float(host.get("load_1m_per_cpu_max", 2.0)),
            ),
            docker=DockerConfig(
                enabled=bool(docker.get("enabled", True)),
                require_docker=bool(docker.get("require_docker", True)),
                expected_containers=tuple(
                    str(name) for name in docker.get("expected_containers", [])
                ),
                ignore_containers=tuple(str(name) for name in docker.get("ignore_containers", [])),
                alert_on_unhealthy=bool(docker.get("alert_on_unhealthy", True)),
                alert_on_restarting=bool(docker.get("alert_on_restarting", True)),
            ),
        ),
        alerts=AlertsConfig(
            send_recovery=bool(alerts.get("send_recovery", True)),
            startup_message=bool(alerts.get("startup_message", True)),
        ),
        web=WebConfig(
            enabled=bool(web.get("enabled", True)),
            host=str(web.get("host", "127.0.0.1")),
            port=int(web.get("port", 8080)),
            password_env=str(web.get("password_env", "MONITOR_PASSWORD")),
            secret_key_env=str(web.get("secret_key_env", "MONITOR_SECRET_KEY")),
            session_ttl_seconds=int(web.get("session_ttl_seconds", 86400)),
            cookie_secure=bool(web.get("cookie_secure", False)),
            poll_seconds=int(web.get("poll_seconds", 10)),
        ),
    )
