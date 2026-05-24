export type AssessmentStatus = "needs_clarification" | "insufficient_information" | "risk_assessed" | "urgent_risk" | "closed";
export type RiskLevel = "high" | "medium" | "low" | null;

export type Assessment = {
  assessment_id: number;
  patient_id: string;
  status: AssessmentStatus;
  risk_level: RiskLevel;
  recommendation: string;
  contact_team_recommended: boolean;
  safety_disclaimer: string;
  rationale: string;
  clarification_questions: Array<{ id: string; question: string }>;
  evidence: {
    matched_rule_id: string | null;
    matched_rule_ids: string[];
    insufficiency_rule_id: string | null;
    rule_version: string;
    rule_source: string;
    rationale: string;
    missing_fields: string[];
  };
  audit: {
    generated_at: string;
    rule_version: string;
    agent_version: string;
    prompt_version: string;
    provider: string;
    model: string;
  };
  perception: Record<string, unknown>;
  patient_context: Record<string, unknown>;
  contact_request_status: string | null;
};

export type HistoryItem = {
  assessment_id: number;
  patient_id: string;
  status: AssessmentStatus;
  risk_level: RiskLevel;
  text_preview: string;
  generated_at: string;
  contact_request_status: string | null;
};

const jsonHeaders = { "Content-Type": "application/json" };

export async function submitAssessment(text: string, provider: string): Promise<Assessment> {
  const response = await fetch("/api/assessments", {
    method: "POST",
    headers: jsonHeaders,
    body: JSON.stringify({ patient_id: "demo-patient", text, provider })
  });
  return readJson(response);
}

export async function submitClarification(assessmentId: number, answer: string, cannotProvideMore: boolean): Promise<Assessment> {
  const response = await fetch(`/api/assessments/${assessmentId}/clarifications`, {
    method: "POST",
    headers: jsonHeaders,
    body: JSON.stringify({
      answers: answer ? [{ question_id: "free_text", answer }] : [],
      cannot_provide_more: cannotProvideMore
    })
  });
  return readJson(response);
}

export async function fetchAssessment(assessmentId: number): Promise<Assessment> {
  const response = await fetch(`/api/assessments/${assessmentId}`);
  return readJson(response);
}

export async function fetchHistory(): Promise<HistoryItem[]> {
  const response = await fetch("/api/assessments?patient_id=demo-patient");
  const body = await readJson<{ items: HistoryItem[] }>(response);
  return body.items;
}

export async function contactTeam(assessmentId: number, reason: string): Promise<{ id: number; assessment_id: number; status: string }> {
  const response = await fetch(`/api/assessments/${assessmentId}/contact-requests`, {
    method: "POST",
    headers: jsonHeaders,
    body: JSON.stringify({ reason })
  });
  return readJson(response);
}

export async function closeAssessment(assessmentId: number): Promise<void> {
  const response = await fetch(`/api/assessments/${assessmentId}/close`, { method: "POST" });
  await readJson(response);
}

async function readJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `Request failed with ${response.status}`);
  }
  return response.json() as Promise<T>;
}
