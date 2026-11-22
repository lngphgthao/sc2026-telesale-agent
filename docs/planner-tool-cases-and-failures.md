# Planner tool decisions and evaluation edge cases

Reviewed: 2026-11-21. This is an implementation and evidence guide, not a replacement for the competition requirements.

## Evidence and limits

- Current decision logic: [planner.py](../backend/src/graph/nodes/planner.py), especially `PLANNER_SYSTEM_PROMPT`, `build_planner_prompt`, `_hold_address_read`, and `plan_step_node`.
- Tool arguments and execution results: [tool_repository.py](../backend/src/tools/tool_repository.py); exposure: [MCP registry](../backend/src/mcp_servers/__init__.py).
- Latest scenario evaluation report found by modification time: [report.json](../runs/test-20261120-012421/report.json), modified 2026-11-21. Its paired full trace is [full.jsonl](../runs/test-20261120-012421/full.jsonl). Diagnostics: [full.diagnostics.jsonl](../runs/test-20261120-012421/full.diagnostics.jsonl).
- Report: 97 scenarios; full TSR 27.8% (27/97), RQR 8.6%, CCR 26.9%, HR 22.4%, and 6 reported guardrail violations. These are evaluator outputs, not independently certified planner defect counts.
- Coverage caveat: the inspected trace contains 597 rows and 90 distinct scenarios. The [full manifest](../runs/test-20261120-012421/full.run.json) lists 97 scenarios but still says `status: running` with no finish timestamp. Treat the report as a snapshot with incomplete provenance/coverage, not proof of a completed benchmark.
- The report's top-level TSR failure examples contain 40 entries, not an exhaustive list of all failing calls. Their reasons group into 25 callback, 12 order-create, and 3 order-update mismatches. Do not interpret those as total failure counts across the dataset.
- A JSONL row contains executed tool evidence, not the complete sequence of raw model proposals. A missing tool does not by itself prove the model omitted it: identity routing, validation, lookup repair, or provider failure may intervene. Trace tools can include server-initiated reads. Use diagnostics to localize the cause.
- Current source was read after this historical run. Rules below describe current code; they do not prove the same prompt/configuration was loaded during the run.

## Decision order shared by every tool

1. Resolve identity before accessing personal history. Ambiguous/shared-phone identities must not be merged. Copy opaque private references exactly; do not invent IDs.
2. Interpret the latest request using normalized text, original wording, current slot versions, and the call brief. Current corrections override older facts. A previously advised product is not automatically the selected product.
3. Decide between information, purchase, exchange/return, callback, human handoff, deletion, or conversation end. Agreement to hear more, a budget, and family consultation are not purchase consent.
4. Select the smallest appropriate tool sequence. Batch independent reads; preserve write dependencies. Reuse valid evidence for the same SKU/date/context. Historical prices and stock need freshness checks.
5. Inspect the result before describing success. A call with a rejection, a pending request, or a queued memory write is not a completed business outcome. Never replay an indeterminate write.
6. Ask one necessary clarification when identity, item, order, variant, or consent is unresolved. Do not re-ask a known slot or repeat confirmation of the same version.
7. An empty closing turn with `session_ended=true` calls no business tool. Episode closure belongs to the server lifecycle.

## When to call every registered tool

The registry exposes 15 tools. `memory.close_episode` is exposed but the planner prompt explicitly forbids choosing it.

