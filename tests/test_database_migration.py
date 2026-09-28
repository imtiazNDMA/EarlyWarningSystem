from scripts.migrate_mongo_to_postgres import COLLECTIONS, reconcile


def _manifest(**overrides):
    manifest = {name: [] for name in COLLECTIONS}
    manifest.update(overrides)
    return manifest


def test_reconciliation_matches_identical_manifests():
    source = _manifest(forecast_runs=["run-1|checksum-1"])

    report = reconcile(source, source)

    assert report["matches"] is True
    assert report["collections"]["forecast_runs"]["source_digest"] == report[
        "collections"
    ]["forecast_runs"]["target_digest"]


def test_reconciliation_reports_missing_and_unexpected_records():
    source = _manifest(forecast_runs=["run-1|checksum-1"])
    target = _manifest(forecast_runs=["run-2|checksum-2"])

    report = reconcile(source, target)

    assert report["matches"] is False
    assert report["collections"]["forecast_runs"]["missing"] == [
        "run-1|checksum-1"
    ]
    assert report["collections"]["forecast_runs"]["unexpected"] == [
        "run-2|checksum-2"
    ]


def test_post_cutover_reconciliation_allows_target_only_records():
    source = _manifest(forecast_runs=["run-1|checksum-1"])
    target = _manifest(
        forecast_runs=["run-1|checksum-1", "run-2|checksum-2"]
    )

    report = reconcile(source, target, allow_target_additions=True)

    assert report["matches"] is True
    assert report["collections"]["forecast_runs"]["unexpected"] == [
        "run-2|checksum-2"
    ]
