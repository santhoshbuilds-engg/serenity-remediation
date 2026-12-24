# Serenity Ops

Local regression investigation for a single project and environment. Import an archived test report, inspect failure patterns over MCP and retrieve previously recorded operator actions. This is a clean implementation from observed behavior. All examples use a fictional shopping cart.

## Try the sample

Use Python 3.12 in a fresh virtual environment. Run from this directory.

    python -m pip install -r requirements.txt
    python -m unittest -v
    python triage.py examples/failures.csv --scope demo-42
    python record.py 1 renewed-test-identity
    python triage.py examples/failures.csv --scope demo-43
    python server.py

The recording example assumes an empty database. The server speaks MCP over stdio. Configure your MCP client to launch the virtual environment's Python with the absolute path to server.py and set TRIAGE_DB to the absolute path of .triage.db. CLI imports and record.py default to the working directory. Keep separate working directories for different projects and environments.

Ask your client to list_runs, list_failures for run 2, get_failure_context for failure 7 and search_prior_fixes for that failure. On a fresh demo, two authentication findings share HTTP 401. Only one has the same signature as failure 7. A previous operator action is a lead, never proof. Do not change an expected 400 to 401 simply to pass a test.

## Report boundaries

* Export the failure sheet as UTF-8 CSV with quoted multiline cells or XLSX (serenity_failures tab or active sheet). See examples/failures.csv for the inferred header layout. Required fields are result plus test_name, title or story_class. HTTP numbers and strings such as HTTP 401 are supported. Extra fields are discarded. Use trusted workbooks with literal values.
* Basic Serenity JSON supports a single outcome or a list, including result, name or title and optional top-level testSteps with a failing step's restQuery. Nested scenarios and preceding request association are outside this adapter.
* For an HTML overview, use a table with Test Case, HTTP and What Went Wrong headers. Each overview row produces one finding. Local fragment links can enrich it from a matching detail card. Aggregate cards are ignored. The sample shows 28 passes, five failures and one error. The table alone yields six FINDING records without a failure/error split. Do not use failure-only inputs to calculate pass rate.
* Use one format per build. The import key combines scope and file bytes. A changed export creates another run. Exact history uses import order and a hash of selected identity fields, method, status pair and category. Changing steps or formats can change the hash. Missing details can merge distinct causes. No model or embedding service receives the original report.

## Optional Jenkins collection

Configure JENKINS_URL (HTTPS), JENKINS_JOB (folder/job), REPORT_ARTIFACT (relative archived file), JENKINS_USER and JENKINS_TOKEN in the runner environment. JENKINS_CA optionally points to a trusted CA file. Use a read-only account. After a completed build run:

    python jenkins_import.py 42

Pass the actual numbered build from the completed run. The importer validates the build response and refuses redirects. The 16 MB input limit applies per file. Run python -m unittest -v from this directory for offline verification.

## Privacy and scope

Keep originals outside the checkout. Only derived fields, hashes and selected action codes are persisted. Hashes are linkable pseudonyms. Protect the database as private data. Raw bodies, URLs, ticket references, identity fields and logs are excluded from MCP output. Only the local operator can record an action through the CLI. Only the explicitly launched regression runner submits Jenkins builds. The default server.py MCP interface remains read-only. The separate control.py server can launch the runner.

### Linked HTML evidence

Run `python triage.py examples/overview.html --scope html-demo` and use get_failure_context with an ID from the result. The demo includes expandable synthetic responses. The importer retains up to 50 marked steps and 50 API calls per card, Java frame count, recognized assertion type and response format. A dash is a literal placeholder signal, not proof of a missing field. A forbidden HTML response alone cannot establish which component denied access.

The parser expects local fragment targets, English labels and escaped response text inside details/pre. Unlinked rows remain overview-only. Real layouts may differ. Run the importer once to initialize the diagnostics table before using the updated server. Use a fresh database to reprocess old HTML imports without the existing import cache. Enriched signatures can differ from older overview signatures.

### Import from a Jenkins queue item

If the caller has a queue ID from a submitted job, run this instead of predicting the build number.

    python jenkins_import.py --queue-id 101 --timeout 1800