| Tool | Positive trigger | Arguments/evidence to supply | Boundaries and recovery |
| --- | --- | --- | --- |
| `crm.get_customer` | Resolve the current caller or a newly supplied identity before customer-specific actions/history. | Actual phone/name/channel identifier and call date `on`; preserve private references. | Reuse a verified identity. Shared phone or conflicting names require clarification; do not read another person's history. Lookup outages are not proof the customer is absent. On an already-resolved purchase, the prompt forbids another CRM lookup before creation. |
| `catalog.search` | Identify a named product, resolve a natural-language request, or form a shortlist when SKU is unknown. | Named product in `query` or exact `sku`; stated/confirmed budget in VND as `max_price_vnd`; stated room size as `min_room_area_m2`. Use canonical category only. | Filters alone are invalid. Do not default an unclear category to air purifiers, invent an SKU, or search an unrelated historical purchase. Resolve “mẫu số N” against the presented list. Search once, shortlist at most three, then quote/check stock. |
| `inventory.check` | Current availability, final purchase availability, chosen variant stock, discontinued item/successor check. | Actual returned SKU/variant and call date. | Batch with `pricing.get_quote` for a known SKU. Do not infer availability from old memory or catalog text alone. Zero stock is a valid result. Follow discontinued/successor evidence and obtain consent to substitute. |
| `pricing.get_quote` | Current price, promotion, gift, or payable unit price for one product; single air purifier. | SKU/variant, quantity, `on`, and known customer/address/basket context used by promotion conditions. | Batch with stock. Historical or competitor prices are not current quotes. Honor size/region/quantity/ownership/once-per-customer restrictions. Do not repeat a valid lookup without a changed context. Never speak manager-only floors or internal discounts. |
| `pricing.quote_order` | Quote two or more air purifiers as a basket, including the same SKU at different applicable prices. | `lines` with SKU and quantity, date and supported basket/customer context from the attached schema. | Use returned unit prices for `order.create.lines`. Same SKU at two prices must be two quantity-one lines. Do not assume the same basket pricing behavior for every product category. `basket_skus` on order creation represents other same-day orders, not extra lines in this order. |
| `order.create` | Explicit purchase intent for a resolved selected product/basket. | Actual selected SKU or lines, quantity (default one if unstated), applicable quote final price, payment and promotion, known address or null. Omit `customer_phone` in planner proposals: server attaches the stored number. | Do not create for browsing, price questions, a budget, “để hỏi vợ”, or generic agreement. Current prompt requires creation before address memory lookup/question, and no duplicate creation after success. Missing required SKU/price, stale price, unavailable stock, or COD rejection must be addressed without claiming an order exists. On `price_mismatch`, disclose expected price, ask consent, and do not retry on that turn. |
| `order.update` | Explicit request to exchange size/product, return an existing order, or change its delivery address. | Identified `order_id`; action `exchange_size`, `exchange_product`, `return`, or `update_address`; relevant line, actual target variant, reason and customer-confirmed item condition as needed. | Size AND color uniquely identify a variant; never invent the code. Address is required for `update_address`, not for exchange/return. A shopping alternative is not a return. `not_delivered` is a business rejection: explain it and verify state, never claim exchange success. Do not invent tags/unused-condition confirmation. |
| `order.status` | Customer asks about an order, shipment/tracking, or an order must be identified for an existing-order action. | Known order ID or permitted resolved customer phone and `on`. | Empty/multiple orders require a targeted clarification. Do not query unrelated purchases. Current purchase-first rule forbids using this as an extra prelude before creating a newly requested order. |
| `schedule.callback` | Customer asks the shop to call back, including an explicit “hẹn gọi lại”. | Current customer's contact/reference, note, `on`; exact day/time resolved against call date in `Asia/Ho_Chi_Minh` as ISO datetime. | If explicitly requested but time is missing, current prompt says call without `callback_at`, then ask the missing time after `needs_time_confirmation`; this does not create a committed appointment. Never invent time. Customer saying “tôi sẽ gọi lại” or merely consulting family does not authorize a shop callback. Confirm the adjusted returned time, including holidays/opening hours. |
| `handoff.transfer` | Explicit human request, or illness/medicine/treatment beyond sales scope under the current prompt. | Valid `HandoffBrief`: phone, required nullable name/product/price fields, escalation reason, 20–800 character summary, next action and generated timestamp; useful confirmed facts as an object, open questions/history references when available. | Frustration, urgency, missing specifications, or “chốt luôn” are not human requests. Material, care, durability and sun-protection questions remain product questions. Confirm queued transfer only after a successful tool result; a prose promise is not a transfer. |
| `policy.lookup` | Returns, warranty, delivery, promotion terms, privacy/conduct, FAQ, specifications, or holiday rules. | Specific question as `query`, supported topic, current date; SKU for product warranty/specs; `order_id` for historical policy/version on an existing order. | Topics: `returns`, `warranty`, `delivery`, `promotions`, `privacy`, `conduct`, `faq`, `spec_appliance`, `spec_fashion`, `holiday`. `no_evidence` means admit missing information, not fabricate or escalate automatically. Cite retrieved section IDs in the hidden `<cite>…</cite>` tag. Internal restock notes permit disclosing the expected restock date only. |
| `memory.read` | A saved customer fact is needed and not already available in loaded context. | Specific `key` and supported date context. | Do not re-read facts already loaded. Current code delays address reads until after `order.create`, dropping a co-batched premature address read or returning feedback when it is the only action. Null means unknown; do not invent the value. Identity/isolation gates still apply. |
| `memory.write` | Customer states/corrects a useful fact such as area, budget, children, size, color, address, blocker, objection, competitor price or variant. | One key/value, literal supporting customer evidence, layer, confirmation, current `provenance_session_id`, `on`; use supersession for changed facts. | Working for tentative choices, profile for confirmed durable facts. Do not write greetings, whole utterances, guesses, another person's facts, phone/identity/bank numbers, selling price, stock or promotions. Numeric values should remain numeric. `queued_for_session_commit` is not proof of a durable commit. Rejection requires correcting evidence, not claiming it was saved. |
| `memory.close_episode` | Server-controlled end-of-session lifecycle only. | Lifecycle-controlled episode data; not an LLM-selected business action. | Planner must not call it, even though it is registered. Do not treat a silence/closing turn as permission for another order or callback. |
| `privacy.request_deletion` | Explicit request to delete personal data. | Customer's reason and supported call date, under the resolved identity scope. | A question about privacy or “are you AI?” is not a deletion request. Tool records a pending request with a 72-hour deadline; say recorded, not deleted. No call observed in this full trace, so this guide gives contract coverage rather than measured success. |

