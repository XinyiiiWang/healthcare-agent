import { AlertTriangle, CheckCircle2, ClipboardList, History, Loader2, MessageSquareMore, Send, ShieldCheck, XCircle } from "lucide-react";
import { FormEvent, useEffect, useMemo, useState } from "react";
import {
  Assessment,
  HistoryItem,
  closeAssessment,
  contactTeam,
  fetchAssessment,
  fetchHistory,
  submitAssessment,
  submitClarification
} from "./api";

type View = "input" | "result" | "history";

const examples = [
  "化疗后第三天发热 38.5 度，还有寒战",
  "我今天很不舒服",
  "mild nausea, no fever, controlled with medication"
];

export default function App() {
  const [view, setView] = useState<View>("input");
  const [text, setText] = useState(examples[0]);
  const [provider, setProvider] = useState("mock");
  const [assessment, setAssessment] = useState<Assessment | null>(null);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [clarification, setClarification] = useState("");
  const [loading, setLoading] = useState(false);
  const [contactLoading, setContactLoading] = useState(false);
  const [error, setError] = useState("");

  const riskClass = useMemo(() => {
    if (!assessment) return "neutral";
    if (assessment.status === "insufficient_information") return "insufficient";
    return assessment.risk_level || "neutral";
  }, [assessment]);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      const result = await submitAssessment(text, provider);
      setAssessment(result);
      setView("result");
    } catch (err) {
      setError(err instanceof Error ? err.message : "提交失败");
    } finally {
      setLoading(false);
    }
  }

  async function handleClarification(cannotProvideMore: boolean) {
    if (!assessment) return;
    setLoading(true);
    setError("");
    try {
      const result = await submitClarification(assessment.assessment_id, clarification, cannotProvideMore);
      setAssessment(result);
      setClarification("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "提交澄清失败");
    } finally {
      setLoading(false);
    }
  }

  async function loadHistory() {
    setLoading(true);
    setError("");
    try {
      setHistory(await fetchHistory());
      setView("history");
    } catch (err) {
      setError(err instanceof Error ? err.message : "历史加载失败");
    } finally {
      setLoading(false);
    }
  }

  async function openHistoryItem(id: number) {
    setLoading(true);
    try {
      setAssessment(await fetchAssessment(id));
      setView("result");
    } finally {
      setLoading(false);
    }
  }

  async function handleContact() {
    if (!assessment) return;
    setContactLoading(true);
    setError("");
    try {
      await contactTeam(assessment.assessment_id, "Patient clicked contact care team");
      const refreshed = await fetchAssessment(assessment.assessment_id);
      setAssessment(refreshed);
      setHistory((items) =>
        items.map((item) =>
          item.assessment_id === refreshed.assessment_id
            ? { ...item, contact_request_status: refreshed.contact_request_status }
            : item
        )
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建协同请求失败");
    } finally {
      setContactLoading(false);
    }
  }

  async function handleClose() {
    if (!assessment) return;
    await closeAssessment(assessment.assessment_id);
    setAssessment({ ...assessment, status: "closed" });
  }

  useEffect(() => {
    fetchHistory().then(setHistory).catch(() => undefined);
  }, []);

  return (
    <main className="app-shell">
      <aside className="sidebar">
        <div>
          <p className="eyebrow">Breast Cancer Side Effect Triage</p>
          <h1>副作用风险评估原型</h1>
        </div>
        <nav>
          <button className={view === "input" ? "active" : ""} onClick={() => setView("input")} title="输入评估">
            <ClipboardList size={18} /> 输入
          </button>
          <button className={view === "history" ? "active" : ""} onClick={loadHistory} title="历史记录">
            <History size={18} /> 历史
          </button>
        </nav>
        <div className="safety">
          本工具仅用于分诊辅助，不提供诊断。高风险或不确定时请联系医疗团队或线下就医。
        </div>
      </aside>

      <section className="workspace">
        {error && <div className="error"><XCircle size={18} /> {error}</div>}
        {view === "input" && (
          <form className="panel" onSubmit={handleSubmit}>
            <div className="panel-header">
              <div>
                <p className="eyebrow">Free Text Input</p>
                <h2>描述当前副作用</h2>
              </div>
              <select value={provider} onChange={(event) => setProvider(event.target.value)} aria-label="LLM provider">
                <option value="mock">Mock</option>
                <option value="openai">OpenAI</option>
                <option value="anthropic">Anthropic</option>
              </select>
            </div>
            <textarea value={text} onChange={(event) => setText(event.target.value)} rows={9} />
            <div className="examples">
              {examples.map((example) => (
                <button type="button" key={example} onClick={() => setText(example)}>
                  {example}
                </button>
              ))}
            </div>
            <button className="primary" disabled={loading || !text.trim()}>
              {loading ? <Loader2 className="spin" size={18} /> : <Send size={18} />} 提交评估
            </button>
          </form>
        )}

        {view === "result" && assessment && (
          <div className="result-layout">
            <section className={`result-hero ${riskClass}`}>
              <div>
                <p className="eyebrow">Assessment Result</p>
                <h2>{statusLabel(assessment)}</h2>
                <p>{assessment.recommendation}</p>
              </div>
              {assessment.status === "urgent_risk" ? <AlertTriangle size={34} /> : <CheckCircle2 size={34} />}
            </section>

            {assessment.status === "needs_clarification" && (
              <section className="panel">
                <h3>需要补充信息</h3>
                <div className="question-list">
                  {assessment.clarification_questions.map((question) => (
                    <div key={question.id}>{question.question}</div>
                  ))}
                </div>
                <textarea value={clarification} onChange={(event) => setClarification(event.target.value)} rows={4} />
                <div className="actions">
                  <button className="primary" onClick={() => handleClarification(false)} disabled={loading || !clarification.trim()}>
                    <MessageSquareMore size={18} /> 提交补充
                  </button>
                  <button onClick={() => handleClarification(true)} disabled={loading}>
                    无法提供更多信息
                  </button>
                </div>
              </section>
            )}

            <section className="details-grid">
              <Info title="是否建议联系团队" value={assessment.contact_team_recommended ? "建议联系" : "暂不强制"} />
              <Info title="依据" value={assessment.rationale} />
              <Info title="协同请求" value={assessment.contact_request_status === "created" ? "已创建" : "未创建"} />
            </section>

            <details className="audit-panel">
              <summary>
                <ShieldCheck size={18} />
                内部审计信息
              </summary>
              <section className="details-grid audit-grid">
                <Info title="命中规则" value={ruleAuditLabel(assessment)} />
                <Info title="规则来源" value={assessment.evidence.rule_source} />
                <Info title="生成时间" value={new Date(assessment.audit.generated_at).toLocaleString()} />
                <Info title="规则版本" value={assessment.audit.rule_version} />
                <Info title="Agent / Prompt" value={`${assessment.audit.agent_version} / ${assessment.audit.prompt_version}`} />
                <Info title="Provider / Model" value={`${assessment.audit.provider} / ${assessment.audit.model}`} />
              </section>
            </details>

            <div className="actions">
              <button className="primary" onClick={handleContact} disabled={contactLoading || assessment.contact_request_status === "created"}>
                {contactLoading ? <Loader2 className="spin" size={18} /> : <MessageSquareMore size={18} />}
                {assessment.contact_request_status === "created" ? "协同请求已创建" : "联系团队"}
              </button>
              <button onClick={handleClose}>
                <XCircle size={18} /> 关闭评估
              </button>
            </div>
            <p className="disclaimer">{assessment.safety_disclaimer}</p>
          </div>
        )}

        {view === "history" && (
          <section className="panel">
            <div className="panel-header">
              <div>
                <p className="eyebrow">History</p>
                <h2>历史记录</h2>
              </div>
              <button onClick={loadHistory}>{loading ? "加载中" : "刷新"}</button>
            </div>
            <div className="history-list">
              {history.map((item) => (
                <button key={item.assessment_id} onClick={() => openHistoryItem(item.assessment_id)}>
                  <span className={`pill ${item.risk_level || item.status}`}>{item.risk_level || item.status}</span>
                  <span>{item.text_preview}</span>
                  <time>{new Date(item.generated_at).toLocaleString()}</time>
                </button>
              ))}
              {!history.length && <p className="muted">暂无历史记录</p>}
            </div>
          </section>
        )}
      </section>
    </main>
  );
}

function Info({ title, value }: { title: string; value: string }) {
  return (
    <div className="info">
      <span>{title}</span>
      <strong>{value}</strong>
    </div>
  );
}

function statusLabel(assessment: Assessment) {
  if (assessment.status === "urgent_risk") return "高风险";
  if (assessment.status === "insufficient_information") return "信息不足";
  if (assessment.status === "needs_clarification") return "需要补充信息";
  if (assessment.status === "closed") return "已关闭";
  if (assessment.risk_level === "medium") return "中风险";
  if (assessment.risk_level === "low") return "低风险";
  return "评估完成";
}

function ruleAuditLabel(assessment: Assessment) {
  const ruleIds = assessment.evidence.matched_rule_ids.length
    ? assessment.evidence.matched_rule_ids.join(", ")
    : assessment.evidence.matched_rule_id;
  const missing = assessment.evidence.missing_fields.length
    ? `；缺失字段：${assessment.evidence.missing_fields.join(", ")}`
    : "";

  if (ruleIds) {
    return `${ruleIds}；风险等级：${assessment.risk_level || "未分层"}；依据：${assessment.evidence.rationale}${missing}`;
  }

  if (assessment.evidence.insufficiency_rule_id) {
    return `${assessment.evidence.insufficiency_rule_id}；未生成风险等级；原因：${assessment.evidence.rationale}${missing}`;
  }

  return `未命中明确规则；依据：${assessment.evidence.rationale || "无"}`;
}