The optional polling budget defaults to 300 seconds and covers queue and build waiting. Individual requests have their own network timeouts. The importer checks the returned item ID, reads executable.number and verifies both the build number and queueId on the configured job before fetching the report. A cancelled, expired or mismatched item fails without falling back to the latest build. A polling timeout leaves Jenkins untouched. For expired queue records, use an independently confirmed completed build number. Both modes share the same import key for identical artifacts from the same build.

### Evidence-based triage

New imports expose a diagnosis in list_failures and under diagnostics in get_failure_context. The existing category is a broad symptom used for history matching. Prefer the diagnosis for investigation. It contains a hypothesis, evidence codes, evidence_strength and next_check. These are deterministic hints, never confirmation of an owner or a defect.

* A 401 with identity rejection points to test identity. A rejected relationship on 400 or 422 suggests fixture validation. HTML with 403 indicates denial without locating the responsible component.
* A JSON path mismatch on 2xx suggests comparing the application response, test expectation and contract. Element lookup and connection exceptions provide weaker automation or connectivity leads.
* Status alone, expected denials and conflicting status fields do not establish a cause. Strength labels describe rule support, not probabilities. Only selected signals are retained.

Run the HTML demo with a new scope to see the rules. Previously cached imports retain their original diagnostics. A fresh database and original reports are needed for a clean historical replay.

### Compare services within one regression

Give each project, environment and regression execution a unique batch label. Import one report per service into the same database. For example, with reports from two jobs, run

    python triage.py cart.html --scope build-42 --service cart --batch demo-qa-1
    python triage.py orders.html --scope build-87 --service orders --batch demo-qa-1

Both Jenkins import modes also accept --service and --batch together. Reimport older reports with both flags to create scoped runs. Labels are case sensitive and stored as hashes. Keep a private mapping from run IDs to jobs.

Call the read-only MCP tool correlate_failures with either run ID. A group requires at least two distinct service labels with matching supported hypotheses, actual HTTP status and non-status evidence. Check the returned example failure IDs with get_failure_context. Groups suggest shared symptoms. Verify timing and dependencies separately.

Retries with different scopes count as additional findings for the same service. Examples cover up to 50 services per group. Missing metadata returns missing_context. A single service returns need_more_services.

### Review historical fixes

Use one database per project and environment. Keep service labels stable across batches. Run the updated importer or record command once to initialize the outcomes table, then restart the MCP server. Existing notes stay pending.

For example, after checking that failure 12 cleared on a targeted rerun following identity renewal, record the outcome locally.

    python record.py 12 renewed-test-identity --outcome resolved

Use --outcome failed if it persisted. Omitting the outcome leaves a new action pending. Repeat the same action to finalize it. Each failure accepts one action and one final outcome. Use --db to select a database matching TRIAGE_DB.

Call recommend_fix(failure=37) with the new failure ID. It compares earlier imports from other batches of the same service by exact signature and supported diagnostic evidence. Import in execution order. Identity, fixture, access and contract signals each have one eligible action. A resolved batch permits a candidate. Any matching failed attempt blocks it. Counts use distinct batches per outcome, so mixed batches appear in both counts. Examples reference local failure IDs.

Check the outcome source and verify the suggested check before taking action. The older search_prior_fixes tool is a broader signature lookup without the service and outcome filters.

### Verify a pending action on a Jenkins rerun

Configure the Jenkins collector above with a full results artifact. The failure-only spreadsheet and HTML overview cannot establish a pass. Use CSV, XLSX or JSON with story_class, test_name and result for each test, including successes. Each class and test pair must uniquely identify one case. Use unique names for parameterized cases.

    python jenkins_import.py 42 --batch demo-qa-1 --service cart
    python record.py 12 renewed-test-identity
    python jenkins_import.py --queue-id 101 --timeout 1800 --batch demo-qa-1 --service cart --verify 12

Replace 12 with the original failure ID from list_failures. After applying the action, submit the rerun separately and supply its queue ID or completed build number. Repeat --verify for additional pending actions. The caller selects the intended post-action rerun. The collector cannot establish when the change was applied.

The verifier requires a later build on the same Jenkins job with the same batch and service. A unique explicit pass records resolved. A matching failure signature records failed. Missing, duplicate, skipped or changed failures leave the action pending. Final outcomes are immutable. Aborted builds are rejected. The database retains hashed case and job identities, build numbers and a link to the verification run. A passing rerun does not establish why the test recovered.

