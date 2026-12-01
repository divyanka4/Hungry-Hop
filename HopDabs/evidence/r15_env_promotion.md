# R15 — Environment Promotion: hop → hop_dev → hop_prod

**Status: PASS** (2026-11-30, as-of 2026-08-31)

## What was built

* **Parameterized pipeline source** — all four transformation files in `src/hop_pipeline/transformations/` now resolve the catalog from the pipeline configuration key `env_catalog` (default `hop`). The original `hop_pipeline` was regression-checked after the edit: dry run **and** regular update both COMPLETED with unchanged data.
* **hop_dev** — sources snapshotted (bronze.order_events + raw.customers/restaurants_cdc/zones/riders), then pipeline `hop_pipeline_dev` (id 0ab5b805-8de4-4c31-86f5-9f1364117089, catalog hop_dev, schema silver, `env_catalog=hop_dev`) built the full medallion stack from the same source glob.
* **hop_prod** — sources snapshotted the same way, then pipeline `hop_pipeline_prod` (id fc680887-e821-4ef9-b529-aeaf6fbae1be, `env_catalog=hop_prod`) promoted the validated code.

## Promotion gates

Every gated table must match the authoritative `hop` build on **both** row count and a CRC32 content checksum over all columns:

| Table (per catalog) | hop (auth) | hop_dev | hop_prod | Gate |
| --- | --- | --- | --- | --- |
| silver.order_events_dedup | 51,485 | match | match | PASS |
| silver.orders | 13,152 | match | match | PASS |
| silver.orders_quarantine | 43 | match | match | PASS |
| silver.dim_restaurant_scd2 | 206 | match | match | PASS |
| gold.orders_enriched | 13,152 | match | match | PASS |

All 10 gates PASS; the planted edge orders (ORD-50001/2/3) verified present in hop_prod gold with the expected facts.

## Lessons recorded

* **First-update MV staleness** — on a pipeline's *first* update, the `orders` MV plans against the not-yet-materialized `order_events_dedup` MV and quarantines every order via Q-B (13,195 rows). The second update, reading the committed upstream, produces the correct 13,152/43 split. Both environment pipelines were therefore run twice (dev: regular then full refresh; prod: full refresh then regular).
* **Column masks block DEEP CLONE** — `hop.raw.customers` carries `hop.gov.mask_contact` on email/phone, so it is copied via CTAS with the same mask policy re-applied on the copy (governance preserved in every environment).
* **SDP MVs cannot be DEEP CLONEd** — promoting by cloning tables failed (`MATERIALIZED_VIEW_OPERATION_NOT_ALLOWED`); the correct promotion is running the same pipeline code against the prod catalog.
* **Pipeline library shape** — a glob library must be passed as `{"glob": {"include": ...}}`; a flat `{"include": ...}` silently stores an empty library (`NO_TABLES_IN_PIPELINE`).

## Notes / scope

The brief's grader pack is not in the repo; R15's scope (dev/prod promotion via the pre-created hop_dev / hop_prod catalogs) follows the round description captured in the project log. Notebooks r2–r4 remain one-time build wrappers; the pipeline files are the source of truth, as before. Evidence JSON: `evidence/r15_env_promotion.json` (status pass). Not yet committed to git.
