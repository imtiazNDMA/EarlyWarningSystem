"""Grounded warning language generated only from immutable canonical facts.

Safety principle: The LLM enriches language quality but NEVER changes
meteorological facts. All hazard type, severity, certainty, urgency,
location, and timing come from the deterministic WarningVersion.

Architecture:
  1. Deterministic template rendering (always succeeds, always fast)
  2. LLM-enhanced rendering (richer language, falls back on failure)
  3. Structured logging for every LLM call
"""

import json
import logging
import re
import time
from dataclasses import dataclass
from hashlib import sha256
from typing import Any
from zoneinfo import ZoneInfo

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from config import Config
from constants import WEATHER_CODE_DESCRIPTIONS
from domain.hazard import HazardType
from domain.warning import WarningVersion

logger = logging.getLogger(__name__)

LANGUAGE_SCHEMA_VERSION = "warning-language-v2"
PROMPT_VERSION = "warning-language-prompt-v2"
GLOSSARY_VERSION = "urdu-weather-v1"
VALIDATOR_VERSION = "warning-grounding-v1"
_OUTPUT_KEYS = frozenset(
    {
        "location_id",
        "hazard_type",
        "severity",
        "certainty",
        "urgency",
        "onset",
        "expiry",
        "forecast_facts",
        "english",
        "urdu",
    }
)
_URDU_RANGE = re.compile(r"[\u0600-\u06ff]")

# ── Deterministic label maps (fallback always works) ──────────────────────

_HAZARD_LABELS: dict[HazardType, tuple[str, str]] = {
    HazardType.EXTREME_HEAT: ("Extreme heat", "شدید گرمی"),
    HazardType.EXTREME_COLD: ("Extreme cold", "شدید سردی"),
    HazardType.HEAVY_RAIN: ("Heavy rain", "تیز بارش"),
    HazardType.FLASH_FLOOD_PROXY: ("Flash-flood potential", "اچانک سیلاب کا امکان"),
    HazardType.WIND: ("Strong wind", "تیز ہوائیں"),
    HazardType.THUNDERSTORM: ("Thunderstorm", "گرج و چمک"),
    HazardType.SNOW: ("Snowfall", "برفباری"),
    HazardType.FOG: ("Fog", "دھند"),
    HazardType.COMPOUND: ("Compound weather hazard", "مشترکہ موسمی خطرہ"),
}

_SEVERITY_LABELS: dict[str, tuple[str, str]] = {
    "advisory": ("Advisory", " مشورہ"),
    "warning": ("Warning", "انتباہ"),
    "severe": ("Severe", "شدید"),
    "extreme": ("Extreme", "انتہائی"),
}

_CERTAINTY_LABELS: dict[str, tuple[str, str]] = {
    "low": ("Low", "کم"),
    "moderate": ("Moderate", "درمیانی"),
    "high": ("High", "زیادہ"),
    "very_high": ("Very high", "بہت زیادہ"),
}

_URGENCY_LABELS: dict[str, tuple[str, str]] = {
    "immediate": ("immediately", "فوری طور پر"),
    "early": ("in the coming days", "آگے کے دنوں میں"),
    "later": ("later this period", "اس مدت میں"),
    "outlook": ("as an outlook", "بطور منظر عام"),
}


def _parse_district(location_id: str) -> str:
    """Extract human-readable district name from 'PK:PROVINCE:DISTRICT'."""
    parts = location_id.split(":")
    if len(parts) >= 3:
        return parts[-1].replace("-", " ").title()
    if len(parts) == 2:
        return parts[-1].replace("-", " ").title()
    return location_id.replace("-", " ").title()


def _fmt_datetime(dt, timezone: str = "Asia/Karachi") -> str:
    """Format datetime to human-readable string in local timezone."""
    tz = ZoneInfo(timezone)
    local = dt.astimezone(tz) if dt.tzinfo else dt.replace(tzinfo=tz)
    return local.strftime("%a %d %b %Y, %I:%M %p")


