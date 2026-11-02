# Nối — Repeatable UI checks

Start each independent flow with a page reload. These are prototype behavior checks, not BTC acceptance results.

1. **Workspace:** three conversations appear. Select each and verify name, channel, brief, and memory change together. Search a nonexistent name: an empty state appears. Clear search; filter Hotline/Zalo/FB and verify results.
2. **Shared contact:** select Số dùng chung. No candidate names or historical memory appear. Choose Xác nhận danh tính, enter a wrong name: an inline error appears. Enter Lan: the name and newly authorized context become visible.
3. **Product and order:** choose Minh Anh, use the suggested action. A quote explicitly labeled as a fixture appears with date `2026-10-15`. Use the next suggestion: the modal reads back product, variant, quantity, total and COD. Confirm to add a mock `order.create` event; no real order is submitted.
4. **Callback:** choose Quang Huy, open Hẹn gọi lại, choose a slot and confirm. The response repeats exactly that fixture slot. Memory gains the callback event.
5. **Handoff:** choose a verified active conversation, open Chuyển chuyên viên, choose a reason, write a brief and submit. The composer stops accepting input. The brief is masked; no actual transfer occurs.
6. **Lifecycle:** end an active session and select an available outcome. Text and audio input become disabled, and an episodic summary appears. Create a returning session: the channel changes, the new session is active, and memory survives without repeating the previous transcript.
7. **Deletion:** open Dấu nhớ, choose Xóa bộ nhớ demo and confirm. Brief and memory are empty for that customer, including returning sessions. Reload restores fixtures; this is not a server deletion.
8. **Audio:** upload a small test WAV/MP3; a local player and a “Chưa chạy ASR” label appear. Choose the sample transcript button: the fixed transcript enters the same chat flow. Wrong types and files over 25 MB are rejected. File contents are never uploaded or transcribed.
9. **Privacy/content:** type a fake phone/account number and HTML such as `<img src=x onerror=alert(1)>`. Long identifiers are masked and markup is displayed as text. Never test with real PII.
10. **Other screens:** open Customers and follow a conversation link. Open Knowledge and expand archived/current policy notes. Evaluation shows dashes, not manufactured scores or latency measurements.
11. **Accessibility/responsiveness:** Tab through controls, open dialogs and close with Escape, check focus returns. Check 320/768/1024/1440 pixel widths for page overflow and reachable actions. With reduced motion enabled, message transitions stop.

Automated local invariants: `node frontend/mock_ui/check.cjs`. Syntax: `node --check frontend/mock_ui/app.js`.
