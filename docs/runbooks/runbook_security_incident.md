# SRE Incident Runbook: Security Incident & Prompt Injection Defense (`VCBrainSecurityIncident`)

**Alert Name:** `VCBrainSecurityIncident`  
**Severity:** Critical (`P1`)  

---

## 1. Initial Triage
1. **Authentication & Service Boundary (`app-auth.ts` & `api/main.py`)**:
   - Verify `VC_BRAIN_ALLOW_GUEST` is not set to `true` in production deployments.
   - Verify `VC_BRAIN_SERVICE_TOKEN` is configured on both the FastAPI backend and Next.js/Streamlit frontends so mutating routes (`POST`, `PUT`, `PATCH`, `DELETE`) reject unauthenticated callers with HTTP `401`.
2. **SSRF & Outbound URL Checks (`agents/build_evidence_agent.py` & `api/routes.py`)**:
   - Inspect logs for rejected `claimed_demo_url` or `source_url` payloads targeting non-HTTP schemes (`javascript:`, `file:`, `data:`) or private/loopback IP ranges (`127.0.0.0/8`, `169.254.169.254`, RFC1918).
3. **Indirect Prompt Injection (`agents/base.py`)**:
   - Inspect `founder_evaluations` records for suspicious overrides where `trust_score` or axis scores diverge sharply from `trust_claims` verification statuses.
   - Confirm `UNTRUSTED_DATA_NOTICE` and `<untrusted_founder_input>` / `<untrusted_web_evidence>` delimiters via `sanitize_untrusted_text()` are intact across all LLM agents.

---

## 2. Response Actions
1. **Rotate Shared & OAuth Secrets**:
   - Rotate `VC_BRAIN_SERVICE_TOKEN`, `GOOGLE_AUTH_SECRET`, `GOOGLE_CLIENT_SECRET`, `GEMINI_API_KEY`, `OPENAI_API_KEY`, and `TAVILY_API_KEY`.
2. **Tighten Partner Access Control**:
   - Restrict `GOOGLE_ALLOWED_EMAILS` and `GOOGLE_WORKSPACE_DOMAIN` in the Next.js environment and restart the frontend deployment.
3. **Quarantine Malicious Submissions**:
   - Remove or re-evaluate tampered records in `founder_evaluations` and `proactive_signals` and verify HTML escaping in Streamlit (`ui/dashboard.py`) and URL sanitization in Next.js (`frontend/app/vc-workspace.tsx`).