def _fmt_datetime_urdu(dt, timezone: str = "Asia/Karachi") -> str:
    """Format datetime for Urdu output."""
    tz = ZoneInfo(timezone)
    local = dt.astimezone(tz) if dt.tzinfo else dt.replace(tzinfo=tz)
    return local.strftime("%d %b %Y, %I:%M %p")


def _build_evidence_summary(warning: WarningVersion) -> str:
    """Build a concise evidence summary from WarningVersion evidence tuples."""
    if not warning.evidence:
        return "No detailed evidence available."

    lines: list[str] = []
    for ev in warning.evidence:
        if isinstance(ev, dict):
            rule = ev.get("rule", "unknown")
            val = ev.get("value", "")
            threshold = ev.get("threshold", "")
            lines.append(f"- Rule '{rule}': value={val}, threshold={threshold}")
    return "\n".join(lines) if lines else "No detailed evidence available."


def _build_forecast_summary(forecast: dict[str, Any] | None) -> str:
    """Build daily facts for the complete selected forecast range."""
    daily = (forecast or {}).get("daily", {})
    dates = daily.get("time", [])
    if not dates:
        return "No daily forecast details available."

    fields = {
        "high": daily.get("temperature_2m_max", []),
        "low": daily.get("temperature_2m_min", []),
        "rain": daily.get("precipitation_sum", []),
        "rain_probability": daily.get("precipitation_probability_max", []),
        "wind": daily.get("windspeed_10m_max", []),
        "gust": daily.get("windgusts_10m_max", []),
        "snow": daily.get("snowfall_sum", []),
        "uv": daily.get("uv_index_max", []),
        "code": daily.get("weathercode", []),
    }

    def value(name: str, index: int, default: Any = "N/A") -> Any:
        values = fields[name]
        return values[index] if index < len(values) else default

    lines = []
    for index, date in enumerate(dates):
        code = value("code", index, None)
        condition = (
            WEATHER_CODE_DESCRIPTIONS.get(int(code), f"Weather code {code}")
            if code is not None
            else "Condition unavailable"
        )
        lines.append(
            f"- {date}: {condition}; high {value('high', index)}°C; "
            f"low {value('low', index)}°C; rain {value('rain', index)} mm; "
            f"rain chance {value('rain_probability', index)}%; "
            f"wind {value('wind', index)} km/h; gusts {value('gust', index)} km/h; "
            f"snow {value('snow', index)} cm; UV index {value('uv', index)}"
        )
    return "\n".join(lines)


@dataclass(frozen=True)
class WarningLanguage:
    """A bilingual rendering of one warning version."""

    english: str
    urdu: str
    renderer: str = "deterministic-template-v1"
    schema_version: str = LANGUAGE_SCHEMA_VERSION
    prompt_version: str = PROMPT_VERSION
    glossary_version: str = GLOSSARY_VERSION
    validator_version: str = VALIDATOR_VERSION
    model: str | None = None
    prompt_hash: str | None = None


