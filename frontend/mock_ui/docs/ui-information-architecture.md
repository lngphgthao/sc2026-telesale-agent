# Nối — Information architecture

The interface opens directly into the agent workspace. Authentication and channel integrations belong to the production application and are not simulated as real login screens.

| Surface | Purpose | M1 link |
| --- | --- | --- |
| Conversation inbox | Search, channel filters, selected/empty/ended states | Hotline, Zalo OA, Facebook |
| Conversation | Customer messages, AI replies, sourced fixture answers, audio playback | Multi-turn agent and ASR input path |
| Call Brief | Confirmed needs, budget, preferences, freshness warning | Context before the greeting; no historical price |
| Memory timeline | Per-turn events, profile facts, episodic summaries | Working/profile/episodic memory |
| Identity dialog | Name confirmation, mismatch state, restricted context | Shared phone without cross-profile leakage |
| Task dialogs | Callback, handoff brief, order review, session outcome | Explicit confirmation and valid outcome enum |
| Customer directory | Verified profiles linked to their conversation | Return visits and channel continuity |
| Knowledge | Fixed product fixture and version-aware policy presentation | Tool-sourced facts and historical policy UX |
| Evaluation | Empty metric slots, acceptance thresholds | RQR/CCR/TSR/HR, p95 and local ASR requirements |

The desktop navigation rail becomes bottom navigation on mobile. Context is beside the chat on wide desktops and below it on smaller screens. The mobile inbox becomes a horizontal picker. Every task is local, reversible demo state; reload resets fixtures.