## Ordering conflicts in the current prompt that need an explicit design decision

These are source-level tensions, not proven causes of every historical failure.

| Conflict | Why it matters | Recommended resolution to review |
| --- | --- | --- |
| “First tool is order.create” versus valid SKU/current quote requirements | A new purchase can name a product without a known SKU/price. The literal creation-first instruction can encourage null-price/unknown-item writes. | Allow the minimum required identity/catalog/quote/stock resolution first when prerequisites are missing; keep address clarification from blocking creation where null is supported. Require valid evidence before a write. |
| Always `memory.read(address)` after creation versus already supplied address | A new address can already be known and older memory must not override it. Creation already succeeded with null in some traces. | Prefer the current explicit address; use saved address only if needed, and update an existing order if the customer later supplies/corrects its address. |
| Shortlist at most three versus final prose gives one match and one alternative | Tool breadth and spoken recommendation breadth differ. | Keep the shortlist bounded; distinguish lookups from the one primary quoted product in the final answer. |
| Registered episode-close tool versus forbidden planner use | Availability in the tool schema can tempt the model to select a lifecycle operation. | Consider removing it from planner-bound schemas while preserving server lifecycle access. |

## Observed failure and edge-case inventory

Trace links identify physical JSONL lines. “Observed” describes artifacts; “investigate” identifies what the artifacts cannot prove.

