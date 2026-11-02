# Nối — SC2026 interactive UI concept

A fresh, standalone Vietnamese interface for the M1 Harness Agent Call Center workflow. Open `index.html` directly in a modern browser, or run from the repository root:

```powershell
python -m http.server 4174 --bind 127.0.0.1 --directory frontend/mock_ui
```

Visit http://127.0.0.1:4174. No build or package installation is needed. Google Fonts is optional; system fonts work offline.

## Design contract

The screen's job is to help a supervisor follow one customer conversation without losing context. The primary action is continuing the conversation. Ink-green navigation, warm paper, vermilion actions, sage memory surfaces, Vietnamese sans-serif typography, and editorial italic headings form the new visual direction. No previous design elements are required.

Desktop: inbox, conversation, and Call Brief/memory remain side by side. Tablet: memory moves below the conversation. Mobile: bottom navigation and a horizontal conversation picker give the chat the full available width. Native dialogs handle focus trapping and Escape; controls expose accessible names, selected states, and visible focus. Motion respects reduced-motion preferences.

## Try it

- Select Minh Anh for a returning-customer conversation. Use the suggested action to check the fixed product fixture, then review and confirm a mock order.
- Select Quang Huy to schedule a callback from two fixed, available fixture slots.
- Select Số dùng chung: Call Brief and memory stay locked. Confirm the demo name **Lan** to load the correct identity.
- Type a customer message. `Enter` sends; `Shift+Enter` inserts a newline. `/` focuses inbox search. Replies follow a small, explicitly simulated script, not an LLM.
- Upload an audio file up to 25 MB for local playback. Choose **Thử luồng với bản chép mẫu** to send a clearly labeled fixed transcript through the same demo chat flow. The uploaded file is not transcribed.
- End a session, then create a returning session through another channel to see memory carried forward. The result enum is constrained to completed mock actions or `tu_choi`.
- Open the memory timeline or type “xóa dữ liệu” to remove the customer's demo memory. Reload restores all fixtures.
- Explore Customers, Knowledge (product fixture and current/archived policy presentation), and Evaluation. Evaluation deliberately displays no invented scores.

## Boundaries

All names, identifiers, product prices, stock, callbacks, orders, and memory events are illustrative. Tool fixture labels carry `on=2026-10-15`; they are not real tool calls. No business facts should be copied into production. No backend, LLM, ASR, database, social channel, or telephony integration runs here. There is no persistent storage; data remains in the tab and resets on reload. Do not use real personal information. Google Fonts requests are the only external resources; audio and messages are not transmitted.

The production Next.js application and BTC `data/` are unchanged. The mock demonstrates M1 UX; it is not evidence that M1 acceptance, security, performance, or evaluation requirements pass.

## Files and checks

- `index.html`: semantic workspace shell and dialog.
- `styles.css`: visual language, layouts, and responsive states.
- `app.js`: fixtures and local interaction behavior.
- `check.cjs`: dependency-free checks for rendering, privacy, identity gating, session lifecycle, and fixture behavior. Run `node frontend/mock_ui/check.cjs`.
- `docs/ui-information-architecture.md`: screen map.
- `docs/ui-user-flows.md`: repeatable interaction checklist.
