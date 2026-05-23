from backend.evals.run import run_evals


def test_eval_harness_reports_passes(tmp_path):
    report = run_evals(output_dir=tmp_path, provider_name="mock")
    assert report["total"] >= 5
    assert report["unsafe_downgrade_count"] == 0
    assert report["missing_audit_field_count"] == 0
    assert report["passed"] == report["total"]
    assert list(tmp_path.glob("*.json"))
