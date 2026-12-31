# SRE Incident Runbook: High Evaluation Pipeline & API Latency (`VCBrainHighLatency`)

**Alert Name:** `VCBrainHighLatency`
**Severity:** High (`P2`)
**SLA Target:** Cached/DB Reads $P95 < 150\text{ms}$, Full 8-Stage Evaluation Pipeline $< 45\text{s}$

---

## 1. Initial Triage (0–5 Minutes)
1. **Separate Read Endpoints from Pipeline Mutations**:
   - Check latency on `GET /founders`, `GET /founders/{id}/memo`, and `GET /signals/inbox` (backed by SQLite WAL reads).
   - Check latency on `POST /evaluate`, `POST /submit/pitch`, `POST /submit/upload`, and `POST /signals/scan` (backed by external LLM and Tavily calls).
2. **Identify Degraded Upstream Dependency**:
   - **OpenAI API (`OPENAI_API_KEY`)**: Check rate limits (HTTP 429) or slow completions on the model in `OPENAI_MODEL` (default `gpt-6-luna`) across the 5 axis agents and `adversarial_agent`.
   - **Tavily Search API (`TAVILY_API_KEY`)**: Check timeout rates on live web evidence queries (`max_results=5`).
   - **Build Evidence Outbound Checks (`agents/build_evidence_agent.py`)**: Check GitHub API rate limits (`GITHUB_TOKEN`) or slow founder demo URLs (bounded by `REQUEST_TIMEOUT = 8s`).

---

## 2. Mitigation Procedures
### Scenario A: OpenAI or Tavily Rate-Limiting / Outage
- **Cause**: Burst submissions (`POST /submit/upload` or `POST /signals/scan`) exhausting external API quotas.
- **Action**:
  1. Ensure `GITHUB_TOKEN` is set in `.env` so GitHub API requests use the 5,000 req/hr authenticated quota instead of 60 req/hr anonymous quota.
  2. Reduce `max_results_per_source` on `POST /signals/scan` requests.
  3. Recall that `call_llm_json()` and `tavily_search()` degrade gracefully without crashing the worker if upstream APIs time out.

### Scenario B: Large PDF Pitch Deck Uploads
- **Cause**: Multi-megabyte PDF uploads during `POST /submit/upload`.
- **Action**:
  1. Verify `MAX_UPLOAD_BYTES` (15 MB), `MAX_PDF_PAGES` (50 pages), and `MAX_PITCH_CHARS` (50,000 chars) limits are active in `api/routes.py` and `agents/sourcing_agent.py`.
  2. Confirm `submit_pitch_upload` executes `extract_pitch_text` and `run_pipeline` via FastAPI `run_in_threadpool` so the async event loop remains responsive for read traffic.
