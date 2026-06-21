from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol

import docker
import psutil
from docker.errors import DockerException

from monitor.config import DockerConfig, HostConfig


@dataclass(frozen=True)
class CheckResult:
    key: str
    ok: bool
    title: str
    detail: str


class DockerClientProtocol(Protocol):
    class Containers(Protocol):
        def list(self, all: bool = False) -> list: ...

    containers: Containers


def run_host_checks(config: HostConfig) -> list[CheckResult]:
    if not config.enabled:
        return []

    results: list[CheckResult] = []
    cpu_percent = psutil.cpu_percent(interval=1)
    memory_percent = psutil.virtual_memory().percent

    results.append(
        threshold_result(
            "host.cpu",
            cpu_percent,
            config.cpu_percent_max,
            "CPU usage",
            "%",
        )
    )
    results.append(
        threshold_result(
            "host.memory",
            memory_percent,
            config.memory_percent_max,
            "Memory usage",
            "%",
        )
    )

    for path in config.disk_paths:
        try:
            disk_percent = psutil.disk_usage(path).percent
        except OSError as exc:
            results.append(
                CheckResult(
                    key=f"host.disk.{path}",
                    ok=False,
                    title=f"Disk path {path}",
                    detail=f"Cannot read disk usage: {exc}",
                )
            )
            continue

        results.append(
            threshold_result(
                f"host.disk.{path}",
                disk_percent,
                config.disk_percent_max,
                f"Disk usage {path}",
                "%",
            )
        )

    cpu_count = psutil.cpu_count() or 1
    load_1m = os.getloadavg()[0] if hasattr(os, "getloadavg") else 0.0
    load_per_cpu = load_1m / cpu_count
    results.append(
        threshold_result(
            "host.load_1m_per_cpu",
            load_per_cpu,
            config.load_1m_per_cpu_max,
            "1m load per CPU",
            "",
        )
    )

    return results


def threshold_result(
    key: str,
    value: float,
    maximum: float,
    title: str,
    unit: str,
) -> CheckResult:
    ok = value <= maximum
    return CheckResult(
        key=key,
        ok=ok,
        title=title,
        detail=f"{value:.1f}{unit} observed, threshold {maximum:.1f}{unit}",
    )


def run_docker_checks(
    config: DockerConfig,
    client: DockerClientProtocol | None = None,
) -> list[CheckResult]:
    if not config.enabled:
        return []

    try:
        docker_client = client or docker.from_env()
        containers = docker_client.containers.list(all=True)
    except DockerException as exc:
        return [
            CheckResult(
                key="docker.available",
                ok=not config.require_docker,
                title="Docker availability",
                detail=f"Docker could not be queried: {exc}",
            )
        ]

    ignored = set(config.ignore_containers)
    by_name = {container.name: container for container in containers if container.name not in ignored}
    results = [
        CheckResult(
            key="docker.available",
            ok=True,
            title="Docker availability",
            detail="Docker API is reachable",
        )
    ]

    for expected_name in config.expected_containers:
        container = by_name.get(expected_name)
        if container is None:
            results.append(
                CheckResult(
                    key=f"docker.container.{expected_name}",
                    ok=False,
                    title=f"Container {expected_name}",
                    detail="Expected container is missing",
                )
            )

    for name, container in sorted(by_name.items()):
        status = str(getattr(container, "status", "unknown"))
        attrs = getattr(container, "attrs", {}) or {}
        state = attrs.get("State", {}) if isinstance(attrs, dict) else {}
        health = state.get("Health", {}).get("Status") if isinstance(state, dict) else None

        ok = status == "running"
        detail_parts = [f"status={status}"]

        if config.alert_on_restarting and status == "restarting":
            ok = False

        if config.alert_on_unhealthy and health:
            detail_parts.append(f"health={health}")
            if health != "healthy":
                ok = False

        results.append(
            CheckResult(
                key=f"docker.container.{name}",
                ok=ok,
                title=f"Container {name}",
                detail=", ".join(detail_parts),
            )
        )

    return results
