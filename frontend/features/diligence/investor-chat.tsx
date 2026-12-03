"use client";

import { type FormEvent, useEffect, useState } from "react";
import { MessageSquareText, Send, Sparkles } from "lucide-react";
import { dateLabel, isOrganizationAccessRevoked, responseData } from "../workspace/types";
import styles from "./investor-chat.module.css";

type ReasoningStep = { label: string; content: string };

type ChatMessage = {
  message_id: string;
  role: "user" | "assistant";
  author_user_id: string | null;
  content: string;
  reasoning_steps: ReasoningStep[];
  cited_evidence_ids: string[];
  provider_status: "available" | "unavailable" | "budget_exhausted";
  created_at: string;
};

export function InvestorChat({
  companyId,
  companyName,
  organizationId,
  role,
  isOrganizationActive,
  onAccessRevoked,
}: {
  companyId: string;
  companyName: string;
  organizationId: string;
  role: "admin" | "member" | "viewer" | "";
  isOrganizationActive: () => boolean;
  onAccessRevoked: () => void;
}) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(true);
  const [question, setQuestion] = useState("");
  const [acknowledged, setAcknowledged] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    const fetchHistory = async () => {
      try {
        const data = (await responseData(
          await fetch(
            `/api/vc/api/v1/companies/${encodeURIComponent(companyId)}/chat?organizationId=${encodeURIComponent(organizationId)}`,
            { cache: "no-store" },
          ),
        )) as { messages?: ChatMessage[] };
        if (!active || !isOrganizationActive()) return;
        setMessages(data.messages ?? []);
        setError("");
      } catch (reason) {
        if (!active || !isOrganizationActive()) return;
        if (isOrganizationAccessRevoked(reason)) {
          onAccessRevoked();
          return;
        }
        setError(reason instanceof Error ? reason.message : "Could not load Investor Chat history.");
      } finally {
        if (active && isOrganizationActive()) setLoading(false);
      }
    };
    void fetchHistory();
    return () => {
      active = false;
    };
  }, [companyId, organizationId, isOrganizationActive, onAccessRevoked]);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (role === "viewer" || !question.trim() || !acknowledged) return;
    setSending(true);
    setError("");
    try {
      const data = (await responseData(
        await fetch(
          `/api/vc/api/v1/companies/${encodeURIComponent(companyId)}/chat?organizationId=${encodeURIComponent(organizationId)}`,
          {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "Idempotency-Key": `chat-${companyId}-${crypto.randomUUID()}`,
            },
            body: JSON.stringify({
              question: question.trim(),
              external_processing_acknowledged: acknowledged,
            }),
          },
        ),
      )) as { messages?: ChatMessage[] };
      if (!isOrganizationActive()) return;
      setMessages((current) => [...current, ...(data.messages ?? [])]);
      setQuestion("");
    } catch (reason) {
      if (!isOrganizationActive()) return;
      if (isOrganizationAccessRevoked(reason)) {
        onAccessRevoked();
        return;
      }
      setError(reason instanceof Error ? reason.message : "Could not send question. Your draft is still here.");
    } finally {
      if (isOrganizationActive()) setSending(false);
    }
  };

  return (
    <section className={styles.panel} aria-label="Grounded Investor Chat">
      <header className={styles.header}>
        <div>
          <span className="section-kicker">
            <Sparkles size={13} />
            Evidence-grounded Q&amp;A
          </span>
          <h4>
            <MessageSquareText size={14} style={{ verticalAlign: "middle", marginRight: 6 }} />
            Investor Chat <span>({messages.length})</span>
          </h4>
        </div>
        <small>Shared with this organization · never gives yes/no verdicts</small>
      </header>

      {loading ? (
        <p className={styles.empty} role="status">Loading conversation…</p>
      ) : messages.length === 0 ? (
        <p className={styles.empty}>
          Ask a question about {companyName}&apos;s stored claims, evidence excerpts, or open risks. Answers cite only persisted evidence.
        </p>
      ) : (
        <div className={styles.thread} role="log" aria-live="polite">
          {messages.map((msg) => (
            <article key={msg.message_id} className={`${styles.message} ${msg.role === "user" ? styles.messageUser : ""}`}>
              <div className={styles.meta}>
                <strong>
                  {msg.role === "user"
                    ? (msg.author_user_id?.replace(/^user:/, "") || "Team member")
                    : `VC Brain · ${msg.provider_status === "available" ? "Grounded" : "Fallback"}`}
                </strong>
                <span>{dateLabel(msg.created_at)}</span>
              </div>
              <p className={styles.body}>{msg.content}</p>
              {msg.reasoning_steps.length > 0 && (
                <details className={styles.steps}>
                  <summary>Show reasoning steps ({msg.reasoning_steps.length})</summary>
                  <ol className={styles.stepList}>
                    {msg.reasoning_steps.map((step, idx) => (
                      <li key={`${msg.message_id}:step:${idx}`}>
                        <strong>{step.label}:</strong> {step.content}
                      </li>
                    ))}
                  </ol>
                </details>
              )}
              {msg.cited_evidence_ids.length > 0 && (
                <div className={styles.citations} aria-label="Cited stored evidence IDs">
                  {msg.cited_evidence_ids.map((eid) => (
                    <span key={eid} className={styles.citationPill}>Evidence {eid.slice(0, 8)}</span>
                  ))}
                </div>
              )}
            </article>
          ))}
        </div>
      )}

      {error && <p className="company-note-error" role="alert">{error}</p>}

      {role === "viewer" ? (
        <p className={styles.empty}>Viewer access · read-only conversation history.</p>
      ) : (
        <form className={styles.form} onSubmit={(event) => void submit(event)}>
          <label className="sr-only" htmlFor={`investor-chat-input-${companyId}`}>
            Ask a grounded question about {companyName}
          </label>
          <textarea
            id={`investor-chat-input-${companyId}`}
            rows={2}
            maxLength={1500}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder={`Ask about ${companyName}'s claims, risks, or evidence…`}
          />
          <label className={styles.disclosure}>
            <input
              type="checkbox"
              checked={acknowledged}
              onChange={(event) => setAcknowledged(event.target.checked)}
            />
            <span>I understand stored dossier excerpts and this question may be sent to the configured AI provider.</span>
          </label>
          <div className={styles.controls}>
            <small>{question.length}/1,500</small>
            <button
              type="submit"
              className="secondary-button"
              disabled={sending || !question.trim() || !acknowledged}
            >
              <Send size={13} />
              {sending ? "Reasoning…" : "Ask Investor Chat"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
