"""Exercise the Lahore quality rubric without calling LM Studio."""

from evals.live_qwen import quality_report

_RAIN_AMOUNTS = (
    "9 اکتوبر کو 120 ملی میٹر اور 10 اکتوبر کو 60 ملی میٹر بارش کا امکان ہے۔"
)
_GENERIC_RAIN = {
    "severity": "moderate",
    "headline_ur": "لاہور میں معتدل بارش کا امکان",
    "body_ur": _RAIN_AMOUNTS,
}
_HEAVY_RAIN = {
    "severity": "severe",
    "headline_ur": "لاہور میں شدید بارش کا امکان",
    "body_ur": _RAIN_AMOUNTS,
}


def test_flags_severity_drift_and_generic_urdu_despite_matching_facts() -> None:
    report = quality_report([_GENERIC_RAIN, _HEAVY_RAIN])

    assert report["observed_severities"] == ["moderate", "severe"]
    assert report["severity_stable"] is False
    assert report["severity_matches_fixture"] is False
    assert report["urdu_heavy_rain_by_run"] == [False, True]
    assert report["urdu_hazard_preserved"] is False


def test_stable_severity_can_still_disagree_with_fixture() -> None:
    report = quality_report([_GENERIC_RAIN, _GENERIC_RAIN])

    assert report["severity_stable"] is True
    assert report["severity_matches_fixture"] is False


def test_explicit_heavy_rain_in_the_body_also_counts() -> None:
    heavy_body = {
        **_HEAVY_RAIN,
        "headline_ur": _GENERIC_RAIN["headline_ur"],
        "body_ur": "لاہور میں موسلا دھار بارش کا امکان ہے۔",
    }
    report = quality_report([heavy_body, _HEAVY_RAIN])

    assert report["severity_stable"] is True
    assert report["severity_matches_fixture"] is True
    assert report["urdu_hazard_preserved"] is True