class WarningLanguageService:
    """Render closed warning facts without inferring or changing hazards.

    Supports two rendering modes:
      - Deterministic: fast, always succeeds, template-based
      - LLM-enhanced: richer language, falls back on failure
    """

    def __init__(
        self,
        use_llm: bool = True,
        llm_config: dict[str, Any] | None = None,
    ):
        self._use_llm = use_llm
        self._llm_client: ChatOpenAI | None = None
        if use_llm:
            try:
                model = (llm_config or {}).get(
                    "model", Config.LM_STUDIO_MODEL
                )
                base_url = (llm_config or {}).get(
                    "base_url", Config.LM_STUDIO_BASE_URL
                )
                api_key = (llm_config or {}).get(
                    "api_key", Config.LM_STUDIO_API_KEY
                )
                self._llm_client = ChatOpenAI(
                    model=model,
                    base_url=base_url,
                    api_key=api_key,
                    temperature=0.2,
                )
                self._model_name = model
            except Exception:
                logger.warning(
                    "LLM init failed — falling back to deterministic rendering",
                    exc_info=True,
                )
                self._use_llm = False

    def render(
        self,
        warning: WarningVersion,
        forecast: dict[str, Any] | None = None,
        require_llm: bool = False,
    ) -> WarningLanguage:
        """Render canonical fields as a human-readable bilingual advisory.

        Tries LLM-enhanced rendering first. Falls back to deterministic
        template on any failure (LLM down, bad output, parse error).
        """
        # Always build the deterministic version (fast, always works)
        deterministic = self._render_deterministic(warning)

        if not self._use_llm or not self._llm_client:
            if require_llm:
                raise RuntimeError("LM Studio advisory generation is unavailable.")
            return deterministic

        try:
            llm_result = self._render_llm(warning, deterministic, forecast)
            if llm_result:
                return llm_result
        except Exception as exc:
            logger.warning(
                "LLM rendering failed for warning=%s — using deterministic",
                warning.finding_id,
                exc_info=True,
            )
            if require_llm:
                raise RuntimeError(
                    "LM Studio could not generate the detailed bilingual advisory."
                ) from exc

        if require_llm:
            raise RuntimeError(
                "LM Studio returned an invalid detailed bilingual advisory."
            )
        return deterministic

    # ── Deterministic rendering (always succeeds) ──────────────────────────

    def _render_deterministic(self, warning: WarningVersion) -> WarningLanguage:
        """Template-based rendering from domain facts."""
        district = _parse_district(warning.location_id)
        eng_hazard, ur_hazard = _HAZARD_LABELS[warning.hazard_type]
        eng_severity, ur_severity = _SEVERITY_LABELS[warning.severity.value]
        eng_certainty, ur_certainty = _CERTAINTY_LABELS[warning.certainty.value]
        eng_urgency, ur_urgency = _URGENCY_LABELS[warning.urgency.value]

        timezone = "Asia/Karachi"
        onset_str = _fmt_datetime(warning.onset, timezone)
        expiry_str = _fmt_datetime(warning.expiry, timezone)
        onset_str_ur = _fmt_datetime_urdu(warning.onset, timezone)
        expiry_str_ur = _fmt_datetime_urdu(warning.expiry, timezone)

        english = (
            f"{eng_hazard} — {eng_severity} for {district}. "
            f"Certainty is {eng_certainty}. "
            f"Conditions expected {eng_urgency}. "
            f"Valid from {onset_str} to {expiry_str}."
        )

        urdu = (
            f"{district} کے لیے {ur_hazard} — {ur_severity}۔ "
            f"یقین {ur_certainty} ہے۔ "
            f"حالات {ur_urgency}۔ "
            f"مدت {onset_str_ur} سے {expiry_str_ur} تک۔"
        )

        return WarningLanguage(english=english, urdu=urdu)

    # ── LLM-enhanced rendering (richer language, falls back on failure) ────

    def _render_llm(
        self,
        warning: WarningVersion,
        _fallback: WarningLanguage,
        forecast: dict[str, Any] | None,
    ) -> WarningLanguage | None:
        """Call LLM to generate richer advisory text from deterministic facts.

        Returns None if LLM output is unusable, so caller falls back.
        """
        district = _parse_district(warning.location_id)
        eng_hazard, ur_hazard = _HAZARD_LABELS[warning.hazard_type]
        eng_severity, ur_severity = _SEVERITY_LABELS[warning.severity.value]
        eng_certainty, ur_certainty = _CERTAINTY_LABELS[warning.certainty.value]
        eng_urgency, ur_urgency = _URGENCY_LABELS[warning.urgency.value]

        timezone = "Asia/Karachi"
        onset_str = _fmt_datetime(warning.onset, timezone)
        expiry_str = _fmt_datetime(warning.expiry, timezone)

        evidence_text = _build_evidence_summary(warning)
        forecast_text = _build_forecast_summary(forecast)

        prompt = (
            f"You are an expert meteorologist writing a public weather advisory "
            f"for {district}, Pakistan.\n\n"
            f"DETERMINISTIC FINDINGS (DO NOT CHANGE THESE FACTS):\n"
            f"- Hazard: {eng_hazard}\n"
            f"- Severity: {eng_severity}\n"
            f"- Certainty: {eng_certainty}\n"
            f"- Urgency: {eng_urgency}\n"
            f"- Valid from: {onset_str}\n"
            f"- Valid until: {expiry_str}\n"
            f"- Evidence: {evidence_text}\n\n"
            f"SELECTED-RANGE DAILY FORECAST (USE THE COMPLETE RANGE):\n"
            f"{forecast_text}\n\n"
            f"YOUR TASK:\n"
            f"Write each language as one cohesive advisory with TWO clearly "
            f"ordered paragraphs separated by a blank line.\n"
            f"Paragraph 1 - WEATHER CONDITIONS:\n"
            f"- Summarize the full selected date range, not only the hazard hour.\n"
            f"- Cover temperature highs/lows, precipitation and probability, "
            f"sky conditions, wind/gusts, and meaningful snow or UV values.\n"
            f"- Describe daily variation or ranges instead of listing raw data.\n"
            f"Paragraph 2 - DETERMINISTIC HAZARD:\n"
            f"- State the exact hazard, severity, certainty, onset, and expiry.\n"
            f"- Explain likely impacts and practical safety actions.\n"
            f"- Use ONLY the deterministic findings for hazard claims.\n"
            f"Do NOT invent hazards or change severity/certainty values.\n\n"
            f"OUTPUT FORMAT - Return ONLY one JSON object with EXACTLY these keys:\n"
            f'{{"location_id": "{warning.location_id}", '
            f'"hazard_type": "{warning.hazard_type.value}", '
            f'"severity": "{warning.severity.value}", '
            f'"certainty": "{warning.certainty.value}", '
            f'"urgency": "{warning.urgency.value}", '
            f'"onset": "{warning.onset.isoformat()}", '
            f'"expiry": "{warning.expiry.isoformat()}", '
            f'"forecast_facts": '
            f'{json.dumps(self._canonical_forecast_facts(forecast))}, '
            f'"english": "...", "urdu": "..."}}\n'
            f"Copy all canonical fields exactly. Do not add any keys.\n\n"
            f"ENGLISH STYLE:\n"
            f"- 5-8 sentences across the two paragraphs\n"
            f"- PMD/NDMA bulletin style, not conversational\n"
            f"- Begin with the selected-range forecast, then the hazard section\n\n"
            f"URDU STYLE:\n"
            f"- Translate the final English meaning faithfully into natural, "
            f"formal Urdu using 5-8 sentences across the same two paragraphs\n"
            f"- MUST use these EXACT Urdu terms (no transliteration):\n"
            f"  Thunderstorm = گرج و چمک\n"
            f"  Rain = بارش\n"
            f"  Heavy Rain = تیز بارش\n"
            f"  Wind = ہوائیں\n"
            f"  Strong Wind = تیز ہوائیں\n"
            f"  Snow = برفباری\n"
            f"  Fog = دھند\n"
            f"  Temperature = درجہ حرارت\n"
            f"  Flash flood = اچانک سیلاب\n"
            f"  Clear sky = صاف آسمان\n"
            f"  Cloudy = ابر آلود\n"
            f"  Advisory = مشورہ\n"
            f"  Warning = انتباہ\n"
            f"  Severe = شدید\n"
            f"  Extreme = انتہائی\n"
            f"- DO NOT write English words in Urdu script\n"
            f"- DO NOT use Latin words in Urdu (except numbers and °C)\n"
            f"CRITICAL: Return ONLY the JSON object. No markdown, no commentary.\n"
        )

        try:
            messages = [
                SystemMessage(
                    content=(
                        "You are an expert meteorologist writing public weather "
                        "advisories for Pakistan. Return ONLY valid JSON matching "
                        "the exact requested schema. "
                        "Urdu MUST use the glossary terms exactly."
                    )
                ),
                HumanMessage(content=prompt),
            ]

            start = time.monotonic()
            response = self._llm_client.invoke(messages)
            elapsed_ms = round((time.monotonic() - start) * 1000)
            raw = response.content

            # Reasoning models (e.g. qwen3.8-27b) put output in
            # reasoning_content and leave content empty.  Fall back to
            # a direct HTTP call that reads both fields.
            if not raw.strip():
                raw = self._call_llm_http(messages)
                elapsed_ms = round((time.monotonic() - start) * 1000)

            logger.info(
                "llm_render_advisory provider=%s model=%s district=%s "
                "hazard=%s severity=%s elapsed_ms=%d response_length=%d",
                "lm-studio",
                self._model_name,
                district,
                warning.hazard_type.value,
                warning.severity.value,
                elapsed_ms,
                len(raw),
            )

            parsed = self._parse_llm_output(raw)
            validated = self._validate_llm_output(parsed, warning, forecast)
            if validated:
                return self._language_from_validated(validated, prompt)

            logger.warning(
                "llm_render_advisory district=%s parsed=None fallback", district
            )
            raise RuntimeError("LM Studio returned invalid advisory JSON.")

        except Exception as exc:
            elapsed_ms = round((time.monotonic() - start) * 1000)
            logger.error(
                "llm_render_advisory provider=%s model=%s district=%s "
                "elapsed_ms=%d error=%s error_class=%s",
                "lm-studio",
                self._model_name,
                district,
                elapsed_ms,
                str(exc)[:200],
                type(exc).__name__,
            )
            raw = self._call_llm_http(messages)
            parsed = self._parse_llm_output(raw)
            validated = self._validate_llm_output(parsed, warning, forecast)
            if validated:
                logger.info(
                    "llm_render_advisory recovered_via_http model=%s district=%s",
                    self._model_name,
                    district,
                )
                return self._language_from_validated(validated, prompt)
            raise RuntimeError(str(exc)) from exc

    def _language_from_validated(
        self, output: dict[str, str], prompt: str
    ) -> WarningLanguage:
        """Build auditable language metadata after validation succeeds."""
        return WarningLanguage(
            english=output["english"],
            urdu=output["urdu"],
            renderer="llm-grounded-v2",
            model=self._model_name,
            prompt_hash=sha256(prompt.encode("utf-8")).hexdigest(),
        )

    @staticmethod
    def _validate_llm_output(
        output: dict[str, Any] | None,
        warning: WarningVersion,
        forecast: dict[str, Any] | None,
    ) -> dict[str, str] | None:
        """Reject schema violations, canonical drift, and bilingual omissions."""
        if not output or set(output) != _OUTPUT_KEYS:
            return None
        string_keys = _OUTPUT_KEYS - {"forecast_facts"}
        if not all(isinstance(output[key], str) for key in string_keys):
            return None

        expected = {
            "location_id": warning.location_id,
            "hazard_type": warning.hazard_type.value,
            "severity": warning.severity.value,
            "certainty": warning.certainty.value,
            "urgency": warning.urgency.value,
            "onset": warning.onset.isoformat(),
            "expiry": warning.expiry.isoformat(),
        }
        if any(output[key] != value for key, value in expected.items()):
            return None
        if output["forecast_facts"] != WarningLanguageService._canonical_forecast_facts(
            forecast
        ):
            return None

        english = output["english"].strip()
        urdu = output["urdu"].strip()
        if not WarningLanguageService._language_terms_match(
            english, urdu, warning
        ):
            return None

        allowed_numbers = WarningLanguageService._fact_numbers(
            warning, output["forecast_facts"]
        )
        if WarningLanguageService._numbers(english) - allowed_numbers:
            return None
        if WarningLanguageService._numbers(urdu) - allowed_numbers:
            return None

        return {key: output[key] for key in _OUTPUT_KEYS}

    @staticmethod
    def _language_terms_match(
        english: str, urdu: str, warning: WarningVersion
    ) -> bool:
        if not english or not urdu or not _URDU_RANGE.search(urdu):
            return False
        eng_hazard, ur_hazard = _HAZARD_LABELS[warning.hazard_type]
        eng_severity, ur_severity = _SEVERITY_LABELS[warning.severity.value]
        return (
            eng_hazard.lower() in english.lower()
            and eng_severity.lower() in english.lower()
            and ur_hazard in urdu
            and ur_severity.strip() in urdu
        )

    @staticmethod
    def _fact_numbers(
        warning: WarningVersion, forecast_facts: list[dict[str, Any]]
    ) -> set[str]:
        values = WarningLanguageService._numbers(
            json.dumps(forecast_facts, ensure_ascii=False)
        )
        values.update(WarningLanguageService._numbers(warning.onset.isoformat()))
        values.update(WarningLanguageService._numbers(warning.expiry.isoformat()))
        for evidence in warning.evidence:
            values.update(
                WarningLanguageService._numbers(
                    json.dumps(evidence, ensure_ascii=False)
                )
            )
        return values

    @staticmethod
    def _numbers(text: str) -> set[str]:
        values = re.findall(r"(?<![\w])\d+(?:\.\d+)?", text)
        return {WarningLanguageService._normalize_number(value) for value in values}

    @staticmethod
    def _normalize_number(value: str) -> str:
        try:
            return f"{float(value):g}"
        except ValueError:
            return value

    @staticmethod
    def _canonical_forecast_facts(
        forecast: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        """Return exact daily facts that model output must echo unchanged."""
        daily = (forecast or {}).get("daily", {})
        if not isinstance(daily, dict):
            return []
        dates = daily.get("time", [])
        if not isinstance(dates, list):
            return []
        fields = (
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
        facts = []
        for index, value in enumerate(dates):
            fact = {"date": value}
            for field in fields:
                values = daily.get(field, [])
                fact[field] = (
                    values[index]
                    if isinstance(values, list) and index < len(values)
                    else None
                )
            facts.append(fact)
        return facts

    def _call_llm_http(self, messages: list) -> str:
        """Direct HTTP call to LM Studio, reading reasoning_content fallback.

        Reasoning models put output in reasoning_content and leave
        content empty.  This method reads both fields.
        """
        import httpx

        msg_dicts = []
        for m in messages:
            role = "system" if isinstance(m, SystemMessage) else "user"
            msg_dicts.append({"role": role, "content": m.content})

        url = f"{self._llm_client.openai_api_base}/chat/completions"
        payload = {
            "model": self._model_name,
            "messages": msg_dicts,
            "temperature": 0.2,
            "max_tokens": 4096,
        }
        for attempt in range(1, 4):
            try:
                response = httpx.post(url, json=payload, timeout=180.0)
                response.raise_for_status()
                choice = response.json()["choices"][0]["message"]
                return choice.get("content") or choice.get("reasoning_content") or ""
            except Exception as exc:
                logger.warning(
                    "llm_http_fallback model=%s attempt=%d error=%s",
                    self._model_name,
                    attempt,
                    str(exc)[:200],
                )
                if attempt < 3:
                    time.sleep(attempt * 2)
        return ""

    @staticmethod
    def _parse_llm_output(raw: str) -> dict[str, Any] | None:
        """Parse a JSON object while tolerating fences, never extra prose."""
        text = raw.strip()
        # Strip markdown code fences
        if text.startswith("```"):
            lines = text.split("\n")
            lines = [line for line in lines if not line.strip().startswith("```")]
            text = "\n".join(lines).strip()

        try:
            data = json.loads(text)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            return None

        return None
