"""Load hazard rules from the packaged threshold configuration."""

from functools import cache
from importlib import resources
from typing import Any

import yaml

from ews.screening.rules import HazardRule


def parse_rules(config: dict[str, Any]) -> list[HazardRule]:
    """Build validated rules from the configuration's contents.

    Raises:
        pydantic.ValidationError: If a rule is incomplete or inconsistent
        ValueError: If the file has no version or a hazard names no source
    """
    version_of(config)
    for hazard, rule in config["hazards"].items():
        if not str(rule.get("source", "")).strip():
            raise ValueError(f"{hazard} needs a source for its thresholds")
    return [
        HazardRule(
            hazard=hazard,
            metric=rule["metric"],
            unit=rule["unit"],
            levels=rule["levels"],
            province_levels={
                province.lower(): levels
                for province, levels in rule.get("provinces", {}).items()
            },
        )
        for hazard, rule in config["hazards"].items()
    ]


def version_of(config: dict[str, Any]) -> int:
    """The configuration's version, which every alert records."""
    version = config.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ValueError("thresholds need a version: a whole number from 1")
    return version


@cache
def _config() -> dict[str, Any]:
    path = resources.files("ews.screening").joinpath("data", "thresholds.yaml")
    return dict(yaml.safe_load(path.read_text(encoding="utf-8")))


@cache
def load_rules() -> tuple[HazardRule, ...]:
    """The rules in ``ews/screening/data/thresholds.yaml``."""
    return tuple(parse_rules(_config()))


def thresholds_version() -> int:
    """The version of the packaged rules, after checking the file is valid."""
    load_rules()
    return version_of(_config())
