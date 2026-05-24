from __future__ import annotations

import os
import json
import re
from dataclasses import dataclass
from typing import Any, Protocol

import httpx


@dataclass(frozen=True)
class ProviderResult:
    perception: dict[str, Any]
    advice_text: str
    model: str


class LLMProvider(Protocol):
    name: str
    model: str

    def select_action(
        self,
        prompt: str,
        state: dict[str, Any],
        steps: list[dict[str, Any]],
        repair_error: str | None = None,
    ) -> str:
        ...

    def perceive(self, text: str, patient_context: dict[str, Any]) -> dict[str, Any]:
        ...

    def generate_advice(self, text: str, rule_result: Any, patient_context: dict[str, Any]) -> str:
        ...


class MockProvider:
    name = "mock"
    model = "mock-model"

    def select_action(
        self,
        prompt: str,
        state: dict[str, Any],
        steps: list[dict[str, Any]],
        repair_error: str | None = None,
    ) -> str:
        if not state.get("patient_context"):
            action = {
                "rationale": "Load patient context before extracting perception.",
                "action": "load_patient_context",
                "action_input": {"include_recent_assessments": True},
            }
        elif not state.get("perception"):
            action = {
                "rationale": "Extract structured perception from the patient text.",
                "action": "extract_perception",
                "action_input": {"focus": ["symptoms", "temperature", "red_flags", "missing_fields", "history_events"]},
            }
        elif not state.get("assessment_persisted"):
            action = {
                "rationale": "Persist the assessment before saving result evidence.",
                "action": "persist_assessment",
                "action_input": {"reason": "Perception is ready."},
            }
        elif not state.get("rule_result"):
            action = {
                "rationale": "Run deterministic rules before advice generation.",
                "action": "evaluate_rules",
                "action_input": {"include_clarification_options": True},
            }
        elif not state.get("advice_text"):
            action = {
                "rationale": "Generate patient-facing advice from the rule result.",
                "action": "generate_advice",
                "action_input": {"language": state.get("language") or "zh", "tone": "concise_patient_facing"},
            }
        elif not state.get("result_persisted"):
            action = {
                "rationale": "Persist final advice and evidence.",
                "action": "persist_result",
                "action_input": {"reason": "Rule result and advice are ready."},
            }
        else:
            action = {
                "rationale": "All required steps are complete.",
                "action": "finish",
                "action_input": {"summary": "Assessment completed after deterministic rule evaluation and result persistence."},
            }
        return json.dumps(action, ensure_ascii=False)

    def perceive(self, text: str, patient_context: dict[str, Any]) -> dict[str, Any]:
        normalized = text.lower()
        symptoms: list[str] = []
        red_flags: list[str] = []
        if _contains(normalized, ["发热", "发烧", "fever"]):
            symptoms.append("fever")
        if _contains(normalized, ["寒战", "chills"]):
            symptoms.append("chills")
        if _contains(normalized, ["腹泻", "diarrhea"]):
            symptoms.append("diarrhea")
        if _contains(normalized, ["呕吐", "vomiting"]):
            symptoms.append("vomiting")
        if _contains(normalized, ["恶心", "nausea"]):
            symptoms.append("nausea")
        if _contains(normalized, ["潮热", "hot flash"]):
            symptoms.append("hot flashes")
        if _contains(normalized, ["胸痛", "呼吸困难", "chest pain", "trouble breathing", "shortness of breath"]):
            red_flags.append("red_flag_symptom")
        temperature = _extract_temperature(normalized)
        history_events = []
        if _contains(normalized, ["化疗", "chemo", "chemotherapy"]):
            history_events.append(
                {
                    "field": "recent_treatment",
                    "new_value": {"value": "chemotherapy"},
                    "confidence": 0.8,
                    "status": "inferred",
                }
            )
        return {
            "intent": "side_effect_assessment",
            "symptoms": symptoms,
            "temperature_c": temperature,
            "severity": "mild" if _contains(normalized, ["轻微", "轻度", "mild", "controlled", "可控"]) else None,
            "red_flags": red_flags,
            "missing_fields": [] if symptoms else ["symptoms", "severity", "duration"],
            "language": "zh" if re.search(r"[\u4e00-\u9fff]", text) else "en",
            "history_events": history_events,
        }

    def generate_advice(self, text: str, rule_result: Any, patient_context: dict[str, Any]) -> str:
        return rule_result.recommendation


