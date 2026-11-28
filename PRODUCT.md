# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Two primary audiences, weighted equally:

- **Telesale agents mid-call.** Operators at a Vietnamese e-commerce call center handling 80–150 calls a day, often talking to a returning customer while reading the screen. Their job: recognize the customer, reload prior context, confirm continuity instead of re-asking, quote consistent prices and promotions, and record the next step.
- **SUDO CODE 2026 judges.** Graders watching a demo who must see, quickly and verifiably, that cross-session memory works and that the system measurably beats a no-memory baseline.

Secondary: customers chatting through the simulated channels in the customer portal (hotline, Zalo OA, guest web chat), and QA / team leads using the evaluation view.

## Product Purpose

Vectoriis is a harness agent for telesales that keeps customer context continuous across sessions and channels, evaluates itself, and improves without retraining models. It exists because stateless call-center systems lose context when a call ends: customers repeat themselves, prices conflict across channels, AI-to-human and shift handoffs drop what was learned, and call scripts never learn from outcomes.

Success: a returning customer is recognized and greeted with a continuity confirmation rather than a fresh interview; agents see a structured Call Brief instead of re-listening to recordings; and the evaluation shows by numbers that the system outperforms the no-memory baseline.

## Positioning

Memory with provenance. Every remembered fact traces back to the session and turn where the customer said it (`session_id`, `turn_number` on memory events), superseded facts keep their previous value, and stale or unverified items are flagged rather than asserted. The product claims only what it can cite.

## Operating Context

- Agents work live on calls and chats; attention is split between the customer's voice and the screen.
- Customers are identified by phone, Zalo ID or Facebook ID and unified into one profile across channels.
- Workspace areas: session inbox, conversation, context panel (Call Brief, customer memory timeline, orders, callbacks), customers, products, promotions, policies, evaluation, and the knowledge-gap loop.
- Backend: FastAPI + LangGraph agent with streaming turns (SSE); memory in Supabase PostgreSQL and Qdrant. Time-dependent data defaults to the date `2026-10-15`.
- Evaluation runs scenario test sets against the agent and compares to a no-memory baseline.

## Capabilities and Constraints

- Next.js frontend (see `frontend/AGENTS.md`: this Next.js version differs from common knowledge; read its bundled docs before coding). Tailwind v4, React 19.
- Bilingual UI via `frontend/src/lib/i18n` (`vi.ts`, `en.ts`).
- PII is masked in transcripts and customer directory (phone numbers redacted); privacy protections must not be weakened.
- API contracts, SSE streaming and the error shape `{"error": {"code", "message", "details"}}` are fixed by the backend.

## Brand Commitments

- Name: **Vectoriis**.
- Logo: headset around a violet-to-blue "V" plus the wordmark (`frontend/public/brand/`, light and dark variants). Tagline, kept in English in both locales: "Call Smarter. Serve Better."
- Vietnamese is the primary language; English is a full translation of it.

## Evidence on Hand

- Dataset is generated with LLM role-play and TTS (`data_gen/`, `data/`), as the competition brief permits. There are no real customers, no production deployment and no real business outcomes. Future work must not imply production usage, customer testimonials or real conversion results.
- Measured results come only from evaluation runs (`eval/`, `runs/`) and the API; any number shown must come from there.
- Competition brief: `SUDO CODE 2026 - Đề Bài Dự Án Cuối Kì.md`. Architecture: `docs/architecture.md`.
- Prior UI planning: `frontend/ui_refactor/` (creative direction, audit, redesign plan). Treated as reference, not confirmed product truth.

## Product Principles

1. **Continuity over re-asking.** Every surface should help the agent pick up where the last conversation stopped.
2. **Cite, don't claim.** Show where a fact came from; flag what is stale or unverified; never fabricate a number.
3. **Serve the live call and the demo at once.** Information must be readable at a glance by an agent mid-sentence and legible to a judge seeing it for the first time.
4. **Demo now, product later.** Build demo-grade today on foundations that would hold up in real deployment.
