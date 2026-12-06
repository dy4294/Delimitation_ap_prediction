"""Load config/config.yaml. Rules carry a value and a status (CONFIRMED / PENDING / ASSUMED)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config" / "config.yaml"
VALID_STATUS = {"CONFIRMED", "PENDING", "ASSUMED"}


@dataclass(frozen=True)
class Rule:
    name: str
    value: Any
    status: str
    source: str


class Config:
    def __init__(self, raw: dict):
        self.raw = raw
        self.version: str = raw["version"]
        self.rules: dict[str, Rule] = {}
        for name, r in raw["rules"].items():
            if r["status"] not in VALID_STATUS:
                raise ValueError(f"Rule '{name}' has invalid status '{r['status']}'")
            self.rules[name] = Rule(name, r["value"], r["status"], r.get("source", ""))
        self.model: dict = raw.get("model", {})
        self.regions: list[str] = raw.get("regions", [])
        self.blocs: list[str] = raw.get("blocs", [])

    def rule(self, name: str) -> Any:
        """Value of a rule, e.g. cfg.rule('tolerance') -> 0.10"""
        return self.rules[name].value

    def assumptions(self) -> list[Rule]:
        """Everything not CONFIRMED - show these on the dashboard's Rules Status page."""
        return [r for r in self.rules.values() if r.status != "CONFIRMED"]


def load_config(path: str | Path = DEFAULT_PATH) -> Config:
    with open(path, encoding="utf-8") as fh:
        return Config(yaml.safe_load(fh))