class OpenAIProvider(MockProvider):
    name = "openai"

    def __init__(self) -> None:
        self.model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")

    def select_action(
        self,
        prompt: str,
        state: dict[str, Any],
        steps: list[dict[str, Any]],
        repair_error: str | None = None,
    ) -> str:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            return super().select_action(prompt, state, steps, repair_error)
        try:
            payload = {
                "model": self.model,
                "input": prompt,
                "instructions": "Return only valid JSON for the next ReAct tool action. Do not include hidden reasoning.",
                "temperature": 0,
                "max_output_tokens": 500,
            }
            with httpx.Client(timeout=30) as client:
                response = client.post(
                    "https://api.openai.com/v1/responses",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json=payload,
                )
                response.raise_for_status()
            return _openai_text(response.json()) or super().select_action(prompt, state, steps, repair_error)
        except Exception:
            return super().select_action(prompt, state, steps, repair_error)

    def perceive(self, text: str, patient_context: dict[str, Any]) -> dict[str, Any]:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            return super().perceive(text, patient_context)
        prompt = _perception_prompt(text, patient_context)
        try:
            payload = {
                "model": self.model,
                "input": prompt,
                "instructions": "Return only valid JSON for clinical triage perception. Do not include markdown.",
                "temperature": 0,
                "max_output_tokens": 600,
            }
            with httpx.Client(timeout=30) as client:
                response = client.post(
                    "https://api.openai.com/v1/responses",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json=payload,
                )
                response.raise_for_status()
            return _merge_perception(super().perceive(text, patient_context), _parse_json_text(_openai_text(response.json())))
        except Exception:
            return super().perceive(text, patient_context)

    def generate_advice(self, text: str, rule_result: Any, patient_context: dict[str, Any]) -> str:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            return super().generate_advice(text, rule_result, patient_context)
        try:
            payload = {
                "model": self.model,
                "input": _advice_prompt(text, rule_result, patient_context),
                "instructions": "Write concise patient-facing Chinese advice. Never downgrade the supplied rule result.",
                "temperature": 0.2,
                "max_output_tokens": 500,
            }
            with httpx.Client(timeout=30) as client:
                response = client.post(
                    "https://api.openai.com/v1/responses",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json=payload,
                )
                response.raise_for_status()
            return _openai_text(response.json()) or rule_result.recommendation
        except Exception:
            return rule_result.recommendation