Use the updated Jenkins importer for both builds. Earlier imports lack verification metadata. Reimporting them creates new run IDs. Record pending actions against the new failure IDs. For subsequent batches, recommend_fix reports operator, jenkins or mixed outcome sources.

### Find similar fixes across services

Restart the MCP server and call search_similar_fixes(failure=37, limit=5) for a scoped failure. Use explain_remediation in a prompt-capable client to ask its model to explain the retrieved cases and cite failure IDs. The server does retrieval locally. Generation requires the client model, which receives derived evidence. No external embedding service or new dependency is required.

The search uses sparse concept vectors for identity rejection, fixture relationships, HTML access denial and JSON path mismatches. The existing diagnostic rules normalize recognized wording. Unrecognized paraphrases may yield no match. Test names and service names are excluded from the vector. Keep one database per project and environment.

Cosine similarity uses weights of 3 each for hypothesis and signal, 2 for HTTP status and 1 each for method and expected status. The 0.74 cutoff is a heuristic. The score measures diagnostic overlap only. Equal scores favor the same service, then Jenkins evidence, then newer imports. Use recommend_fix for strict matching.

Only finalized outcomes for the mapped action from earlier imports in other batches qualify. Each batch contributes at most one example per outcome. A failed attempt blocks suggestions even outside the display limit (1–20), with a slot reserved for negative evidence. A candidate is a lead to validate manually. Import order matters and operator outcomes have no historical timestamps.

### Investigate a Jenkins failure with Kubernetes evidence

Import a scoped Jenkins run and retain the same Jenkins configuration. Use a trusted kubectl configuration with read access to pods and pod logs. The operator must verify the cluster, namespace, selector and application container correspond to the imported service. For example, for run 7 execute

    python runtime_evidence.py 7 --service cart --context demo --namespace qa --selector app=cart --container api

The collector checks the service hash and Jenkins job and build identity, then reads build timing and current pods. It replaces the local snapshot for that run. Use --db for a custom database. No cluster commands run through MCP.

Restart the server and call investigate_failure with a failure ID from that run. The explain_investigation prompt adds historical matches for the connected model. Compare image fingerprints across runs manually. Fingerprints use imageID when available and otherwise the reported image reference. A mutable tag may hide changes.

Only aggregate counts, build metadata, timestamps and image fingerprints are retained from collection. Up to ten current pods and 256 KiB of timestamped logs per selected container are sampled. Log counts cover matching lines within the build window. Partial reads, rotated logs, terminated pods and earlier container instances can leave gaps. Zero matches cannot rule out an incident. Pod readiness, mixed images and lifetime restarts describe capture time. Validate timing and request identity before assigning cause.

### Automatic investigation after Jenkins imports

On a trusted collector, set TRIAGE_AUTO=1 once to investigate each scoped Jenkins import. Alternatively pass --investigate on a single invocation. Run the importer from your regression driver for each submitted queue item, including failed builds. This hook runs after the artifact is imported and any requested rerun verification completes. It does not watch Jenkins independently. A build without a readable report cannot start this workflow.

    export TRIAGE_AUTO=1
    export TRIAGE_DB=/srv/triage/demo.db
    export TRIAGE_TARGETS=/srv/triage/targets.json
    export TRIAGE_REPORTS=/srv/triage/reports
    python jenkins_import.py --queue-id 101 --timeout 1800 --batch demo-qa-1 --service cart

Use the same database and output directory for all services in a project and environment. Configure Jenkins as described above for each job. Protect the local targets file from changes by untrusted builds. Map each service label to its full encoded Jenkins job URL and read-only Kubernetes target. Example targets.json

```json
{
  "cart": {
    "job_url": "https://example.invalid/job/demo",
    "context": "demo",
    "namespace": "qa",
    "selector": "app=cart",
    "container": "api"
  }
}
```

Each import refreshes one self-contained HTML file named after the hashed batch. The console prints its path. The report covers all imports received so far, including retries, shared patterns, per-run coverage, diagnostic checks and up to three historical examples per failure. Expand a finding to inspect the evidence. The report is deterministic apart from collection data and timestamps. No LLM or automatic fixes are invoked.