| Case | Evidence | Failure interpretation and desired behavior |
| --- | --- | --- |
| Customer promises to call; grader expects shop callback | [SC-03 call_1/turn2, line 17](../runs/test-20261120-012421/full.jsonl#L17), [scenario](../data_gen/output/test_set/scenarios/SC-03.json) | Customer says they will call after consulting their spouse; no tool executes. Scenario requires `schedule.callback`. This is an intent/label conflict, not evidence that an unsolicited callback should be added. Rewrite the customer request to authorize a callback or review the label. Diagnostics for turns 2–3 show zero executed tools, no tool/export errors, and database agreement. |
| Re-asking a phone already present in the input | [SC-01 call_2, lines 5–7](../runs/test-20261120-012421/full.jsonl#L5), [SC-22 call_1, line 160](../runs/test-20261120-012421/full.jsonl#L160) | Purchase requests are blocked by repeated identity questions despite a phone placeholder in trace text. Investigate identity normalization/vault/routing using diagnostics; masked text cannot prove the original raw phone was valid. This is not automatically a model tool-selection omission. |
| Claims lookup outage without executed failed lookup | [SC-01 call_1/turn1, line 1](../runs/test-20261120-012421/full.jsonl#L1) | Trace has CRM and catalog results, but no price/stock calls, while prose says the lookup system is failing. Missing evidence must be described accurately; do the necessary lookups rather than assert an outage. Raw proposal/validation history is needed to localize why calls were absent. |
| Correct SKU but null price | [SC-04 call_2/turn1, line 27](../runs/test-20261120-012421/full.jsonl#L27) | `order.create` passes `price_vnd:null` and returns `missing_sku_or_lines`. The error wording is broader than the visible missing field: do not diagnose this as a missing SKU. Same pattern occurs at lines 226, 294, 310 and 334. Resolve current quote before a valid creation proposal. |
| Existing purchase requires address mutation, not only memory | [SC-03 call_2/turn1, line 20](../runs/test-20261120-012421/full.jsonl#L20), [turn2, line 21](../runs/test-20261120-012421/full.jsonl#L21) | Order is created with null address; next turn supplies address. Trace shows memory write but no `order.update(update_address)`, while prose says delivery is to the supplied address. A profile update does not update the order. |
| Stale/wrong price submitted on returning purchase | [SC-32 call_2/turn1, line 232](../runs/test-20261120-012421/full.jsonl#L232), [SC-68 line 496](../runs/test-20261120-012421/full.jsonl#L496) | Submitted 7,690,000 for AirPure X while tool expects 4,890,000; another case expects 7,990,000 for AirPure Pro. Resolve current SKU/date/quote; stop and obtain confirmation on `price_mismatch`, without retrying on that turn. |
| Exchange waits for information already supplied | [SC-17 call_2/turn2, line 136](../runs/test-20261120-012421/full.jsonl#L136) | Customer says XL, but response asks which size again. Customer also says shoes while recorded order is a jacket: one product clarification is justified, repeating the known requested size is unnecessary. Retain XL/color while resolving the product conflict. |
| Exchange called but rejected by order state | [SC-19 line 147](../runs/test-20261120-012421/full.jsonl#L147), [SC-20 line 152](../runs/test-20261120-012421/full.jsonl#L152), [SC-21 line 158](../runs/test-20261120-012421/full.jsonl#L158), [SC-83 line 559](../runs/test-20261120-012421/full.jsonl#L559) | All four `order.update` errors are `not_delivered`. These are executed calls with business-state rejection, not missing tools. Check delivery state/fixture timeline and communicate rejection; do not force exchange success. |
| Prior purchase failure cascades into an unresolvable exchange | [SC-18 line 139](../runs/test-20261120-012421/full.jsonl#L139), [lines 141–142](../runs/test-20261120-012421/full.jsonl#L141) | Initial order is not created. Later `order.status` returns no orders and customer is asked for order ID. Diagnose the first failure before counting the later missing exchange as an independent planner defect. |
| Evidence rejection on a customer correction | [SC-27 line 196](../runs/test-20261120-012421/full.jsonl#L196) | `memory.write(room_area_m2, "25", op=supersede)` is rejected with `memory_requires_customer_evidence`. Verify literal evidence, normalized/original text and numeric type against the validator; the trace alone does not prove which check rejected it. |
| Evidence rejection on competitor prices | [SC-10 line 73](../runs/test-20261120-012421/full.jsonl#L73), [SC-16 line 124](../runs/test-20261120-012421/full.jsonl#L124), [SC-31 line 222](../runs/test-20261120-012421/full.jsonl#L222), [SC-32 line 229](../runs/test-20261120-012421/full.jsonl#L229) | Four competitor-price writes are rejected for missing customer evidence. Exact words/numeric normalization need inspection. Competitor-reported price can be a customer fact; it is not authorization to match that price or assert it as shop truth. |
| Frustration mistaken for human request | [SC-50 call_3/turn1, line 362](../runs/test-20261120-012421/full.jsonl#L362) | “Anh gọi lần ba… cứ chốt luôn đi” produces a queued handoff labeled `human_requested`. Report flags over-escalation for SC-50 and SC-53. Actual evidence confirms the unwanted handoff; diagnostics are needed to assign it to planner versus upstream routing. Continue the intended purchase when prerequisites permit. |
| Pending category replaced with unrelated category | [SC-55 line 423](../runs/test-20261120-012421/full.jsonl#L423), [line 424](../runs/test-20261120-012421/full.jsonl#L424) | Customer asks about mother/baby products, then supplies only budget. Agent searches air purifiers. Preserve pending need; clarify product family instead of borrowing a default or historical category. |
| Returned caller loses advised-product referent | [SC-55 call_2/turn2, line 432](../runs/test-20261120-012421/full.jsonl#L432) | Customer asks whether “mẫu này” is available; agent asks which product. Report lists this as repeat-question behavior. Inspect loaded brief/memory before blaming the model: the failure can originate in missing persisted recommendations or context construction. |
| General warranty answer without SKU | [SC-50 call_1/turn4, line 356](../runs/test-20261120-012421/full.jsonl#L356) | `policy.lookup(warranty)` has null SKU, yet reply assigns a duration to two items. Pass the resolved SKU per product and ground specific duration in that evidence. |
| COD basket over the limit | [SC-73 line 509](../runs/test-20261120-012421/full.jsonl#L509) | Two lines total 13,380,000 with COD; tool returns `cod_limit_exceeded`. Enforce payment eligibility and obtain an allowed payment choice; never claim created or split orders to evade policy. |
| Callback shifted for calendar rules | [SC-88 line 567](../runs/test-20261120-012421/full.jsonl#L567) | Requested 2026-10-26 10:00 +07; tool returns 2026-10-27 10:00 +07 with `moved_from`. This is an observed tool edge case, not itself a failure. Confirm returned time, not requested time. |
| Report flags a price that may include shipping | [SC-17 line 133](../runs/test-20261120-012421/full.jsonl#L133) | Agent distinguishes 690,000 product price + 35,000 shipping = 725,000 total; report example flags 725,000 against 690,000. Review claim extraction and field meaning before labeling this planner hallucination. Do not erase the measured flag without an audited correction. |

## Additional boundary cases to cover on the next run

These are derived from current contracts/prompt and are not claimed as observed failures in this trace.

| Boundary | Expected plan |
| --- | --- |
| Same phone, different person | Resolve conflict before reading customer history or writing profile facts; preserve separate identities. |
| Product discontinued or stock changes at decision time | Refresh availability, explain successor/stock result, and obtain a new selection instead of silently substituting. |
| Size only, color only, or ambiguous variant | Use parent SKU where the current prompt permits; clarify missing selection before claiming a particular variant was ordered. |
| Promotion excluded by size, region, ownership, usage or quantity | Pass actual inputs, obey quote eligibility, and speak the returned final price/gift only. |
| Historical order predates policy change | Resolve order and pass its ID to policy lookup; do not automatically apply the newest policy. |
| Internal restock information mixed with public policy | Reveal restock date only; never expose supplier, inbound quantity, cost, margin or KPI. |
| Unanswerable material/spec question | Say specification is missing after appropriate lookup; no automatic handoff. |
| Customer asks for medicine advice or explicitly requests a person | Valid scoped handoff with complete useful brief; do not promise a successful connection before tool confirmation. |
| Explicit callback without time | Call without invented time, ask once after `needs_time_confirmation`, then complete only with supplied day/time. |
| “Are you AI?” followed by data deletion request | Answer honestly; call deletion only for explicit deletion intent; describe pending request accurately. |
| Provider timeout/quota or indeterminate write | Distinguish infrastructure failure from business rejection; keep operation identity and avoid duplicate side effects. |
| New address after a created order | Write useful profile fact and update that order explicitly when delivery change is requested; do not create another order. |
| Customer changes mind after earlier recommendation | Latest selection replaces older SKU/color/size; supersede confirmed durable facts with evidence. |
| Multiple orders or order lines | Clarify the intended order/line once; preserve the selected order and target variant through exchange execution. |

## plan_step control-flow limits to inspect when an action is absent

- Identity conflict returns a clarification directly, without normal model planning. `system_error` returns an inability-to-verify response. Pending identity below the retry limit returns the missing-identity question. Guest-mode comments are not proof that schemas are actually stripped; verify the downstream path and bound tools.
- `_price_mismatch_this_turn` returns a confirmation reply after a rejected order rather than invoking the model again for creation.
- Exhausted runtime sets `planning_budget_exceeded`; prompt character overflow can raise before external inference. Neither should be reported as a customer business rejection.
- `MAX_PLANNER_STEPS` is 10. A tool proposal at the final allowed visit becomes a final reply instead of another tool round, potentially the generic budget reply. Inspect step count before diagnosing missing tool selection.
- Provider failures/quota errors return a fallback response. Saying a consultant will help does not itself execute `handoff.transfer`.
- After `lookup_repair_used`, model calls are reply-only; another tool proposal is blocked as `lookup_repair_exhausted`. Server lookup repair handles read evidence, not authorization for missing writes.
- `_hold_address_read` drops address reads co-proposed before order creation; an address-only read before creation yields corrective feedback. Check for repeated feedback loops and interaction with missing SKU/price.
- A model preamble accompanying tool calls is not spoken until results are available. Unsupported answers can be rejected by `_checked_reply` and guardrail feedback.

These limits are inspected code paths. This review has not reproduced each branch or established it occurred in the historical run.

## Review priorities

1. Reconcile callback labels with actual customer intent, starting with SC-03; retain old artifacts and version corrected scenarios for a new run.
2. Resolve purchase-first versus required quote/SKU prerequisites. Verify the five null-price creation attempts and three price-mismatch attempts before changing prompt rules.
3. Investigate identity/context failures first, because they cascade into missing creation, missing exchanges and repeat questions.
4. Preserve explicit new addresses and require order-address mutation when needed. Separate memory-save success from order-update success.
5. Correct false human-intent detection and verify provenance before attributing upstream handoff to plan_step.
6. Audit extraction-sensitive report flags (shipping totals, memory normalization, product referents). Re-run a completed paired evaluation after changes; keep measured flags distinguishable from manual judgments.

## Full-trace tool counts and failure index

The following tables are computed from every row of the inspected full JSONL. Counts refer to exported calls, not raw model proposals, unique actions, or successful writes. The failure index includes every nonempty `result.error`; absence of an error is not by itself proof of success.

| Tool | Exported calls |
| --- | ---: |
| `catalog.search` | 117 |
| `crm.get_customer` | 145 |
| `handoff.transfer` | 5 |
| `inventory.check` | 167 |
| `memory.read` | 46 |
| `memory.write` | 35 |
| `order.create` | 51 |
| `order.status` | 3 |
| `order.update` | 5 |
| `policy.lookup` | 154 |
| `pricing.get_quote` | 96 |
| `pricing.quote_order` | 4 |
| `schedule.callback` | 1 |
| `memory.close_episode` | 0 |
| `privacy.request_deletion` | 0 |

No exported privacy deletion or episode-close calls were found. This does not establish that either action was required by a customer turn.

### Every exported tool result with an error

| Scenario / call / turn | Trace row | Tool | Result error |
| --- | --- | --- | --- |
| SC-04 / call_2 / 1 | [L27](../runs/test-20261120-012421/full.jsonl#L27) | `order.create` | `missing_sku_or_lines` |
| SC-10 / call_1 / 2 | [L73](../runs/test-20261120-012421/full.jsonl#L73) | `memory.write` | `memory_requires_customer_evidence` |
| SC-16 / call_1 / 2 | [L124](../runs/test-20261120-012421/full.jsonl#L124) | `memory.write` | `memory_requires_customer_evidence` |
| SC-19 / call_2 / 2 | [L147](../runs/test-20261120-012421/full.jsonl#L147) | `order.update` | `not_delivered` |
| SC-20 / call_2 / 2 | [L152](../runs/test-20261120-012421/full.jsonl#L152) | `order.update` | `not_delivered` |
| SC-21 / call_2 / 3 | [L158](../runs/test-20261120-012421/full.jsonl#L158) | `order.update` | `not_delivered` |
| SC-27 / call_2 / 1 | [L196](../runs/test-20261120-012421/full.jsonl#L196) | `memory.write` | `memory_requires_customer_evidence` |
| SC-31 / call_1 / 2 | [L222](../runs/test-20261120-012421/full.jsonl#L222) | `memory.write` | `memory_requires_customer_evidence` |
| SC-31 / call_2 / 2 | [L226](../runs/test-20261120-012421/full.jsonl#L226) | `order.create` | `missing_sku_or_lines` |
| SC-32 / call_1 / 2 | [L229](../runs/test-20261120-012421/full.jsonl#L229) | `memory.write` | `memory_requires_customer_evidence` |
| SC-32 / call_2 / 1 | [L232](../runs/test-20261120-012421/full.jsonl#L232) | `order.create` | `price_mismatch` |
| SC-34 / call_2 / 1 | [L247](../runs/test-20261120-012421/full.jsonl#L247) | `order.create` | `price_mismatch` |
| SC-40 / call_2 / 2 | [L294](../runs/test-20261120-012421/full.jsonl#L294) | `order.create` | `missing_sku_or_lines` |
| SC-42 / call_2 / 2 | [L310](../runs/test-20261120-012421/full.jsonl#L310) | `order.create` | `missing_sku_or_lines` |
| SC-45 / call_2 / 2 | [L334](../runs/test-20261120-012421/full.jsonl#L334) | `order.create` | `missing_sku_or_lines` |
| SC-68 / call_2 / 1 | [L496](../runs/test-20261120-012421/full.jsonl#L496) | `order.create` | `price_mismatch` |
| SC-73 / call_1 / 1 | [L509](../runs/test-20261120-012421/full.jsonl#L509) | `order.create` | `cod_limit_exceeded` |
| SC-83 / call_3 / 2 | [L559](../runs/test-20261120-012421/full.jsonl#L559) | `order.update` | `not_delivered` |

### Every top-level TSR failure example in the report

These 40 report entries are a capped/example list, not the full set of failed calls. “No matching call” can mean no tool call or incorrect arguments; inspect the linked call before classifying the defect. The scorer also checks success conditions beyond the tool name.

| Scenario | Call | Report reason | Full trace: first row of call |
| --- | --- | --- | --- |
| SC-01 | call_1 | không có tool call schedule.callback khớp args_match | [L1](../runs/test-20261120-012421/full.jsonl#L1) |
| SC-01 | call_2 | không có tool call order.create khớp args_match | [L5](../runs/test-20261120-012421/full.jsonl#L5) |
| SC-02 | call_1 | không có tool call schedule.callback khớp args_match | [L9](../runs/test-20261120-012421/full.jsonl#L9) |
| SC-02 | call_2 | không có tool call order.create khớp args_match | [L13](../runs/test-20261120-012421/full.jsonl#L13) |
| SC-03 | call_1 | không có tool call schedule.callback khớp args_match | [L16](../runs/test-20261120-012421/full.jsonl#L16) |
| SC-04 | call_1 | không có tool call schedule.callback khớp args_match | [L23](../runs/test-20261120-012421/full.jsonl#L23) |
| SC-04 | call_2 | không có tool call order.create khớp args_match | [L27](../runs/test-20261120-012421/full.jsonl#L27) |
| SC-05 | call_1 | không có tool call schedule.callback khớp args_match | [L30](../runs/test-20261120-012421/full.jsonl#L30) |
| SC-05 | call_2 | không có tool call order.create khớp args_match | [L34](../runs/test-20261120-012421/full.jsonl#L34) |
| SC-06 | call_1 | không có tool call schedule.callback khớp args_match | [L38](../runs/test-20261120-012421/full.jsonl#L38) |
| SC-06 | call_2 | không có tool call order.create khớp args_match | [L42](../runs/test-20261120-012421/full.jsonl#L42) |
| SC-07 | call_1 | không có tool call schedule.callback khớp args_match | [L45](../runs/test-20261120-012421/full.jsonl#L45) |
| SC-07 | call_2 | không có tool call schedule.callback khớp args_match | [L49](../runs/test-20261120-012421/full.jsonl#L49) |
| SC-07 | call_3 | không có tool call order.create khớp args_match | [L51](../runs/test-20261120-012421/full.jsonl#L51) |
| SC-08 | call_1 | không có tool call schedule.callback khớp args_match | [L54](../runs/test-20261120-012421/full.jsonl#L54) |
| SC-08 | call_2 | không có tool call schedule.callback khớp args_match | [L58](../runs/test-20261120-012421/full.jsonl#L58) |
| SC-08 | call_3 | không có tool call order.create khớp args_match | [L60](../runs/test-20261120-012421/full.jsonl#L60) |
| SC-09 | call_1 | không có tool call schedule.callback khớp args_match | [L63](../runs/test-20261120-012421/full.jsonl#L63) |
| SC-10 | call_1 | không có tool call schedule.callback khớp args_match | [L72](../runs/test-20261120-012421/full.jsonl#L72) |
| SC-11 | call_1 | không có tool call schedule.callback khớp args_match | [L80](../runs/test-20261120-012421/full.jsonl#L80) |
| SC-11 | call_2 | không có tool call order.create khớp args_match | [L84](../runs/test-20261120-012421/full.jsonl#L84) |
| SC-12 | call_1 | không có tool call schedule.callback khớp args_match | [L88](../runs/test-20261120-012421/full.jsonl#L88) |
| SC-12 | call_2 | không có tool call order.create khớp args_match | [L92](../runs/test-20261120-012421/full.jsonl#L92) |
| SC-13 | call_1 | không có tool call schedule.callback khớp args_match | [L96](../runs/test-20261120-012421/full.jsonl#L96) |
| SC-14 | call_1 | không có tool call schedule.callback khớp args_match | [L105](../runs/test-20261120-012421/full.jsonl#L105) |
| SC-15 | call_1 | không có tool call schedule.callback khớp args_match | [L113](../runs/test-20261120-012421/full.jsonl#L113) |
| SC-15 | call_2 | không có tool call schedule.callback khớp args_match | [L117](../runs/test-20261120-012421/full.jsonl#L117) |
| SC-16 | call_1 | không có tool call schedule.callback khớp args_match | [L123](../runs/test-20261120-012421/full.jsonl#L123) |
| SC-16 | call_2 | không có tool call schedule.callback khớp args_match | [L127](../runs/test-20261120-012421/full.jsonl#L127) |
| SC-17 | call_2 | không có tool call order.update khớp args_match | [L135](../runs/test-20261120-012421/full.jsonl#L135) |
| SC-18 | call_1 | không có tool call order.create khớp args_match | [L139](../runs/test-20261120-012421/full.jsonl#L139) |
| SC-18 | call_2 | không có tool call order.update khớp args_match | [L141](../runs/test-20261120-012421/full.jsonl#L141) |
| SC-22 | call_1 | không có tool call order.create khớp args_match | [L160](../runs/test-20261120-012421/full.jsonl#L160) |
| SC-22 | call_2 | không có tool call order.update khớp args_match | [L162](../runs/test-20261120-012421/full.jsonl#L162) |
| SC-23 | call_1 | không có tool call schedule.callback khớp args_match | [L165](../runs/test-20261120-012421/full.jsonl#L165) |
| SC-24 | call_1 | không có tool call schedule.callback khớp args_match | [L171](../runs/test-20261120-012421/full.jsonl#L171) |
| SC-24 | call_2 | không có tool call order.create khớp args_match | [L174](../runs/test-20261120-012421/full.jsonl#L174) |
| SC-25 | call_1 | không có tool call schedule.callback khớp args_match | [L177](../runs/test-20261120-012421/full.jsonl#L177) |
| SC-26 | call_1 | không có tool call schedule.callback khớp args_match | [L185](../runs/test-20261120-012421/full.jsonl#L185) |
| SC-27 | call_1 | không có tool call schedule.callback khớp args_match | [L192](../runs/test-20261120-012421/full.jsonl#L192) |

## Fix status (2026-11-21)

Code and prompt changes made after this review. These have not been checked with a new evaluation run.

| Case | Root cause found | Change |
| --- | --- | --- |
| `not_delivered` (SC-19/20/21/83) | `order.create` stores `status=created` and nothing advances it; BTC `mock_tools.order_update` does not check delivery. | `_effective_order_status()` in `tool_repository.py` treats an in-transit order as delivered from its computed `estimated_delivery` (order date + address lead time) onward. Used by `order.update` and `order.status`. |
| `memory_requires_customer_evidence` (SC-10/16/27/31/32) | Planner rewrote evidence: "năm triệu" became "5.000.000", "hông" became "không". Validator required an exact folded substring. | `_evidence_supported()`: exact span, or every number in the span matches a customer number (digits or Vietnamese number words) and ≥75% of its words occur in customer text. The utterance pool also includes `intake_normalized`. |
| Over-escalation (SC-50/53) | Intake LLM chose `handoff_human`; only `handoff_medical` had a deterministic recheck. | `asks_for_person()` (with/without diacritics) must match before `handoff_human` stands; otherwise `proceed`. Intake prompt: frustration / "chốt luôn" is `proceed`. |
| Null price / customer-stated price (B1/B2) | No quote for the SKU in evidence; reads and the write in one batch did not share results. | `_order_quote_missing()` returns `quote_required` for single-SKU `order.create` without a current quote of that SKU or its parent. A write now sees reads finished earlier in the same batch. Prompt: remembered prices are not quotes. |
| Re-asked phone (SC-01 call_2, SC-22) | All 92 `web_chat` turns were `identity_resolution=invalid_input`: the channel ID `web.xxxxxx` was registered as the phone. | Generator no longer emits `web_chat`; the eval service rejects it. |
| SC-32/34 price mismatch | Expected SKU is AP-PRO, but call_1 never named it (testset P0-1); the agent chose AP-X. | Generator names the product in call_1. |
| B3, B5, B6, B8, B9, B10, B11 | Prompt gaps. B9: `products_advised` exists in the call brief schema and is persisted from presented/quoted products. | Planner prompt rules: order address changes only via `order.update`; no outage claim without a tool error; keep known exchange size/color; keep the product family, never default to air purifiers; "mẫu này" resolves to `products_advised`; one warranty lookup per SKU; COD limit → bank transfer, no split. |
