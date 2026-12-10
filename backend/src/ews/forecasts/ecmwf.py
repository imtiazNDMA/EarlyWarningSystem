"""Read the operator-published Islamabad ECMWF comparison from disk."""

import datetime as dt
import logging
from pathlib import Path
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, Field, ValidationError, model_validator

log = logging.getLogger(__name__)


class PointRainfall(BaseModel):
    model: Literal["ifs", "aifs-single"]
    initialization_utc: AwareDatetime
    valid_end_utc: AwareDatetime
    native_units: Literal["m", "kg m**-2"]
    gridpoint: tuple[float, float]
    distance_km: float = Field(ge=0, allow_inf_nan=False)
    precipitation_mm: float = Field(ge=0, allow_inf_nan=False)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class RainfallComparison(BaseModel):
    district: Literal["Islamabad"]
    requested_point: tuple[float, float]
    method: str
    attribution: str
    license: Literal["https://creativecommons.org/licenses/by/4.0/"]
    forecasts: tuple[PointRainfall, PointRainfall]

    @model_validator(mode="after")
    def matched_window(self) -> Self:
        first, second = self.forecasts
        if (
            {first.model, second.model} != {"ifs", "aifs-single"}
            or first.initialization_utc != second.initialization_utc
            or first.valid_end_utc != second.valid_end_utc
            or first.valid_end_utc - first.initialization_utc != dt.timedelta(hours=24)
        ):
            raise ValueError("Expected one shared 0–24 h forecast window")
        return self


def read_comparison(path: Path | None) -> RainfallComparison | None:
    if path is None:
        return None
    try:
        return RainfallComparison.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as error:
        log.warning("Islamabad ECMWF report unavailable: %s", type(error).__name__)
        return None