Only the newly imported run is eligible for cluster reads. Runs without findings skip collection. Existing snapshots are reused. Use runtime_evidence.py to refresh a stale snapshot and repeat the import to regenerate the report. Missing configuration, a mismatched target or a collection failure leaves a report with missing evidence. Check the console status and correct the target or access issue before retrying. Partial coverage indicates missing samples or unmatched pods. Keep reports private.

### Jenkins-only regression runner

Run regression.py on a trusted controller with the Jenkins settings above. This command submits real builds. Give the runner account build permission on the chosen job and read access to agents, queues, builds, reports and artifacts. Keep the existing read-only credentials for standalone collection. Use one controller per batch and a unique batch ID per execution.

    python regression.py --batch demo-qa-42 --environment QA --prefix agent- --features cart orders billing --parallel 3 --threads 5 --threshold 90 --tags smoke

Use one parameterized Jenkins job that honors feature, testEnv, jenkinsNode, Parallel_Threads and tags. Each feature is treated as a service. The job must publish JUnit results and archive REPORT_ARTIFACT. Enable concurrent builds in Jenkins for parallel execution. Capacity is a point-in-time estimate. Jenkins controls actual placement. Queued builds count toward the parallel limit.

The runner refreshes matching agent capacity as slots open, checks queue ownership and polls active builds. It imports each available artifact into TRIAGE_DB, retrieves historical fixes and refreshes the HTML batch report under TRIAGE_REPORTS. It skips cluster collection and existing cluster snapshots even when TRIAGE_TARGETS is set. Neither kubectl nor cluster credentials are required.

The gate uses passed / (passed + failed), excluding skips. Below the threshold, each feature gets one priority retry. An UNSTABLE build meeting the threshold can pass. FAILURE cannot pass. Missing artifacts (HTTP 404) are flagged and zero or missing JUnit results cannot pass. The console JSON lists attempts in feature order. Exit codes are 0 for all passed, 1 for terminal problems and 2 for polling timeout. Default poll and timeout are 30 and 5400 seconds per invocation. Requests can extend the polling budget.

Resume by repeating the same command with the same database and settings. Saved queue and build IDs prevent ordinary restarts from submitting duplicates. Timeouts leave remote builds running. If submission was interrupted before a queue ID was saved, automatic replay stops. Inspect the Jenkins queue and builds manually before starting a new batch for outstanding work. Expired queue records, mismatched identities and transport errors stop the controller for review. Do not delete state to force a retry.

### Control a Jenkins suite from a local MCP client

Keep server.py for read-only investigations. Register control.py as a separate stdio server only in a trusted client. Point the command at your virtual environment's Python and pass the absolute path to control.py as its argument. Configure the Jenkins runner environment above and use absolute paths for TRIAGE_DB and TRIAGE_REPORTS. Set TRIAGE_SUITE to a trusted local JSON file, for example

```json
{
  "features": ["cart", "orders", "billing"],
  "environment": "UAT",
  "prefix": "agent-",
  "parallel": 3,
  "threads": 5,
  "tags": "regression"
}
```

Use sanitized feature labels where possible. regression_suite exposes configured feature names and environment to the client. Keep credentials in the server environment. The client translates natural language to tools. It cannot override the configured job, feature list, target environment, tags or agent prefix. Start and resume calls can submit real jobs. Keep tool confirmations enabled for these calls.

Example request

> Inspect regression_suite. If it matches UAT, start the configured suite as uat-42 with three parallel jobs and a 90 percent threshold. Monitor progress and summarize retries, unresolved failures and missing reports.

* start_regression takes a unique batch, optional parallel limit up to the configured maximum and a threshold (default 90). It returns before Jenkins confirms submission.
* regression_status reads counts and gate state. The monitor_regression prompt guides client polling. Use regression_report for ordered attempts, available findings, historical advice and the local HTML filename. Reports may be partial while jobs run. Feature indices start at 1 in suite order.
* resume_regression takes the same batch and options. Keep the suite file unchanged. A saved queue ID allows polling to continue. An uncertain submission requires Jenkins review.

Keep one server process alive per database and suite. A worker runs for up to 90 minutes per invocation, polling every 30 seconds. Closing the client can terminate local monitoring while Jenkins continues. Reconnect and resume interrupted work. A controller_error indicates a stopped worker. Check configuration, connectivity and Jenkins state before resuming. No Kubernetes access is required.

