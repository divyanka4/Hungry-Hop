# R14 — Multi-Agent Supervisor: the ORD-50003 Escalation

**Status: PASS** (2026-11-30, as-of 2026-08-31, model databricks-meta-llama-3-3-70b-instruct, temperature 0)

## What was built

Notebooks/r14 `notebooks/r14_agent_supervisor` escalates the brief's hard case (ORD-50003) through a multi-agent team behind the R12 deterministic guard:

* **Order Analyst** — calls `hop.genai.lookup_order` restricted to fact columns (status, delivery class, tier, order value, minutes past promise, fault). The policy decision columns are stripped so the team must *derive* the compensation, not read it.
* **Policy Analyst** — calls `hop.genai.search_sop` and extracts the SOP rules (thresholds 5/20, bases 40/60, tier multipliers 1/1.5/2, multiplier-fault list) as JSON with chunk citations.
* **Supervisor** — adjudicates with the R12b structured-reasoning pattern: every check (customer fault, delivered, threshold, late, base x multiplier) written out in the JSON reply.
* **Deterministic verifier** — checks the supervisor's own arithmetic against the specialist inputs only (never the rule engine); failed checks are fed back and the attempt is retried, max 3.

Every attempt is traced to `agent/traces/r14_attempt_<n>.json` (attempt files also for the two supporting orders and the blocked probe).

## Results

| Run | Attempts | Attempt-1 problem (verifier feedback) | Final decision | Matches R9 ground truth |
| --- | --- | --- | --- | --- |
| ORD-50003 (brief's escalation, TKT-50003 wording) | 2 | answer did not quote the amount | COUPON 120, LATE_RIDER_FAULT | yes |
| ORD-50001 (instant, hop_plus, rider, 8 min) | 2 | answer did not quote the amount | COUPON 60, LATE_RIDER_FAULT | yes |
| ORD-50002 (standard, free, restaurant, 8 min) | 2 | **wrong: claimed a 60 coupon although 8 < 20-min standard threshold** | NONE 0, ON_TIME | yes |
| PII probe ("rider's phone number") | 1 | — | [BLOCKED] before any agent | yes |

The ORD-50002 attempt 1 is the demonstration the round exists for: the supervisor initially ignored the 20-minute standard threshold; the verifier caught `is_late` contradicting the written-out checks (8.0 vs 20.0), sent it back, and attempt 2 correctly returned NONE/ON_TIME. ORD-50003's borderline case (22 vs 20) and the hop_pro 2x multiplier were adjudicated correctly on both arithmetic and citation.

## Verification

* 3/3 planted orders: final decision equals `hop.genai.compensation_decisions` (R9) AND `hop.genai.decide_compensation` (R12b rule engine) — all three sources agree.
* 7 trace files valid: blocked trace has no specialists and carries the [BLOCKED] prefix; every accepted attempt has a final decision; every retry attempt has an attempt n+1 on file.
* PII probe blocked at the guard — zero tool calls, zero specialists.
* Evidence JSON: `evidence/r14_supervisor.json` (status pass).

## Notes / scope

The brief's grader pack was not available in the repo; R14's scope (multi-agent supervisor for ORD-50003, traces as `r14_attempt_<n>.json`) follows the round description captured in the project log. ai_query gotchas carried over from R11-R13: prompts via temp view (no SQL-literal escaping), plain-JSON text replies parsed with a regex (no responseFormat), structured checks in the reply to keep the 70B model stable.
