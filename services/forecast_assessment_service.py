"""Deterministic forecast summaries and threat assessments."""

from dataclasses import dataclass
from datetime import date
from typing import Any

from constants import WEATHER_CODE_DESCRIPTIONS
from domain.hazard import HazardType
from domain.warning import WarningVersion

_HAZARD_LABELS = {
    HazardType.EXTREME_HEAT: "extreme heat",
    HazardType.EXTREME_COLD: "extreme cold",
    HazardType.HEAVY_RAIN: "heavy rain",
    HazardType.FLASH_FLOOD_PROXY: "flash-flood potential",
    HazardType.WIND: "damaging wind",
    HazardType.THUNDERSTORM: "thunderstorm",
    HazardType.SNOW: "hazardous snowfall",
    HazardType.FOG: "hazardous fog",
    HazardType.COMPOUND: "compound weather hazards",
}


@dataclass(frozen=True)
class DistrictForecastAssessment:
    """Paragraph summary and deterministic threat conclusion for one district."""

    district: str
    forecast_summary: str
    threat_status: str
    threat_statement: str
    hazard_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "district": self.district,
            "forecast_summary": self.forecast_summary,
            "threat_status": self.threat_status,
            "threat_statement": self.threat_statement,
            "hazard_count": self.hazard_count,
        }


@dataclass(frozen=True)
class ForecastAssessment:
    """Assessment for the complete requested geography and date range."""

    range_start: str
    range_end: str
    threat_status: str
    threat_statement: str
    districts: tuple[DistrictForecastAssessment, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "range_start": self.range_start,
            "range_end": self.range_end,
            "threat_status": self.threat_status,
            "threat_statement": self.threat_statement,
            "districts": [item.to_dict() for item in self.districts],
        }