### History-based scheduling and retry review

The Jenkins runner and control server learn from new scheduler imports. Each job, environment, feature, tag filter and thread count has separate history. Use a fresh batch ID for each execution. Older imports without scheduler measurements do not contribute. No Kubernetes data is used.

The runner snapshots up to ten previous first attempts with usable JUnit rates at batch start. Retries retain priority. Pending work sorts by the fraction below the current gate, then median Jenkins build duration, longest first. Equal priorities preserve suite order. Missing history scores zero. The original feature indices remain stable. See history in regression_report and Scheduling evidence in HTML.

For each current failure with a unique story_class and test_name, the runner checks the last ten prior batches for a failure followed by an explicit passing retry. Two or more such batches flag a possible flaky test. Shared environment changes or fixes can produce this pattern. Inspect the evidence before changing the test. Failure-only exports cannot demonstrate recovery.

Retries remain enabled by default. To suppress a reviewed repeat, obtain the exact signature from list_failures. Pass --skip-signature followed by the 64-character lowercase hex signature to regression.py, repeating the option for each approved signature. For control.py set skip_signatures to a list in the trusted local suite file. Keep this list unchanged on resume.

A retry is skipped only when the report failure count matches JUnit, every failure has a unique case identity and an approved signature, and each signature failed on both attempts in each of the three most recent prior batches. Any observed fail-to-pass transition in the ten-batch window prevents suppression. A skipped retry leaves the gate failed and records the reason in HTML and MCP. A batch without a retry breaks the three-pair streak. Avoid broad approvals and periodically review the list.

### Local regression dashboard

Run from the serenity-ops directory and open http://127.0.0.1:8765 in a browser on the same machine.

    python dashboard.py --demo

The demo uses synthetic in-memory fixtures. For real results stop the demo and run the following with your scheduler database.

    python dashboard.py --db .triage.db

The server binds to loopback and opens SQLite in read-only mode. It uses TRIAGE_DB if --db is omitted. Use --port to select another local port. Keep this unauthenticated viewer local. No Jenkins or Kubernetes credentials are needed.

The page polls every ten seconds. The selector covers the 30 most recently created schedules and the chart shows 12. Select a bar to inspect the batch. Services use their original suite position. Pass rates and duration are for the latest attempt, with duration change measured against the scheduler's historical first-build median. Unfinished includes paused work and does not prove a controller is running.

The two lower tables cover the entire database. Possible flakes require at least two first-failure to retry-pass transitions per test and execution scope. Missing and ambiguous results are excluded. Resolution rates count finalized operator or Jenkins outcomes, with Jenkins observations counted separately. Recovery alone does not establish the cause.

### Optional LangGraph investigation

Install the optional dependency with `python -m pip install "langgraph>=1.0,<2"`. This first workflow reads a failure and similar historical outcomes from a read-only SQLite snapshot, then prepares a review. It does not launch Jenkins, edit source files or require Kubernetes.

```python
from investigation_graph import build_graph

graph = build_graph(".triage.db")
result = graph.invoke({"failure": 1})
print(result)
```

Without an explainer the result contains evidence and a placeholder. To connect a model, pass an `explain` callable that accepts the derived evidence dictionary and returns text. Any configured provider receives those derived fields, including linkable hashes and failure IDs. Review provider and organizational data-handling requirements before connecting one. Model output is a proposal for human review. The graph currently has no checkpointer, automatic retry, approval interrupt or durable resume.

### Compact native Serenity outcome import

Import a local directory of Serenity outcome JSON files. The importer recognizes filenames of 64 hexadecimal characters followed by .json and processes nested testSteps and children. One outcome file represents one test. Point it at an extracted trusted report directory, not an archive.

    python compact_serenity.py /path/to/serenity --scope build-42 --batch qa-42 --service cart --db .triage.db

Compact records retain hashed test identity, status, duration and a hash of the failed step. Existing failure diagnostics retain selected HTTP status, method and recognized diagnostic signals. Names, request and response bodies, raw exception messages and stack traces are not stored. This protects data but prevents source-code localization and arbitrary message analysis. The MCP compact_run tool lists compact records in pages of 100.

