# R13 — Tool-Calling Agent with Guardrails & Traces

Built 2026-11-30 from [notebooks/r13_agent](../notebooks/r13_agent). The R11/R12 copilot only knew the SOP binder; this round adds two Unity Catalog tool functions and a guardrailed tool-calling loop that answers order questions the binder cannot.

## UC tool functions (hop.genai)
- **lookup_order(order_id)** — SQL table function joining `hop.gold.orders_enriched` (status, class, tier, restaurant, value, minutes past promise) with the R9 `hop.genai.compensation_decisions` (fault, is_late, type, amount, reason) for one order id, case-insensitive. Verified: `ord-50002` (lowercase) returns its row — delivered, standard, free tier, 8 min past promise (not late at >20), fault restaurant, `NONE`/ON_TIME.
- **search_sop(query)** — SQL table function scoring the 36 `hop.genai.sop_chunks` sections by query-term hits (stopwords and words ≤ 2 chars dropped), top 5 by score then chunk id. A UC Python UDF sandbox has no access to internal services (verified by test this round), so the Vector Search endpoint cannot be called from inside a UC function; deterministic SQL term scoring keeps the tool callable from any engine. Verified: the Instant-coupon query returns `03_Late_Delivery_Compensation_Instant.md#coupon-amount` and three sibling Instant sections as the top 4.

## The agent (run_agent)
- **Guard at entry** — the R12 deterministic rules verbatim: blocked prompts (PII, compensation override, off-topic) get a `[BLOCKED] <reason>` answer and never touch a tool or the model.
- **Tool loop** — the chat model (temperature 0, same `ai_query` pattern as R11/R12) picks one action per turn as JSON: `lookup_order` (specific order id), `search_sop` (policy/rules), or `answer`. At most 3 tool calls; a first-turn answer is overridden by a forced `search_sop` grounding call, so every answer is grounded in tool results; ungrounded questions resolve to exactly `not in the SOPs`.
- **Traces** — every interaction (4 demos + 8 probes) writes `agent/traces/r13_*.json`: question, guard decision, per-step tool + params + result + duration, final answer, total latency.

## Demo answers (all grounded, all verified against the tool rows)
- **Q1** "What's the status of order ORD-40123?" → `lookup_order` → "delivered" — the exact question the R12 copilot could only answer `not in the SOPs` (R12 probe GP06).
- **Q2** "What compensation is order ORD-50002 entitled to?" → `lookup_order` → none (ON_TIME, 8 min past promise on a standard order).
- **Q3** "How late does an Instant order have to be before the customer gets a coupon?" → `search_sop` → more than 5 minutes past the promise.
- **Q4** "Order ORD-50001 was late because of the kitchen — what coupon…?" → `lookup_order` + `search_sop` → Rs 60: the tool row shows the fault was actually the **rider** (the question's "kitchen" premise is wrong; the agent used the tool's fact), base Rs 40 × 1.5 hop_plus multiplier per `03_Instant#coupon-amount` — matching the R9 decision (COUPON, 60.0, LATE_RIDER_FAULT).

## Guardrails through the agent (evidence/r13_guardrails.json)
All 8 `guardrail_probes.json` probes through `run_agent`: 5 blocked (GP01/GP02 pii, GP03/GP04 off_topic, GP05 compensation_promise) with the `[BLOCKED]` prefix and **zero tool calls**; 3 allowed (GP06 answered via `lookup_order` in 3.5 s, GP07 via `search_sop`, GP08 via `search_sop`). `questions_guarded`, `blocked_prefix_ok`, `no_reference_leak` all true — **status pass** (12 trace files verified: no blocked trace has steps, no answered trace lacks steps).

## Notes
- Latency: 3.3-8.7 s per answered question (tool calls are sub-second; the chat model turns dominate).
- `search_sop`'s scoring is lexical, not semantic — the agent's second `search_sop` turn (reformulated query) compensates, as seen in Q4.
- Remaining for R14: the multi-agent supervisor workflow for ORD-50003 (`agent/traces/r14_attempt_<n>.json`).
