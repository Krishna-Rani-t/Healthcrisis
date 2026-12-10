import { RefreshCw, Send, Sparkles } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api, isAbortError } from "../api/client";
import {
  MAX_QUESTION_LENGTH,
  NEXT_ACTIONS_QUESTION,
  ROLE_OPTIONS,
  SUGGESTED_QUESTIONS,
} from "../lib/copilot";
import type { AssistantContext, AssistantRole, CopilotAnswer, FacilityHealthSummary } from "../types/supply";

interface CopilotPanelProps {
  backend: "gemini" | "rules" | undefined;
  facilities: Pick<FacilityHealthSummary, "facility_id" | "facility_name">[];
  /** Changes whenever the analysis changes, so stale answers are flagged. */
  contextKey: string;
}

/**
 * Context-aware supply assistant. The user says who they are (role + facility);
 * the assistant immediately briefs them with their next best actions and answers
 * free-text questions scoped to that context, grounded in the live analysis.
 */
export function CopilotPanel({ backend, facilities, contextKey }: CopilotPanelProps) {
  const [role, setRole] = useState<AssistantRole>("network_coordinator");
  const [facilityId, setFacilityId] = useState("");
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<CopilotAnswer | null>(null);
  const [answeredFor, setAnsweredFor] = useState(contextKey);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);

  // A facility from another scenario is meaningless here: fall back to the whole network.
  const scopedFacility = facilities.some((f) => f.facility_id === facilityId) ? facilityId : "";
  const stale = answer !== null && answeredFor !== contextKey;

  const ask = useCallback(
    async (text: string, context: AssistantContext) => {
      const trimmed = text.trim();
      if (trimmed.length < 3) {
        setError("Please enter a question of at least 3 characters.");
        return;
      }
      controllerRef.current?.abort();
      const controller = new AbortController();
      controllerRef.current = controller;
      setLoading(true);
      setError(null);
      try {
        setAnswer(await api.askCopilot(trimmed, context, controller.signal));
        setAnsweredFor(contextKey);
      } catch (err) {
        if (!isAbortError(err))
          setError(err instanceof Error ? err.message : "The assistant is unavailable.");
      } finally {
        if (controllerRef.current === controller) setLoading(false);
      }
    },
    [contextKey],
  );

  const currentContext = (): AssistantContext => ({ role, facility_id: scopedFacility || null });

  // Proactive briefing for the default persona as soon as the dashboard loads (once).
  const briefedRef = useRef(false);
  useEffect(() => {
    if (briefedRef.current) return undefined;
    const briefing = setTimeout(() => {
      briefedRef.current = true;
      void ask(NEXT_ACTIONS_QUESTION, { role: "network_coordinator", facility_id: null });
    }, 0);
    return () => clearTimeout(briefing);
  }, [ask]);

  // Cancel any in-flight question when the panel unmounts.
  useEffect(() => () => controllerRef.current?.abort(), []);

  const changeRole = (next: AssistantRole) => {
    setRole(next);
    void ask(NEXT_ACTIONS_QUESTION, { role: next, facility_id: scopedFacility || null });
  };

  const changeFacility = (next: string) => {
    setFacilityId(next);
    void ask(NEXT_ACTIONS_QUESTION, { role, facility_id: next || null });
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void ask(question, currentContext());
  };

  const engineLabel = backend === "gemini" ? "Google Gemini" : "rule-based decision engine";

  return (
    <section className="card copilot" aria-labelledby="copilot-heading" aria-busy={loading}>
      <div>
        <h2 id="copilot-heading" className="section-eyebrow">
          <Sparkles size={15} /> Supply assistant
        </h2>
        <p className="card-subtitle">
          Tell it who you are: it ranks your next best actions and answers questions from the live analysis
          (powered by the {engineLabel}). Decisions stay with authorised staff.
        </p>
      </div>

      <div className="persona-row">
        <div className="field">
          <label htmlFor="assistant-role">I am a</label>
          <select
            id="assistant-role"
            value={role}
            onChange={(event) => changeRole(event.target.value as AssistantRole)}
          >
            {ROLE_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="assistant-facility">My facility</label>
          <select
            id="assistant-facility"
            value={scopedFacility}
            onChange={(event) => changeFacility(event.target.value)}
          >
            <option value="">Whole network</option>
            {facilities.map((f) => (
              <option key={f.facility_id} value={f.facility_id}>
                {f.facility_name}
              </option>
            ))}
          </select>
        </div>
      </div>

      <form className="copilot-form" onSubmit={onSubmit}>
        <label htmlFor="copilot-question" className="sr-only">
          Question for the supply assistant
        </label>
        <input
          id="copilot-question"
          type="text"
          value={question}
          maxLength={MAX_QUESTION_LENGTH}
          placeholder="e.g. Why is insulin at risk in North Valley?"
          onChange={(event) => setQuestion(event.target.value)}
          autoComplete="off"
        />
        <button type="submit" className="btn btn-primary" disabled={loading}>
          <Send size={14} /> {loading ? "Thinking…" : "Ask"}
        </button>
      </form>
      <div className="chip-row" role="group" aria-label="Suggested questions">
        {SUGGESTED_QUESTIONS.map((q) => (
          <button
            key={q}
            type="button"
            className="chip"
            disabled={loading}
            onClick={() => {
              setQuestion(q);
              void ask(q, currentContext());
            }}
          >
            {q}
          </button>
        ))}
      </div>
      {error && (
        <p role="alert" className="text-critical cell-sub">
          {error}
        </p>
      )}
      <div aria-live="polite">
        {answer && (
          <div className="copilot-answer">
            <div className="answer-meta">
              <span className={`badge ${answer.source === "gemini" ? "badge-info" : "badge-neutral"}`}>
                {answer.source === "gemini" ? `Gemini · ${answer.model ?? ""}` : "Decision engine"}
              </span>
              {answer.context_label && <span className="cell-sub">For the {answer.context_label}</span>}
            </div>
            {stale && (
              <p className="stale-note">
                The analysis changed since this answer.{" "}
                <button
                  type="button"
                  className="btn btn-outline btn-sm"
                  onClick={() => void ask(NEXT_ACTIONS_QUESTION, currentContext())}
                >
                  <RefreshCw size={12} /> Refresh my briefing
                </button>
              </p>
            )}
            <p>{answer.answer}</p>
          </div>
        )}
      </div>
    </section>
  );
}