By default no screenshots are retained. To keep up to two original PNG or JPEG files per failing test, including the last screenshot before the failed step and the first screenshot on it when available, use

    python compact_serenity.py /path/to/serenity --scope build-42 --batch qa-42 --service cart --max-images 2 --bundle-dir .failure-bundles

Without optional masks these images are copied as-is and may contain sensitive information. Store them privately. Files above --max-image-bytes (default one million) are skipped. The import caps copied images at 20 MB per run and outcome JSON at 100 MB in total. Bundle filenames are content hashes. Screenshot metadata is kept in compact_images, and compact_run exposes counts only. Screenshots can be listed and exported locally as described below. Automatic expiry, artifact links and screenshot redaction are not implemented. Removing database rows does not remove bundle files. Reimporting with a smaller image limit does not delete previously retained images.

The importer also supports a Jenkins ZIP artifact as described below. It accepts a bounded normalized input of up to 16 MB and uses the existing ingest cache. Validate the mapping and screenshot references against your Serenity version before using real reports.

### Run the synthetic investigation evaluation

Run the demo without Jenkins, Kubernetes or an LLM.

    python demo_evaluation.py

The command creates seven fictional Serenity outcome files in a temporary directory, imports them into an in-memory SQLite database and evaluates five failure classifications. It includes 401 identity rejection, 400 fixture mismatch, 403 access denial, a UI locator exception and an unknown server failure. It checks a passing and a skipped outcome as well. The process exits nonzero if an expected diagnosis differs.

To inspect synthetic files or load them into the MCP server manually, write them to an empty directory and import them with a separate database.

    python demo_evaluation.py --write-demo ./demo-outcomes
    python compact_serenity.py ./demo-outcomes --scope demo-build --batch demo-batch --service demo-service --db demo.db
    TRIAGE_DB=demo.db python server.py

Then call list_runs, list_failures and compact_run. Set TRIAGE_DB for the optional LangGraph example too. The generated outcomes are simplified fixtures, not reports generated by Serenity itself. The expected labels exercise existing deterministic rules and are not an independent estimate of real-world diagnostic accuracy. No model, Java application or live Jenkins build is included in this demo.

### Optional model-backed investigation

Install LangGraph, LangChain and the integration package for your chosen model provider. Configure provider credentials using that provider's documented environment variables. For example, install the corresponding langchain provider package and set TRIAGE_MODEL to its provider:model identifier.

    python model_investigation.py 1 --db demo.db --model provider:model-name

The command sends the graph's derived evidence and historical matches to the configured provider. This can include failure IDs, HTTP codes, diagnostic labels and linkable hashes. It does not send raw reports or screenshots. Any external model or tracing service may retain its inputs and outputs according to its configuration. Select an approved provider before using real data. The model output is unverified and requires review. No tools, code edits, PRs or Jenkins actions are available to the model in this workflow.

When no model is configured, use the original graph example to inspect the evidence locally. Model and network failures produce a generic error. Configure provider-specific timeouts and cost controls in your provider setup as appropriate.

### Locate a Java stack frame in a local checkout

Use a stack frame from the original report and an authorized local checkout.

    python java_localize.py /path/to/checkout --frame 'at com.example.CartTest.createsCart(CartTest.java:42)'

The command lists matching relative paths, the requested line and whether it exists in each file. Package-path matches appear first, followed by other files with the same name. Inner classes can share their enclosing source file. Generated build directories and symlinks are skipped.

This is filename and package-path matching, not Java parsing or proof of the failing method. Check the Git revision used by the Jenkins build and inspect the source manually. The compact importer deliberately stores hashes instead of raw Java frames, so it cannot automatically supply a frame. This local CLI does not modify files, access Jenkins, invoke an LLM or expose source through MCP. Synthetic tests cover duplicate filenames, out-of-range lines and symlink escape. Real source and Serenity version validation remain necessary.

### Import compact Serenity results from Jenkins

Archive one directory containing the Serenity outcome JSON files and any screenshots as a ZIP in Jenkins. Configure REPORT_ARTIFACT to its archived path. The existing collector accepts artifacts up to 16 MB and validates the completed Jenkins build or queue item.

    python jenkins_import.py --queue-id 101 --timeout 1800 --batch qa-42 --service cart --compact-zip --investigate