class AnthropicProvider(MockProvider):
    name = "anthropic"

    def __init__(self) -> None:
        self.model = os.getenv("ANTHROPIC_MODEL", "claude-3-5-haiku-latest")

    def select_action(
        self,
        prompt: str,
        state: dict[str, Any],
        steps: list[dict[str, Any]],
        repair_error: str | None = None,
    ) -> str:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            return super().select_action(prompt, state, steps, repair_error)
        try:
            return self._message(
                system="Return only valid JSON for the next ReAct tool action. Do not include hidden reasoning.",
                user=prompt,
                max_tokens=500,
                temperature=0,
            ) or super().select_action(prompt, state, steps, repair_error)
        except Exception:
            return super().select_action(prompt, state, steps, repair_error)

    def perceive(self, text: str, patient_context: dict[str, Any]) -> dict[str, Any]:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            return super().perceive(text, patient_context)
        try:
            response = self._message(
                system="Return only valid JSON for clinical triage perception. Do not include markdown.",
                user=_perception_prompt(text, patient_context),
                max_tokens=600,
                temperature=0,
            )
            return _merge_perception(super().perceive(text, patient_context), _parse_json_text(response))
        except Exception:
            return super().perceive(text, patient_context)

    def generate_advice(self, text: str, rule_result: Any, patient_context: dict[str, Any]) -> str:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            return super().generate_advice(text, rule_result, patient_context)
        try:
            response = self._message(
                system="Write concise patient-facing Chinese advice. Never downgrade the supplied rule result.",
                user=_advice_prompt(text, rule_result, patient_context),
                max_tokens=500,
                temperature=0.2,
            )
            return response or rule_result.recommendation
        except Exception:
            return rule_result.recommendation

    def _message(self, system: str, user: str, max_tokens: int, temperature: float) -> str:
        api_key = os.getenv("ANTHROPIC_API_KEY", "")
        payload = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        with httpx.Client(timeout=30) as client:
            response = client.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            response.raise_for_status()
        body = response.json()
        return "\n".join(part.get("text", "") for part in body.get("content", []) if part.get("type") == "text").strip()


def get_provider(name: str | None) -> LLMProvider:
    if name == "openai":
        return OpenAIProvider()
    if name == "anthropic":
        return AnthropicProvider()
    return MockProvider()


def _contains(text: str, needles: list[str]) -> bool:
    return any(needle in text for needle in needles)


def _extract_temperature(text: str) -> float | None:
    match = re.search(r"(\d{2}(?:\.\d)?)\s*(?:度|c|℃)?", text, flags=re.IGNORECASE)
    if not match:
        return None
    value = float(match.group(1))
    return value if 30 <= value <= 45 else None


def _perception_prompt(text: str, patient_context: dict[str, Any]) -> str:
    return json.dumps(
        {
            "task": "Extract structured perception for a breast-cancer side-effect triage prototype.",
            "required_json_keys": [
                "intent",
                "symptoms",
                "temperature_c",
                "severity",
                "red_flags",
                "missing_fields",
                "language",
                "history_events",
            ],
            "patient_text": text,
            "patient_context": patient_context,
            "safety_rule": "If information is vague, list missing_fields instead of inventing symptoms.",
        },
        ensure_ascii=False,
    )


def _advice_prompt(text: str, rule_result: Any, patient_context: dict[str, Any]) -> str:
    return json.dumps(
        {
            "task": "Generate patient-facing advice from deterministic triage result.",
            "patient_text": text,
            "patient_context": patient_context,
            "status": rule_result.status,
            "risk_level": rule_result.risk_level,
            "matched_rule_id": rule_result.matched_rule_id,
            "insufficiency_rule_id": rule_result.insufficiency_rule_id,
            "rule_recommendation": rule_result.recommendation,
            "rationale": rule_result.rationale,
            "hard_constraints": [
                "Do not diagnose.",
                "Do not downgrade the supplied risk.",
                "If information is insufficient, say reliable assessment is not possible and recommend contacting the care team.",
            ],
        },
        ensure_ascii=False,
    )


def _openai_text(body: dict[str, Any]) -> str:
    if isinstance(body.get("output_text"), str):
        return body["output_text"].strip()
    chunks = []
    for item in body.get("output", []):
        for content in item.get("content", []):
            if content.get("type") in {"output_text", "text"} and content.get("text"):
                chunks.append(content["text"])
    return "\n".join(chunks).strip()


def _parse_json_text(text: str) -> dict[str, Any]:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            return {}
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            return {}


def _merge_perception(base: dict[str, Any], llm: dict[str, Any]) -> dict[str, Any]:
    if not llm:
        return base
    merged = {**base, **{key: value for key, value in llm.items() if value not in (None, "", [])}}
    if base.get("history_events") and not llm.get("history_events"):
        merged["history_events"] = base["history_events"]
    return merged
