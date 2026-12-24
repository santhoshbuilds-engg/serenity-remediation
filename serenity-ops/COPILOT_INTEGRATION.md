# Copilot integration handoff

This repository contains a sanitized reference implementation for a Jenkins and Serenity investigation system. The user already has a work MCP server. Compare this project with that server, then implement the useful missing capabilities within the existing architecture.

## What to do

1. Locate the user's existing MCP project in the current workspace. Read its README, project instructions, dependency files, registration entry points, configuration, Jenkins client, regression runner, report ingestion, storage and tests. If more than one plausible destination remains, ask which project to modify.
2. Inspect the reference implementation under `serenity-ops/` and its README. Identify overlaps and gaps. Treat the reference code as a starting point and verify its behavior and limitations before reusing it.
3. Prepare a concise mapping from existing work tools to reference capabilities. Then implement the missing or incomplete functionality that the user requested, adapting it to the work project's conventions and preserving existing tool names and behavior where practical. Integrate in small, testable increments.
4. Run the work project's relevant tests. Add focused tests using synthetic reports and mocked Jenkins or model responses. Explain what changed, the checks performed and any unverified integrations.

The user wants Jenkins and Serenity to be the first focus. Kubernetes support is outside the current integration scope unless the user asks for it. The model, deployment destination and corporate access policies must come from the work environment or user configuration. Do not invent internal URLs, credentials, job names or organization-specific rules.

## Reference map

All paths below are relative to `serenity-ops/`.

| Capability | Files | Integration notes |
|---|---|---|
| Report ingestion | `triage.py`, `compact_serenity.py`, `compact_archive.py` | Basic CSV, XLSX, HTML and JSON plus compact native-outcome directory and ZIP import. Validate against the actual Serenity version. |
| Jenkins import | `jenkins_import.py` | Supports completed build numbers or queue IDs and optional compact ZIP import. It requires a configured archived artifact and enforces an artifact size limit. |
| Regression orchestration | `regression.py`, `control.py`, `optimization.py` | Jenkins agent capacity, parallel jobs, queue IDs, resume and one threshold-based retry. Job parameter names are examples and must be adapted to the existing Jenkins jobs. Keep retry suppression disabled unless explicitly configured and validated. |
| Diagnostics | `diagnosis.py`, `details.py`, `correlation.py` | Rule-based signals and scoped cross-service comparisons. Shared symptoms are investigation leads. |
| History and verification | `record.py`, `recommendations.py`, `retrieval.py`, `hybrid_history.py`, `verification.py` | Records selected actions and outcomes. Similarity uses diagnostic concepts and sanitized keywords, not neural embeddings. Verification requires a full-results report and explicit rerun association. |
| LangGraph and model | `investigation_graph.py`, `model_investigation.py`, `requirements-model.txt` | Small optional graph with model adapter. No configured checkpointer or approval interrupt. No real provider validation has been performed. |
| Source localization | `java_localize.py`, `associate_source.py` | Locates candidate Java files from a supplied local outcome or stack frame. Verify the build's Git revision and ambiguous matches. It does not edit source. |
| UI evidence | `bundle_images.py`, `image_privacy.py`, `requirements-images.txt` | Optional bounded screenshot copies and explicit rectangle masking for local imports. Masks do not guarantee full redaction. Retention automation and Jenkins ZIP image processing are incomplete. |
| Reporting and evaluation | `orchestration.py`, `dashboard.py`, `dashboard.htm`, `evaluation.py` | Local report and read-only dashboard. Evaluation uses curated cases and a timestamp cutoff. Current outcome records do not reliably reconstruct historical availability. |
| Examples and tests | `examples/`, `demo_evaluation.py`, `test_*.py` | Synthetic examples and mocks. Passing them does not establish compatibility with the work environment. |

## Data and execution boundaries

- Start with synthetic or already authorized sanitized fixtures. Preserve test results and diagnostic evidence needed for investigation, and avoid storing or logging raw credentials, request headers, tokens or unnecessary payloads.
- Treat screenshots, logs, source code, identifiers and model prompts as potentially sensitive. Apply the organization's approved retention and model-use controls. The reference's rectangle masking is manual and can miss sensitive content.
- Keep read-only inspection separate from actions that submit Jenkins jobs, create branches or alter files. Do not run live jobs or send work data to external models unless the user has authorized that use and the environment permits it.
- Avoid predicting the next Jenkins build number. Resolve the queue item to its actual executable and verify the build belongs to the requested job. Handle cancellation, timeouts and ambiguous submissions without duplicating work.
- Use explicit project, environment, service, batch and build boundaries in history and correlation. Preserve unknown or conflicting evidence as uncertain. A passing retry or similar past incident is not proof of root cause.
- Maintain backward compatibility and migrations for existing data and schemas. Do not silently replace the user's current database, MCP configuration, credentials, report artifacts or running Jenkins jobs.
- For UI reports, keep compact outcomes for all tests and configurable selected failure evidence. Respect the work project's storage and retention requirements. Do not assume Serenity screenshot metadata has the same shape across versions.

## Suggested integration order

Choose the order based on the work project's actual gaps and the user's current goal.

1. Inventory existing tools and tests, then validate ingestion using representative authorized Serenity API and UI fixtures.
2. Integrate compact report ingestion with the existing Jenkins workflow and its actual artifact format. Cover nested steps, failures, passes, skips and missing or malformed evidence.
3. Reuse the existing regression scheduler and Jenkins client. Add missing queue correlation, idempotent recovery or evidence capture only where needed.
4. Integrate diagnosis and historical recommendations with the existing storage. Add provenance and timestamps when available. Evaluate with reviewed cases using only history available before each incident.
5. Connect an approved model through the existing AI or MCP architecture when configured. Keep evidence, uncertainty and review visible. Measure results against the deterministic baseline.
6. Add source localization and optional patch proposals only after evidence and revision mapping are verified. Any PR or Jenkins validation should follow the user's explicit request and the work repository's existing review process.

The sanitized reference does not include a finished code-fix or PR generator, automatic screenshot expiry, tested real-model evaluation, reliable historical backfill, or live Jenkins and Serenity validation. Implement those only as requested and test them against the actual environment when available.

## Final report to the user

Summarize the existing work capabilities found, changes made, files touched, tests run and any blockers. Clearly label simulated checks and live checks. Identify any remaining work and the inputs required, such as a representative report, selected model endpoint or Jenkins job configuration.