Screenshots remain disabled by default. Add --max-images 1 or 2 to keep copies in --bundle-dir. The ZIP must contain exactly one outcome directory. Absolute paths, traversal, symlinks, duplicate entries and oversized entries are rejected. Extraction uses temporary storage which is removed after the import.

For the Jenkins regression runner and control server set SERENITY_COMPACT_ZIP=1 and REPORT_ARTIFACT to the ZIP path. The runner imports compact outcomes and can use their case identities for retry analysis. Its automatic report generation does not collect Kubernetes evidence. Changing ZIP mode while resuming a batch is rejected. The runner currently retains no screenshots.

### Review a retained screenshot locally

    python bundle_images.py 1 --db .triage.db --bundle-dir .failure-bundles

The command lists pseudonymous identities and content hashes. To export a listed image, pass the run, --identity, --content and --output. The output must be a new file. The content hash is verified before export. Screenshots remain unsanitized, so handle the exported file as sensitive data. Automated expiry and safe shared-file cleanup remain unimplemented.

### Optional screenshot masking and compression

Install `python -m pip install -r requirements-images.txt`. When importing a local outcome directory with screenshots, repeat --mask with rectangles in original, EXIF-oriented pixel coordinates.

    python compact_serenity.py ./report --scope build-42 --batch qa-42 --service cart --max-images 2 --mask 0,0,300,80

All listed rectangles are filled black, then the image is resized to a maximum width of 1280 pixels and saved as JPEG with metadata removed. Screenshots without --mask are still copied as original files. Explicit masks are applied to all copied images and must fit each one. Review each output before sharing. These masks do not detect or guarantee removal of sensitive information elsewhere. This processing option is currently available for local directory imports only. Raw input files remain unchanged.

### Match a local outcome to a Java checkout

    python associate_source.py 1 /path/to/outcome.json /path/to/checkout --db .triage.db

The command checks the outcome-derived signature against the stored failure, extracts Java frames and finds candidate paths locally. Signatures can collide across similar tests or recur in multiple runs. Verify that the original outcome and checkout revision belong to the selected run. No source text is sent to a model or stored.

### Hybrid history lookup

The read-only MCP tool search_hybrid_history(failure, query, limit) reranks eligible historical matches using keywords from sanitized stored fields and the existing concept-vector ranking. It does not index raw reports or source code, and it does not create neural embeddings. A historical failed attempt continues to block recommendations.

### Evaluate model investigations

Use two separate versioned JSON files shaped like examples/evaluation/cases.example and answers.example. Each case has an occurrence timestamp and model-visible input. History entries require both occurred_at and available_at timestamps with timezone. Only entries strictly earlier than the case for both timestamps are included. Add sanitized source_context entries for the source strategy. Keep reviewed diagnoses and notes in the separate answers file. Confirm input fields, source context and history do not contain expected answers or later information.

    python evaluation.py run examples/evaluation/cases.example --strategy baseline --output baseline.json
    python evaluation.py score baseline.json examples/evaluation/answers.example --output scores.json --html review.html

For a selected provider install requirements-model.txt plus its LangChain provider integration and configure its credentials, then run with --strategy details, history or source and --model provider:model-name. Use the same cases for every strategy. Outputs and HTML are created as private local files and never overwritten. The HTML and model outputs may contain sensitive data. Model input contains the whole case input and selected history/source context. Review and sanitize those fields before choosing an approved endpoint.

Label agreement and unknown counts are indicators for review, not proof of quality. The report includes model responses, evidence IDs, latency and provider-reported token metadata when available. Manually assess evidence, advice, unsafe recommendations and source localization. Estimate cost using the actual provider's pricing separately. Human annotations may be maintained in the answers file and scored again to a new output. The two synthetic examples demonstrate mechanics, not real accuracy.

This evaluation uses curated, timestamped history supplied within each case. It does not reconstruct historical state from the current production database. Existing stored outcomes lack reliable availability timestamps, so backfilling or independently reviewing their dates is required before a historical replay. The input may contain revisions and environment as operator-supplied fields, but the importer does not automatically collect or verify them. Model output JSON format support varies by provider. Failed or invalid responses are recorded as errors.