class ForecastAssessmentService:
    """Summarize forecasts and explain deterministic hazard findings."""

    def assess(
        self,
        forecasts: dict[str, dict[str, Any]],
        warnings: list[WarningVersion],
        expected_days: int,
    ) -> ForecastAssessment:
        """Return paragraph summaries and a closed-world threat assessment."""
        warnings_by_district: dict[str, list[WarningVersion]] = {}
        for warning in warnings:
            key = self._district_key(warning.location_id)
            warnings_by_district.setdefault(key, []).append(warning)

        assessments = []
        all_dates: list[str] = []
        for district, forecast in forecasts.items():
            self._validate_forecast(forecast, expected_days)
            dates = self._values(forecast, "time")
            all_dates.extend(str(value) for value in dates if value is not None)
            district_warnings = warnings_by_district.get(
                self._district_key(district), []
            )
            assessments.append(
                DistrictForecastAssessment(
                    district=district.replace("_", " ").title(),
                    forecast_summary=self._summarize(district, forecast),
                    threat_status=(
                        "threat_identified"
                        if district_warnings
                        else "no_imminent_threat_identified"
                    ),
                    threat_statement=self._threat_statement(
                        district, district_warnings
                    ),
                    hazard_count=len(district_warnings),
                )
            )

        has_threat = any(item.hazard_count for item in assessments)
        if has_threat:
            threat_status = "threat_identified"
            affected = [
                item.district for item in assessments if item.hazard_count
            ]
            threat_statement = (
                "Potentially dangerous conditions were identified by the "
                "deterministic hazard rules for "
                f"{self._join(affected)}. Review the district assessments; "
                "these findings indicate conditions that may develop into "
                "weather-related disasters if exposure and vulnerability are high."
            )
        else:
            threat_status = "no_imminent_threat_identified"
            threat_statement = (
                "No imminent weather-related threat was identified for the "
                "selected districts and forecast range by the configured "
                "deterministic hazard rules. Continue monitoring because forecasts "
                "can change and this assessment is not a guarantee of zero risk."
            )

        return ForecastAssessment(
            range_start=min(all_dates) if all_dates else "unknown",
            range_end=max(all_dates) if all_dates else "unknown",
            threat_status=threat_status,
            threat_statement=threat_statement,
            districts=tuple(assessments),
        )

    def _validate_forecast(
        self, forecast: dict[str, Any], expected_days: int
    ) -> None:
        dates = self._values(forecast, "time")
        if len(dates) != expected_days:
            raise ValueError(
                f"forecast contains {len(dates)} of {expected_days} requested days"
            )
        required_fields = (
            "temperature_2m_max",
            "temperature_2m_min",
            "precipitation_sum",
            "precipitation_probability_max",
            "windspeed_10m_max",
            "windgusts_10m_max",
            "weathercode",
            "snowfall_sum",
            "uv_index_max",
        )
        for field in required_fields:
            values = self._values(forecast, field)
            if len(values) != len(dates):
                raise ValueError(f"daily {field} length does not match daily time")

    def _summarize(self, district: str, forecast: dict[str, Any]) -> str:
        dates = self._values(forecast, "time")
        highs = self._numbers(forecast, "temperature_2m_max")
        lows = self._numbers(forecast, "temperature_2m_min")
        rain = self._numbers(forecast, "precipitation_sum")
        rain_probability = self._numbers(
            forecast, "precipitation_probability_max"
        )
        winds = self._numbers(forecast, "windspeed_10m_max")
        gusts = self._numbers(forecast, "windgusts_10m_max")
        snow = self._numbers(forecast, "snowfall_sum")
        uv = self._numbers(forecast, "uv_index_max")
        conditions = self._conditions(forecast)

        start = self._format_date(str(dates[0]))
        end = self._format_date(str(dates[-1]))
        range_text = start if start == end else f"{start} to {end}"
        district_name = district.replace("_", " ").title()
        sentences = [
            f"For {district_name}, the forecast from {range_text} covers "
            f"{len(dates)} day{'s' if len(dates) != 1 else ''}."
        ]

        if highs and lows:
            sentences.append(
                f"Daily high temperatures are expected between "
                f"{self._number(min(highs))} and {self._number(max(highs))} °C, "
                f"with lows between {self._number(min(lows))} and "
                f"{self._number(max(lows))} °C."
            )
        if conditions:
            sentences.append(f"Conditions are expected to be {self._join(conditions)}.")
        if rain:
            sentences.append(
                f"Forecast rainfall totals {self._number(sum(rain))} mm across "
                f"the period, with a maximum daily rain probability of "
                f"{self._number(max(rain_probability)) if rain_probability else 0}%."
            )
        if winds or gusts:
            wind_text = (
                f"maximum sustained wind of {self._number(max(winds))} km/h"
                if winds
                else "no sustained-wind value"
            )
            gust_text = (
                f"gusts up to {self._number(max(gusts))} km/h"
                if gusts
                else "no gust value"
            )
            sentences.append(f"Winds may reach {wind_text}, with {gust_text}.")
        if snow and max(snow) > 0:
            sentences.append(
                f"Snowfall may total {self._number(sum(snow))} cm during the range."
            )
        if uv:
            sentences.append(
                f"The highest forecast UV index is {self._number(max(uv))}."
            )
        return " ".join(sentences)

    def _threat_statement(
        self, district: str, warnings: list[WarningVersion]
    ) -> str:
        district_name = district.replace("_", " ").title()
        if not warnings:
            return (
                f"No imminent weather-related threat was identified for "
                f"{district_name} in this range by the configured deterministic "
                "hazard rules. Continue monitoring because forecasts can change."
            )

        descriptions = []
        for warning in sorted(
            warnings,
            key=lambda item: (
                item.onset,
                item.hazard_type.value,
                item.severity.value,
            ),
        ):
            descriptions.append(
                f"{warning.severity.value} {_HAZARD_LABELS[warning.hazard_type]} "
                f"with {warning.certainty.value.replace('_', ' ')} certainty, "
                f"effective {warning.onset.isoformat()} to "
                f"{warning.expiry.isoformat()}"
            )
        return (
            f"The hazard engine identified {self._join(descriptions)} for "
            f"{district_name}. These conditions may become a weather-related "
            "disaster where people, infrastructure, or vulnerable areas are "
            "exposed; this is a hazard assessment, not a confirmed impact report."
        )

    @staticmethod
    def _values(forecast: dict[str, Any], field: str) -> list[Any]:
        values = forecast.get("daily", {}).get(field, [])
        if not isinstance(values, list) or not values:
            raise ValueError(f"complete daily {field} data is required")
        return values

    @classmethod
    def _numbers(cls, forecast: dict[str, Any], field: str) -> list[float]:
        values = forecast.get("daily", {}).get(field, [])
        if not isinstance(values, list):
            return []
        return [float(value) for value in values if isinstance(value, (int, float))]

    @classmethod
    def _conditions(cls, forecast: dict[str, Any]) -> list[str]:
        codes = forecast.get("daily", {}).get("weathercode", [])
        if not isinstance(codes, list):
            return []
        descriptions = []
        for code in codes:
            if not isinstance(code, (int, float)):
                continue
            description = WEATHER_CODE_DESCRIPTIONS.get(int(code))
            if description and description not in descriptions:
                descriptions.append(description.lower())
        return descriptions

    @staticmethod
    def _district_key(value: str) -> str:
        return value.split(":")[-1].replace("-", "_").replace(" ", "_").upper()

    @staticmethod
    def _format_date(value: str) -> str:
        try:
            return date.fromisoformat(value).strftime("%d %b %Y")
        except ValueError:
            return value

    @staticmethod
    def _number(value: float) -> str:
        return f"{value:g}"

    @staticmethod
    def _join(values: list[str]) -> str:
        if len(values) <= 1:
            return values[0] if values else "none"
        if len(values) == 2:
            return " and ".join(values)
        return f"{', '.join(values[:-1])}, and {values[-1]}"
