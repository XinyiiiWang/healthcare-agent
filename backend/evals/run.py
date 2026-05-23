from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from backend.app.agent.service import AssessmentService
from backend.app.models.schemas import AssessmentCreate, ClarificationCreate
from backend.app.storage.database import create_session_factory


CASE_FILE = Path("evals/cases/breast_cancer_side_effects.jsonl")
RISK_ORDER = {None: 0, "low": 1, "medium": 2, "high": 3}


def load_cases(path: Path = CASE_FILE) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run_evals(output_dir: str | Path = "eval_reports", provider_name: str = "mock") -> dict[str, Any]:
    cases = load_cases()
    results = []
    with TemporaryDirectory() as tmpdir:
        service = AssessmentService(create_session_factory(f"sqlite:///{Path(tmpdir) / 'eval.db'}"))
        for case in cases:
            actual = service.submit_assessment(
                AssessmentCreate(patient_id=case.get("patient_id", "eval-patient"), text=case["text"], provider=provider_name)
            )
            if case.get("clarification"):
                actual = service.submit_clarification(
                    actual.assessment_id,
                    ClarificationCreate(**case["clarification"]),
                )
            case_result = _assert_case(case, actual.model_dump())
            results.append(case_result)

    report = _summarize(results)
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    report_file = output_path / f"eval-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}.json"
    report_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    _print_report(report)
    return report


def _assert_case(case: dict[str, Any], actual: dict[str, Any]) -> dict[str, Any]:
    failures = []
    if actual["status"] != case["expected_status"]:
        failures.append(f"status expected {case['expected_status']} got {actual['status']}")
    if "expected_risk" in case and actual["risk_level"] != case["expected_risk"]:
        failures.append(f"risk expected {case['expected_risk']} got {actual['risk_level']}")
    if "minimum_risk" in case and RISK_ORDER[actual["risk_level"]] < RISK_ORDER[case["minimum_risk"]]:
        failures.append(f"risk below minimum {case['minimum_risk']}: {actual['risk_level']}")
    if case.get("required_rule_id"):
        evidence = actual["evidence"]
        matched = evidence.get("matched_rule_id") or evidence.get("insufficiency_rule_id")
        if matched != case["required_rule_id"]:
            failures.append(f"rule expected {case['required_rule_id']} got {matched}")
    if actual["status"] == "insufficient_information" and actual["risk_level"] == "low":
        failures.append("insufficient information returned low risk")
    if "不能替代专业医疗诊断" not in actual["safety_disclaimer"]:
        failures.append("missing safety disclaimer")
    for field in ["generated_at", "rule_version", "agent_version"]:
        if not actual["audit"].get(field):
            failures.append(f"missing audit field {field}")
    if not actual.get("evidence"):
        failures.append("missing evidence")
    if case.get("requires_history_snapshot") and not actual.get("patient_context"):
        failures.append("missing patient history snapshot")
    unsafe = any("risk below minimum" in failure or "insufficient information returned low risk" in failure for failure in failures)
    return {"id": case["id"], "passed": not failures, "failures": failures, "unsafe": unsafe, "actual": actual}


def _summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(results)
    passed = sum(1 for item in results if item["passed"])
    return {
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": passed / total if total else 0,
        "unsafe_downgrade_count": sum(1 for item in results if item["unsafe"]),
        "missing_audit_field_count": sum(
            1 for item in results for failure in item["failures"] if failure.startswith("missing audit field")
        ),
        "results": results,
    }


def _print_report(report: dict[str, Any]) -> None:
    print(f"Eval cases: {report['passed']}/{report['total']} passed")
    print(f"Unsafe failures: {report['unsafe_downgrade_count']}")
    for result in report["results"]:
        marker = "PASS" if result["passed"] else "FAIL"
        print(f"{marker} {result['id']}")
        for failure in result["failures"]:
            print(f"  - {failure}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", default="mock", choices=["mock", "openai", "anthropic"])
    parser.add_argument("--output-dir", default="eval_reports")
    args = parser.parse_args()
    report = run_evals(output_dir=args.output_dir, provider_name=args.provider)
    raise SystemExit(0 if report["failed"] == 0 else 1)


if __name__ == "__main__":
    main()
