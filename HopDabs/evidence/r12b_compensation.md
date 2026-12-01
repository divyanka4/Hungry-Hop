# R12b — Compensation Function, Probe Verifier & LLM Adjudication

Built 2026-11-30 from [notebooks/r12b_compensation](../notebooks/r12b_compensation). Closes the assignment brief's R12 function gap on top of the R9 rule table: the Unity Catalog Python function, the probe-ticket verification table, and the structured `ai_query` adjudication with the required thresholds (>=90% agreement, 100% accuracy on TKT-50001..3).

## hop.genai.decide_compensation (UC Python function)
Implements the SOP policy as first-match rules: customer fault -> NONE/CUSTOMER_FAULT; not delivered -> REFUND of the full order value/NOT_DELIVERED; late (>5 min past promise for Instant, >20 for Standard) -> COUPON base Rs 40/60 x tier multiplier (free 1, hop_plus 1.5, hop_pro 2) for restaurant/rider fault (LATE_RESTAURANT_FAULT / LATE_RIDER_FAULT), base alone for unknown fault (LATE_UNKNOWN_FAULT); else NONE/ON_TIME. Returns a STRUCT(compensation_type, amount, reason_code).

**Population check: run over every gold order against the R9 decisions — 13,152/13,152 exact matches** (same inputs, same outputs; the function reproduces the R9 policy engine exactly).

## hop.genai.compensation_verifier (probe verification table)
All 24 probe tickets from `compensation_probes`: ticket facts, the R9 rule decision, the function's decision, and the LLM adjudication side by side, with `fn_matches_rule` and `llm_agrees` flags.
- 20 orders exist in gold (`in_gold=true`); the function matches the rule on **20/20**.
- The 4 orders absent from gold (ORD-31559, ORD-35893, ORD-44514, ORD-31669 — the known R9 reference gap) have null decisions.

## Structured ai_query adjudication
Each of the 20 resolvable probe orders was adjudicated by the chat model (temperature 0) with the SOP policy in the prompt. **The reply must carry its own checks as JSON fields — `fault_is_customer`, `delivered`, `threshold`, `late` — and a reply is accepted only when those flags are internally consistent**; otherwise it retries (max 3).

Why: plain prompts flip-flopped across identical temperature-0 runs — TKT-50002 (standard, 8 min past promise, restaurant fault: **on time**, so no compensation) was repeatedly misadjudicated as a coupon, and TKT-10096 (cancelled, restaurant fault) swapped answers with its neighbour. Forcing the threshold arithmetic into the reply made every trap stable. Results: **agreement 19/20 = 95% (target >=90%), trap accuracy 3/3 (TKT-50001 -> COUPON 60, TKT-50002 -> NONE/ON_TIME, TKT-50003 -> COUPON 120)**. The one miss, TKT-10934, exhausted 3 attempts without a consistent reply (recorded honestly as ERROR/NO_CONSISTENT_REPLY) — 3 tickets needed retries (2-3 attempts) before their flags came back consistent.

The adjudication is stored additively in `hop.genai.compensation_decisions` (new `llm_compensation_type`, `llm_amount`, `llm_reason_code`, `llm_agrees` columns; rule columns untouched, so R13's `lookup_order` is unaffected) and mirrored in the verifier table.

## Evidence
`evidence/r12b_compensation.json` — function population check, verifier counts, adjudication agreement + trap accuracy, status pass.
