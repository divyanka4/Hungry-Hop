# HungryHop Support Copilot — Databricks App

**Status: DEPLOYED & RUNNING** (2026-11-30; URL https://hungryhop-copilot-7474644922354611.aws.databricksapps.com)

## What was built

A Streamlit chat app deployed from the repo's `app/` folder (the previously empty scaffold), putting the R13 tool-calling agent behind a UI:

* `app/app.py` — chat UI plus the engine: the R12 deterministic question guard (unchanged rules; blocked questions never reach a tool), the UC tools `hop.genai.lookup_order` and `hop.genai.search_sop` called over the SQL statement execution API (warehouse dcce4de94be7e086), and the ai_query tool-loop (JSON tool decisions, max 3 calls, grounding forced before answering, "not in the SOPs" when ungrounded). Tool calls per answer are visible in an agent-trace expander.
* `app/app.yaml` — `command: ['streamlit', 'run', 'app.py']`, usage stats off.
* `app/requirements.txt` — databricks-sdk, streamlit, pandas.
* Sidebar **system check** (also printed to the app logs): guard blocks the PII probe, lookup_order returns ORD-50003, search_sop returns SOP sections, ai_query answers "ready".

## Verification

* Engine SQL validated against the warehouse as the user before deploy: TVF calls (`lookup_order('ORD-50003')` → COUPON/120/LATE_RIDER_FAULT) and ai_query with inline-escaped prompts (apostrophes + JSON braces) both work; `wait_timeout` max is 50s so long LLM statements are polled.
* Deployment 01f1ec320cbc100ba813fb9d42b138a0 SUCCEEDED; app_status RUNNING; Streamlit serving.
* App runs under its own service principal `app-1wmd16 hungryhop-copilot` (client b8e94776-c3d2-41c2-bd6c-e6f5691429f6).

## App service-principal grants — APPLIED (2026-11-30, user-approved)

Granted to the app SP (client `b8e94776-c3d2-41c2-bd6c-e6f5691429f6`): USE CATALOG on `hop`; USE SCHEMA on `hop.genai`/`hop.gold`; SELECT on `hop.gold.orders_enriched`, `hop.genai.compensation_decisions`, `hop.genai.sop_chunks`; EXECUTE on `hop.genai.lookup_order` + `hop.genai.search_sop`; CAN_USE on warehouse `dcce4de94be7e086` (via `/api/2.0/permissions/warehouses` — SQL `GRANT ... ON WAREHOUSE` is not supported). Verified with SHOW GRANTS. The `system.ai` model grants were skipped: the user lacks MANAGE on `system`, and the model check already passes without them (foundation-model access via ai_query is open). Before the grants, the live app showed exactly the expected failure mode: guard OK, model OK, both UC tools INSUFFICIENT_PERMISSIONS, and the agent answering "not in the SOPs" instead of guessing.

Notes: SQL GRANT rejects the SP display name (contains a space) — grant by client UUID.

## Scope note

The brief's grader pack is not in the repo; the app round's scope (a copilot app under `app/`) follows the repo scaffold + project log. The `cli/` folder remains an empty scaffold. Not committed to git.
