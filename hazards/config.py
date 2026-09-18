"""Pakistan-specific hazard thresholds aligned with PMD warning criteria.

All values are SI units. Thresholds are frozen — changes require
expert review and a version bump.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class HeatThresholds:
    advisory_max: float = 38.0
    warning_max: float = 43.0
    severe_max: float = 47.0
    extreme_max: float = 50.0
    advisory_apparent: float = 40.0
    warning_apparent: float = 45.0
    severe_apparent: float = 50.0
    min_night_advisory: float = 28.0
    heat_wave_days: int = 3


@dataclass(frozen=True)
class ColdThresholds:
    advisory_min: float = -5.0
    warning_min: float = -10.0
    severe_min: float = -15.0
    wind_chill_advisory: float = -10.0
    wind_chill_warning: float = -20.0


@dataclass(frozen=True)
class RainThresholds:
    advisory_hourly: float = 20.0
    warning_hourly: float = 50.0
    severe_hourly: float = 100.0
    advisory_24h: float = 50.0
    warning_24h: float = 100.0
    severe_24h: float = 200.0
    flash_flood_hourly: float = 50.0
    flash_flood_24h: float = 100.0


@dataclass(frozen=True)
class WindThresholds:
    advisory_gust: float = 50.0
    warning_gust: float = 75.0
    severe_gust: float = 100.0
    advisory_sustained: float = 40.0
    warning_sustained: float = 60.0
    severe_sustained: float = 80.0


@dataclass(frozen=True)
class ThunderstormThresholds:
    advisory_gust: float = 50.0
    warning_gust: float = 75.0
    hail_size_mm: float = 5.0


@dataclass(frozen=True)
class SnowThresholds:
    advisory_cm: float = 5.0
    warning_cm: float = 15.0
    severe_cm: float = 30.0


@dataclass(frozen=True)
class FogThresholds:
    advisory_visibility_m: float = 1000.0
    warning_visibility_m: float = 500.0
    severe_visibility_m: float = 200.0


@dataclass(frozen=True)
class CompoundThresholds:
    heat_humidity_rh: float = 70.0
    cold_wind_gust: float = 40.0
    rain_wind_gust: float = 50.0


@dataclass(frozen=True)
class HazardConfig:
    heat: HeatThresholds = HeatThresholds()
    cold: ColdThresholds = ColdThresholds()
    rain: RainThresholds = RainThresholds()
    wind: WindThresholds = WindThresholds()
    thunderstorm: ThunderstormThresholds = ThunderstormThresholds()
    snow: SnowThresholds = SnowThresholds()
    fog: FogThresholds = FogThresholds()
    compound: CompoundThresholds = CompoundThresholds()
    version: str = "1.0.0"
