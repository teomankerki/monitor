from __future__ import annotations

import json
from pathlib import Path


def load_state(path: str | Path) -> dict[str, bool]:
    state_path = Path(path)
    if not state_path.exists():
        return {}
    try:
        raw = json.loads(state_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(key): bool(value) for key, value in raw.items()}


def save_state(path: str | Path, state: dict[str, bool]) -> None:
    state_path = Path(path)
    state_path.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
