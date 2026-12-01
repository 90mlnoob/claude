"""Load strategy thresholds from the project YAML configuration."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml


@lru_cache(maxsize=4)
def _read_config(path_text: str) -> dict[str, Any]:
    path = Path(path_text)
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        payload = yaml.safe_load(handle) or {}
    return payload if isinstance(payload, dict) else {}


def load_strategy_config() -> dict[str, Any]:
    """Read strategy sections from IMI_CONFIG_FILE or config/defaults.yaml."""
    default_path = Path(__file__).resolve().parents[3] / "config" / "defaults.yaml"
    configured_path = Path(os.getenv("IMI_CONFIG_FILE", str(default_path))).expanduser()
    payload = _read_config(str(configured_path.resolve()))
    return {
        "minervini": payload.get("minervini", {}),
        "weinstein": payload.get("weinstein", {}),
        "relative_strength": payload.get("relative_strength", {}),
        "vcp": payload.get("vcp", {}),
        "backtesting": payload.get("backtesting", {}),
    }
