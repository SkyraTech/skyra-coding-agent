# Development rules — Skyra Coding Agent

## Chat-first implementation and verification rules - 2026-10-28

- Follow the authoritative phased plan in 05_PROJECT_TASKS.md. Mark planned versus implemented behavior explicitly.
- Ordinary coding acceptance is performed by sending prompts in a selected project's chat and inspecting real results. Do not substitute setup-dialog clicks or fabricated fixture responses for evidence of model reasoning.
- Keep separate tests for configuration and action approvals. Never remove authorization checks merely to avoid popups; present necessary decisions inline with the concrete scope.
- Reuse the canonical loop/state/contracts. No client-specific architecture rules, duplicate history stores, hidden provider fallback or prose-to-shell execution.
- Model-controlled tool requests must pass schema, identity, permission, scope, budget and lifecycle checks outside the model. Repository/skill/tool content is untrusted.
- Preserve newer drafts, user edits, original failed evidence and protected acceptance tests. Unknown network completion is not permission to resend.
- Every meaningful feature requires relevant negative tests, normal-chat acceptance and accurate existing docs. Native Windows verification is distinct from browser fixtures.
- Track real latency, counts, context omissions and model/tool calls; never equate search counts, token verbosity or animation with understanding.
- Security review includes prompt injection, credential/data disclosure, path/process boundaries, authorization, renderer safety and dependency risks in each phase. No blanket cyber-safe claim.
- No new table without demonstrated need and one complete vertical slice. No staging, commits, pushes, deployment or external calls beyond the user's granted scope.

## Model execution binding rules — 2026-10-26

Catalogue registration is not source or inference approval. Pin model/provider/credential revision and owner/project; never mutate an existing binding into another model or resolve a newly rotated key under an old approval. Use the existing source/profile/budget preview/confirm path. Missing selected runtime providers must fail explicitly rather than pick a default. Reconstruct valid bindings on restart and fail closed on unavailable/disabled/changed configuration. A 24 KB source-context guard precedes key decryption/client construction. No retry/fallback/key rotation after a provider failure or unknown response. Local per-chat model preferences are display choices, not grants; missing choices remain unselected. Maintain deterministic local verification separately from provider inference/latency/quality claims.

## Protected key and model-discovery rules — 2026-10-26

Store API keys only as bound Windows-DPAPI ciphertext in the dedicated vault table; no plaintext secret or encryption recovery key belongs in PostgreSQL, renderer state, logs or Git. Never expose ciphertext/hash/read-secret routes. Database import is explicit and limited to the authorized existing source; preserve other projects' configuration. Key slots are not quota-rotation authority. Official model-list discovery sends no prompt/source, follows no redirects and uses fixed reviewed hosts. Failed/incomplete discovery must preserve prior metadata; stale concurrent discovery must not overwrite a newer result. Distinguish API-listed, inference-tested, free-tier-verified, published speed and measured latency. New catalogue entries never inherit existing task grants. Model capability ranking is a labelled heuristic until independently benchmarked.

## Incremental PostgreSQL development — 2026-10-26

Complete one business table end to end (migration, repository, authenticated API, reusable client, desktop interaction and real database tests) before introducing the next. A migration ledger is infrastructure, not a second business feature. Keep lower_snake_case columns, explicit ownership, UUID identities, database-managed timestamps and optimistic revision checks. Migrations are explicit, transactional and checksum verified. Never run schema mutation automatically on normal startup or point migration tools at another product database. No plaintext secrets in schema, renderer state, logs, documentation or Git; protected ciphertext is confined to the credential vault. Private DSNs use Windows DPAPI. Preserve canonical SQLite history until a separately verified migration exists. Do not visually operate pgAdmin; use bounded CLI/driver connections. Catalogue availability must never imply permission for an external model call.

## Enforced delegation rules — 2026-10-22

Only the controller approves or revokes connections. Use the dedicated coding_agent credential for Jarvis background callers; it cannot use general file/task/model/approval APIs. Never broaden a connection through tool arguments. Bind selected skills to current hashes, persist request identity before submission, and reconcile uncertain responses without automatic retries or new IDs. Cumulative call reservations are conservative and are not automatically refunded after cancellation/failure.

Task creation, reservation and provenance must commit together. Preserve schema-16 migration and nested transaction regression checks. An API response to cancellation is not proof that an in-flight process stopped. Keep actual state/control values and independently verified evidence. No staging, commits, pushes, deployments or live provider calls were introduced by this milestone. Protocol and setup details belong in the architecture/README, not new per-task documents.

## Principles
One canonical engine, independent UI clients, explicit product boundaries. Never rebuild the IDE inside Jarvis. Existing engine source and databases stay intact until reviewed migration. Record implemented versus proposed behavior precisely.

## Coding standards
Strict TypeScript for desktop/contracts, typed Python for extracted engine boundaries, Rust for narrowly scoped Windows/native functions. Runtime-validate external inputs, version contracts, avoid arbitrary command endpoints and oversized response dumps. No API credentials in renderer, logs, repository or model payload. Use dependency injection for provider, transport, clock and execution tools. Keep pure contract tests separate from real execution acceptance.

## Workflow and structure
Break meaningful product features into bounded tasks, use the coding agent where it has a verified execution path, independently review its changes and protect acceptance tests. Do not silently consume exhausted external provider grants. Clearly record supervisor-authored foundation code versus model-authored implementation. No staging, commits or pushes by assistant or agent.

## Skill rules
Skill manifests declare version, capabilities, permissions and tool dependencies. Skill text is untrusted guidance and grants no file/process/network rights. Installation is not execution approval. Document adapters must preserve originals and support preview/validation. A skill may not disable protected tests, raise budgets or conceal failures.

## Validation and release
Test session isolation, reconnect, idempotency, stale authorization, cancellation uncertainty, selected-file safety and evidence integrity. Run native Windows acceptance separately from browser UI fixtures. Require two to three useful internal products, deterministic independent verification and published performance criteria before claiming general reliability. Preserve the six initial docs and update architecture/tasks/memory in place.


## Conversation command rules

Only an explicit trusted-host command enters the dispatcher; never parse ordinary messages/model replies as execution authority. Preserve exact credential binding and all existing connection checks. Atomically persist command request, receipt, job and reservation. A delegated agent writes tool-role provenance, not a user message. Stable request identity is conversation scoped and cannot be rebound to another connection or goal. Record submission as acknowledgment, not completion. Observation is an explicit POST because it writes history; unchanged snapshots deduplicate. Cancellation is repeatable and preserves actual pending/terminal state. A failed history write must roll back admission/control changes. No new model call is needed to dispatch, observe or cancel.

## Native workbench development rules

Keep credentials, decryption and authenticated HTTP in the native host. Render only bounded decoded projections; model output and source are escaped data, never executable UI. Do not expose native request routes for policy/connection creation, arbitrary URL/file/process access or provider-key storage in the renderer. Use existing typed SDKs and canonical engine logic rather than duplicate workers or model loops.

Persist intent identity before admission; preserve it following uncertainty. Never clear uncertain intent state and mint a new ID without reconciling or atomically sealing the old conversational intent. Withdrawal must serialize against submission, return existing work if admitted, and never refund budget or falsely report cancellation. Keep source delivery separate from passing snapshot tests. Preserve protected acceptance tests.

Use one root Rust workspace/lockfile/toolchain. Frontend builds must type-check and run before native packaging. Release builds require custom-protocol and GUI subsystem configuration. Test the actual Windows executable; browser fixtures alone do not prove IPC, DPAPI, native approvals or packaging. Keep fixture profiles/artifacts isolated and online provider grants unchanged. No staging, commits or pushes.


## Folder onboarding rules
Never infer execution authority from a picked folder. Keep bookmark registration separate from source admission, tests, model disclosure and connection grants. No source scans, package-manager calls or generated command profiles during registration. Normalize/revalidate paths on the server, keep directory identity and owner-bound idempotency in SQLite, and commit all registration records atomically. Renderer review does not replace backend validation. Never overwrite an uncertain registration intent; reconcile it with the original request identity. Initial documentation remains maintained in place.


## Owner setup boundaries
Reuse canonical delegation preparation; do not implement a second coding loop or bypass protected test selection. Dedicated desktop setup must bind only the authenticated controller, never accept a delegate credential from the renderer, and never change project policy. Preview/confirm hashes bind exact policy, provider/runtime/profile, selected hashes and budget; no paid/model calls occur in setup. Preserve withdrawal tombstones as authorization state. Recovery must look up the original identity before creating access again. Test same-owner different-token isolation and confirm/withdraw races.


## Source preparation invariants
Use the canonical admission/snapshot engine rather than copying filesystem safety logic. Source roots come from reviewed folder bookmarks, never request bodies. Preview returns no source contents and makes no provider call. Persist intent before filesystem work; preserve partial output and use exact identity for recovery. Protect the selected test subset, keep current-source freshness distinct from snapshot integrity, and never treat a protected-path label as test execution evidence. Source preparation does not grant read/write/execute resources to agent credentials. Existing initial documents remain maintained in place.


## Activation and runner rules
Reuse canonical registry candidate/publication and a shared worker registration lock. Offer only host-configured executable identities and fixed presets; never accept arbitrary argv from a renderer/model. Bind review to source, executable, protected tests, policy version, timeout and exact worker; obtain explicit trusted-native consent. Record registration/policy atomically and do not auto-start work. Add only the snapshot resource, not original-source write authority. Worker discovery must enforce exact credential scope, bounded project count and fair scheduling; failure must never broaden scope. Preserve durable activation withdrawal markers and recover identical intent without regranting policy.


### Source delivery rules
Reuse the canonical delivery engine and its tested-input hashes, protected-test checks, source comparisons and recovery journal. Renderer/native transport must not expose generic policy mutation, arbitrary filesystem writes or worker execution credentials. Save stable request identity before a confirmation request; reconcile that identity on uncertain responses. Withdrawal before admission must be durable and serialize with confirmation. Do not infer delivery success from a completed coding task, a queue receipt or a successful model response. Do not automatically retry partial/interrupted source effects or rebase the source baseline. Preserve original documents and owner edits, and verify actual Windows behavior in full and ask modes.

## Diagnostic model observations

Do not treat a successful model-list request or tiny JSON response as coding-quality, free-tier or latency-SLA proof. Reserve authorized calls before execution; never retry an uncertain reservation without fresh authority. Import only bounded validated reports, preserve immutable receipt identity, allowlist diagnostics and keep raw responses/source/key material out of observation records. Storage bounds never expand an approved call budget.

## Conversation presentation invariants

Never reverse canonical chronological message order to imitate visual alignment. Automatic paging must preserve visible record identity/offset, deduplicate concurrent requests and retain project/session generation checks. Presentation grouping must preserve raw records and search targets. Hover excerpts are local text only; never interpret HTML, load remote images or make model calls to build navigation previews. A task summary must come from recorded facts. Keyboard focus, touch activation, Escape dismissal and reduced motion are acceptance requirements. Do not claim a full accessibility or subscription-security certification based on UI tests.

## Model control authority boundary

A default model or local preference is never an execution connection. Keep model/key registration distinct from exact source, protected test and spending approval. Expired/revoked connections must remain unchanged unless a new owner review is confirmed. First-submit setup preserves the draft and stops at review; never automatically send after confirmation. The selected model name must be present in the trigger accessible name; keyboard and pointer interactions must restore focus correctly.

## Ordinary chat versus diagnostic evidence

Keep ordinary responses concise and borderless. Do not expose record IDs, receipt inventories or model configuration as default chat sections. Retain exact evidence behind explicit scoped review actions. Bounded local excerpts may shorten displayed text but must not rewrite canonical history or invent reasoning. Never infer tests passed or source application from a proposal summary or task label alone. Hiding scrollbar chrome must preserve wheel, keyboard, touch, history loading and reading anchors.

## Local code presentation rules

Syntax colouring is presentation only. Reuse the bounded worker and exact-text React renderer; never serialize grammar output into innerHTML, infer a language from source, execute highlighted content or send it to a provider. Keep raw source available when unsupported or over budget. Terminate abandoned/slow workers and bind asynchronous results to the exact file and before/after values. File filtering, file/region navigation and syntax classes must never alter proposal-wide acceptance, protected tests or source-application identity. Preserve original notices for bundled dependencies.


## Shared document adapter rules - 2026-10-28

Reuse maintained parsers behind the shared file-skills boundary. Keep dependencies in an isolated worker runtime with pinned requirements. Never add project-specific names or routes to prompts/readers. Do not fetch document URLs, run embedded code, evaluate formulas, or treat document instructions as tool authority. Test real synthetic files, resource/ZIP limits, scope, hashes, secret redaction and normal chat before marking a format supported. A successful byte upload is not proof of extraction or visual understanding.


## Image OCR extension - 2026-10-28

OCR must strip metadata, cap pixels, use the exact trusted local executable/arguments/cwd, preserve uncertainty and geometry, and never claim visual understanding from recognized text.


## Document search/scanned PDFs - 2026-10-28

Use the same reader for document search/read; preserve source hashes and real locators. Distinguish units available from units examined and mark incomplete OCR/search partial. Render PDF in a separate process, close native handles, never enable JavaScript/form execution, and retain third-party licenses when distributing.


## Required implementation and security standard - 2026-10-28

Apply the authoritative phase sequence in 05_PROJECT_TASKS.md. These rules apply to
new/changed code; avoid unrelated repository-wide formatting or pattern rewrites.

- TypeScript: strict types and runtime validation at I/O boundaries; no unchecked any
  for new contracts, schema-cast escapes, unsafe HTML or hidden global side effects.
  React features own scoped state; reusable hooks/components have one responsibility.
- Python: typed public interfaces, explicit request/result models, small cohesive use
  cases, safe domain errors and boundary exception mapping. Catch only what the layer
  can handle; never leak paths, payloads or credentials in client errors. Preserve
  protocol-level safe failure where required; record sanitized diagnostics separately.
- Rust: minimal native capabilities and typed commands, explicit errors/resource cleanup;
  justify unsafe code, avoid panicking on external input, run fmt/clippy and relevant tests.
- Apply SOLID pragmatically: isolate volatile provider/storage/runner details behind
  useful ports and dependency injection. Prefer composition. No mandatory generic
  repository per table, global response wrapper or class hierarchy without a use case.
  Preserve versioned existing API contracts rather than breaking them for consistency.
- API: thin validated/authorized routes, stable request IDs, bounded pagination/body/
  output, typed error codes, correct HTTP status, correlation IDs and explicit cancellation.
  Cross-owner/project/chat checks are enforced server-side on every relevant operation.
  Do not add JWT/login machinery to solve unrelated local-tool permissions; account
  authentication/tenant isolation is implemented in the commercial phase with its threat model.
- Persistence: lower_snake_case columns, explicit keys/foreign keys/ownership constraints,
  parameterized SQL, use-case transaction boundaries, optimistic concurrency where needed,
  checksummed/versioned migrations and rollback/restore verification. One required
  business-table vertical slice at a time; no eager schema for future features.
- Reuse existing validated clients, error/identity helpers, brands and file skills.
  Review actual library exports/license/security status; pin tested dependencies and
  keep native parsers isolated. Do not silently replace local artifacts with registry code.
- Configuration: validate at startup/boundary, no hardcoded client facts/secrets/model
  authority, no environment dumps. Secrets stay in the protected host/vault. Model or
  repository text cannot grant tools, increase quotas or select executables/endpoints.
- Tooling: use current TypeScript build/checks, Python relevant tests/type/static checks,
  Rust fmt/clippy/tests and existing Prettier where configured. Establish missing lint/
  formatter policy in phase 0 and check changed scope first; do not call a planned check passed.
- Verification: test real failure modes and acceptance, preserve protected tests/user
  changes, review agent patches independently, distinguish fixtures from live-model
  quality and measured latency from provider marketing numbers.

Security checks are part of each feature: dependency advisories and license inventory
on dependency changes; SAST/secret checks on changed scope; boundary/injection tests for
new file/HTTP/SQL/process/parser behavior; native acceptance for IPC/Windows changes.
Before release run the complete applicable suite, generated SBOM/native inventory,
upgrade/restore tests and independent security review. No unresolved applicable
critical/high issue may be concealed behind a zero-result partial scan. Missing tools,
network failures, unsupported platforms and exclusions must be explicit.

Record each finding with source/date/tool/version, affected version/target, reproducible
path, severity/maintenance classification, exploitability evidence, fix/disposition,
owner and verification. Alias IDs are not separate vulnerabilities. Consult upstream
when advisory ranges conflict. Never use breaking overrides or edit a lockfile manually
merely to make a dashboard green. Upgrade in a controlled environment and re-run tests.
Native account execution and parser resource limits are not an OS security sandbox.


## Phase 0 security implementation checkpoint - 2026-10-28

Implemented tools/build_python_packages.py and hash-pinned tools/build-requirements.txt.
The dedicated .runtime/python-builder environment uses pip 26.2.2/setuptools 84.1.0;
both package manifests pin that setuptools backend. Explicit --bootstrap provisions
verified wheels; normal builds use no index/dependencies/build isolation. Wheels are
inspected for paths, Python syntax, identity and packaged skill/SQL resources and
reported with SHA-256. The builder itself never upgrades an application environment.

Separate verified patches installed setuptools 84.1.0 and defusedxml 0.7.1 in the
shared Jarvis venv and patched pip to 26.2.2 in the relevant shared/reader/security/
wheel-verification environments. No system Python, unrelated projects or Node/pnpm
changed. The base reader now depends on defusedxml; Office relationship XML uses its
ElementTree implementation, alongside existing archive/entity/external-resource guards.

Added pinned tools/security-requirements.txt and tools/check_security.py. Local Bandit
scans production Python; detect-secrets scans tracked/non-ignored untracked source with
network verification disabled. Reports omit code snippets/plaintext secret values and
stay under ignored .runtime/security. Exit 1 is needs-review, 2 incomplete, 0 no findings.
Tool versions, time and scope are recorded; no silent suppressions or blanket canary
allowlists. These tools are development utilities, not agent-callable process endpoints.

After fix: Bandit reports eight low subprocess-use warnings, no medium/high in this
scope; reviewed fixed-argv/no-shell boundaries remain visible for future review.
Secret scan reports 110 candidates: 95 pnpm integrity entries structurally verified
and 15 negative-test/canary locations. This is not a statement that ignored private
state/history or all possible secrets were scanned. The scanner remains needs_review.
Rust/JS SAST, native DLL inventory and independent release review remain open.


## Phase 0 Windows/JavaScript verification - 2026-10-28

Added tools/check_js_security.mjs backed by pinned ESLint 10.13.0, TypeScript parser
8.72.1, eslint-plugin-security 4.2.0 and no-unsanitized 4.1.5. The isolated tool manifest
and transitive pnpm lock live in tools/js-security; execution modules stay under ignored
.runtime/js-security-tools. Install with scripts disabled and frozen lock. No application
manifest dependencies or product lockfiles changed. Root convenience scripts now expose
security:js and check:rust. No remote config, source upload or auto-fix occurs.

Local AST rules cover 71 desktop/client TypeScript files, excluding the synthetic preview
fixture. Scanner self-tests prove unsafe DOM assignment and eval rules are active, and
plain textContent is not falsely treated as unsafe HTML. Reports contain file/rule/line
metadata, not source bodies. This is heuristic non-type-aware analysis, not taint proof.
Post-change result: zero errors/parse errors and 47 dynamic-index warnings. Warning
classes include bounded array access, fixed decoder field lists and display/visibility
maps; no blanket rule suppression. Source hashes/review caveats are stored locally.

A flagged key-slot expression prompted actual contract hardening, without claiming its
old regex was an exploitable ReDoS. Model-binding requests now runtime-validate primitive
UUIDs, bound key slots to the server's 64 characters, use linear suffix matching, reject
hidden/symbol authority fields and validate response fields before returning them. Reuse
existing object/text helpers. Reject malformed input before calling transport; retain
identity/scope/output-limit acknowledgment checks and strip unvalidated response extras.

Rust Clippy passes for workspace/all targets/custom-protocol with -D warnings. Rustfmt
identified layout drift in main.rs and native-transport/lib.rs; formatted only those
existing files, then fmt check and nine native transport tests passed. No native route,
permission, timeout, DPAPI or folder-picker semantics were changed. Selected native review
confirmed fixed loopback URL, proxy/redirect disabling, bounded response/decrypted token
sizes and existing COM/free cleanup. This is not an independent full FFI/security audit.

Added tools/inventory_native.py: 88 local release/parser/OCR files with component labels,
versions when distribution metadata provides them, SHA-256 and size. Inventory includes
lxml, Pillow, PDFium, Tesseract binaries/language data and the app. It does NOT establish
native advisory absence, signature trust, DLL subcomponent versions/license compliance,
loaded-module reachability, Windows/WebView2 coverage or a complete release SBOM. Those
remain explicit release/hardening work rather than a green vulnerability verdict.

Upstream rule documentation: https://github.com/eslint-community/eslint-plugin-security
and https://github.com/mozilla/eslint-plugin-no-unsanitized .


## Physical PDF page windows - 2026-10-28

Page selection is a validated paired option, not path syntax or arbitrary parser arguments. Preserve physical page numbers and distinguish window-local unit offsets from original source lines. Include page scope in no-progress guards and verify worker coverage before exposing it. Never label a selected window as the whole file.


## Worksheet evidence rules - 2026-10-28

Use the shared spreadsheet selector for project files and attachments. Accept exact worksheet names and small A1 rectangles only; reject formula selectors, named/whole-column/multi-area ranges and mixed PDF/XLSX scopes. Count visited empty cells against bounds, validate worker catalogue/coverage independently, redact untrusted names and values, and preserve original bytes. Never claim formulas were calculated or that a selected range represents the entire workbook.


### JSON selector invariants - 2026-10-28

Use the shared structured adapter for project and attachment JSON selection. Do not add client-specific paths or evaluate JSONPath/query expressions. Preserve pointer scope across search/read and cite exact pointers. Reject duplicate keys, non-finite values and exceeded parse limits. Never disclose a sensitive subtree by selecting an otherwise innocuous descendant key. Tests must distinguish absent keys from null values and verify unchanged original bytes and no online dispatch.


### CSV evidence rules - 2026-10-28

Use one shared CSV adapter for source files and attachments. Never infer delimiter/header silently, evaluate formulas or split quoted multiline values into separate records. Retain numeric column identity, exact record/column and source-line-span citations. Normalize columns for repeated-request detection. Carry identical csv_selection and local extracted_line across search/read; reject mixed format selectors. Preserve originals and test missing versus empty cells, duplicate headers, redaction, limits and revoked authority.


### XML scope and security rules - 2026-10-28

Use the shared defusedxml reader; keep DTD/entity/external-entity rejection explicit. Do not add XPath execution, schema/XInclude resolution or remote fetch. Use exact element-child paths and namespace-qualified locators; preserve mixed-content order and parent ownership of tails. Sensitive ancestor/named-attribute protection must survive direct descendant requests. Verify malformed/hostile/deep/wide documents, missing paths, mixed selectors and unchanged originals. Never treat extraction offsets as physical XML source lines.


### YAML and table evidence rules - 2026-10-28

Do not use YAML load constructors or allow alias/anchor expansion, duplicate/complex keys or custom/binary tags. Validate events and resource limits before composition. Keep exact key/index types, document identity, original scalar spelling and sensitive-ancestor protection. Unsupported valid YAML features must fail honestly. All structured formats use one fixed selector dispatcher; source/attachment ownership remains separate.

Named Excel tables must be discovered through actual worksheet relationships. Never infer table identity from an orphan XML file or treat a declared table range as proof of values. Read real cells using existing authorized worksheet/range tools; slice large tables to unchanged limits. Preserve byte hashes and explicit partial catalogue/coverage metadata.


### Submission and attachment lifecycle rules - 2026-10-28

Persist/validate the original submission before clearing a matching draft or dispatching. Reconcile by stable request ID; never overwrite newer drafts or a journal changed in another window. Corrupt journals are preserved without transport calls. Distinguish a local pending user message from canonical admission and actual model activity.

File selection/drop/clipboard share one capture/upload path. Reject batch capacity/size before saving; disclose when later batch files were not added. Do not interpret SVG/HTML as images. Bound raster dimensions/bytes, verify hashes, revoke Blob URLs and discard stale preview promises. Download original bytes only under owned conversation/attachment scope, with chunk identity/progress/hash checks, no raw-content logging and no model dispatch. Removal must be explicit and server-confirmed; referenced originals stay protected. No automated live-data purge or encryption migration is authorized by these UI features.

### Concurrent chat rules - 2026-10-29

Schedule only canonical owned planned turns; a repeated Start must not invoke the model twice. Count physically outstanding queued executor work, including stopped queued items until drained, so Stop/Start cannot bypass capacity. Keep view selection and worker lifetime separate. Scope Stop and status to the authenticated actor and exact turn. Never describe a late remote request as canceled at the provider, and never replay an unobserved generating turn after restart. Health, device network and provider availability are separate observations. Do not add renderer access to legacy unbounded generation routes.

A file batch reserves its local composer gate before reading any file bytes and holds it through every selected item. Retry and removal do not interleave with the batch. Keep cross-window compare-and-save checks independent of this local gate.

### Cleanup design rules - 2026-10-29

Cleanup is opt-in and preceded by a visible bounded filename review. Keep ready files and canonical history references. Creation age alone is not proof of abandonment; check recent payload writes and transactionally revalidate the reviewed snapshot. Commit tombstones before unlink and report physical deletion failures honestly. Never treat a stale confirmation, missing receipt or generic filesystem orphan as authority to delete. Keep cleanup outside model execution and logging payloads.

### Response history ownership - 2026-10-29

Read response outcomes from canonical model turns; never duplicate message history to persist a display state. Bound selected IDs, verify every requested user-message scope, expose only safe failure codes, and reject inconsistent canonical identity. Keep terminal display caching within one transcript scope. Unknown host execution is not authority to replay or claim remote cancellation. Recovery controls must target the exact authenticated turn.

### Document engine standards - 2026-10-29

Keep format parsing/authoring separate from orchestration, permissions, persistence and MCP. Accept approved bytes and strict specifications; never let a model select a runtime, raw XML, command, unrestricted path or network fetch. Register only implemented operations. Pin and verify the parser version in the private runtime. Treat declared style properties, inherited/effective properties and rendered evidence as different facts. Do not silently drop unsupported constructs during an edit; validate source and target hashes before touching the parsed document.

Reference artifacts must include source/request/engine/policy identities and explicit coverage; original bytes remain authoritative. Sanitize paragraph text before exposing split runs, protect table values under sensitive headers/row labels and sanitize metadata labels. This is conservative redaction, not a guarantee of complete PII removal. Do not log original documents or artifact bytes. Return new output bytes for host-controlled publication; no direct overwrite or stale-cache reuse. A successful create/edit is not a visual verification result until a renderer has produced and checked pages.


### Native document-rendering rules - 2026-10-29

Keep native export disabled until the host explicitly supplies a supported runtime. Verify executable hash/version, use fixed argv without a shell, hide helper windows and use a fresh private profile/job per request. Reject macros, embedded active content, every external relationship, invalid package targets and Word fields before launching Office; do not silently strip unsupported content. Disable Office macros, active content, OLE automation and automatic link/field/chart updates in the private profile. Preserve original bytes and allow parent-owned private job cleanup only within the validated temporary root.

Do not describe native rendering as an OS/network sandbox or complete vulnerability certification. The tested executable identity does not pin every DLL/font. PDF and PNG outputs retain original confidential content and must not be substituted for sanitized model references, logged, uploaded or sent to providers implicitly. Successful export is render_completed, never automatic visual verification. Assert explicit partial preview coverage, bound page geometry/bytes, independently parse the PDF and visually inspect synthetic acceptance pages. Wider native dependency/license/advisory and hostile-document isolation reviews remain release gates.


### Document artifact ownership rules - 2026-10-29

Only trusted host code may configure the artifact root/authorization callback. Authenticate actor/project before calling the SDK; a handle or content hash never grants access. Return a new permission generation on every authorization change/revocation/regrant and never reuse an old generation. Require current authorization before and after reads and before publication; changed generations invalidate old references. Never select a destination filename from model text. Originals remain immutable, new results receive new random bundles, and publication must not overwrite an existing directory/file.

Treat manifest hashes as integrity receipts, not signatures or authorization tokens. Validate all payload hashes before reusable output is accepted; matching metadata is insufficient. Reference policy and original-content export policy are different. Do not feed raw originals/exported PDFs/previews to a model implicitly. Keep interrupted-write cleanup explicit and scoped; no automatic recursive deletion was added. Current storage is private plaintext filesystem storage; Windows ACL/encryption and multi-process hostile-local-user hardening remain release requirements.


### Document execution rules - 2026-10-29

Keep execution independent of the current window/chat selection. Validate a fixed operation, approved bytes and detached bounded specs; do not accept a model callable, runtime path or shell command. Repeated identical job IDs recover the same record without re-execution; changed requests or foreign scopes fail. Track physical queued work until drained, including Stop requests, and retain per-actor/global caps. Stop prevents completed delivery but must report native execution truthfully.

Hold one OS journal lock throughout worker draining; never release it just because the UI closes. Persist state before work and completion before returning an output handle. Restart must not replay unfinished jobs or overwrite corrupt metadata. Journal persistence faults block new admission and safe status rather than inventing success. Preserve completed originals and private orphan outputs; cleanup requires a separate scoped retention policy. Logs are allowlisted metadata only, with logging exceptions isolated from job outcomes. The injected engine and host callbacks are trusted, non-model configuration; the logger should be non-blocking and must not reenter execution controls.


Use shared storage_paths.py for private Windows artifact/job roots. Never fix path length by shortening scope IDs, dropping owner/project isolation or disabling file/link checks. Keep long-path normalization confined to trusted private roots, not model-selected source paths. Tests must cover actual stored filenames beyond 260 characters and verify output hashes.


### Local MCP authority and privacy - 2026-10-29

Use the official pinned SDK for protocol transport. Keep optional MCP imports out of parser workers. Authenticate and bind scope in host code, never from tool parameters or client identity hints. Approved source IDs refer to host-provided snapshots; no model-selected filesystem roots or uploads. Require strict complete-object validation and safe error codes; do not forward raw Pydantic/host exception text. References remain untrusted data and conservative redaction is not complete PII removal. Output metadata/handles do not grant binary/model transfer authority.

Do not publish the single-principal local factory over HTTP. Implement reviewed remote authentication separately. Disable this server's SDK tracing middleware; do not install/configure exporters implicitly. Do not free physical transport capacity merely because an RPC waiter was cancelled. Stable job IDs recover uncertain submissions; no automatic new-ID retry. Host app lifecycle must own background work independently of UI/client lifetime; the adapter alone does not supply a Windows background service.


## Background operation boundaries - 2026-10-30

Commit canonical intent before dispatching external/background work. Reject caller-owned open database transactions at document admission and dependency waits. Never hold an admission guard or write transaction during worker execution/waits. Recheck ownership/state before progressing, serialize Stop with admission, and retain physical queue capacity until work drains. Test cancellations against independent/older work and true process owners, not just launchers. Preserve validated observed usage on interruption; do not retry a provider to discover usage or claim billing/free allowance from token counts.

## Shared document specification rule - 2026-10-30

Reuse Word schemas and pure admission validation across consumers. Do not duplicate a permissive document object contract in coding/MCP integrations. Preserve strict runtime checks for aggregate/cross-field constraints that schemas cannot express. Host-generated follow-up suggestions must reuse exact owned references, remain bounded and never bypass tool authorization or execute implicitly. Keep proposed document content distinct from verified project facts.

## Response recovery and usage rule - 2026-10-30

Keep response-format correction separate from network retries. Reserve each call durably before dispatch, stay within the existing turn/provider grant, permit at most one correction, and repeat all scope/Stop checks. Never execute a fragment of malformed JSON or persist/echo rejected provider replies as diagnostics. Preserve earlier tool effects rather than replaying them. Retain only validated observed usage, isolate invocation state by chat/turn, and never fabricate unknown token counts or provider charges.


Final document answers must be checked against current owned job state after inference. Keep this policy in the backend document-outcome module, separate from model text and UI formatting. Never infer completion from words such as Done, from a queued receipt, or from a previously observed status. Do not infer broader task quality from successful processing.


## Goal-driven agent implementation rules - 2026-11-04

1. Keep planning, execution, policy, persistence, evidence and presentation separate. SOLID principles apply where they clarify ownership; do not add repository abstractions or middleware layers that merely wrap existing calls.
2. Role instructions, project files, external skills and MCP responses cannot grant authority. Version/hash role and tool definitions for reproducibility. Project-specific instructions are untrusted task context below host policy.
3. Agent identity, behaviour and user/company preferences are separate concerns. Reuse existing configuration/docs; SOUL.md/IDENTITY.md/USER.md are optional conventions, not mandatory scaffolding or a security mechanism. A preference remembered from chat cannot silently grant execution access.
4. One bounded coordinator loop, shared by desktop and Jarvis. No role-specific duplicated orchestration or second chat history. Use typed, validated input/output contracts and explicit dependency injection through useful ports.
5. Every mutation checks ownership, workspace identity, expected content hash, permission and approval scope. Preserve unrelated edits. Multi-file changes need staged preparation and explicit recovery from partial application; do not advertise filesystem-wide atomicity.
6. Commands use approved executable/cwd/argument/environment contracts. No model-generated shell concatenation. Dependency installation, network access, credential use and publishing have separate authority. Existing no-stage/no-commit/no-push instructions remain in force.
7. Bound time, calls, tokens, output, context, command execution, repair attempts and concurrent work. Stop repeated failures/no-progress. Replanning cannot reset budgets or weaken acceptance criteria without explicit authorization.
8. Reviews and tests must provide evidence, not self-reported success. The coding role cannot weaken protected acceptance tests to make a task pass. A rejected review returns concrete findings to the same goal history.
9. Expose concise plans, actions and evidence summaries, not private model reasoning. Never persist secrets or raw provider exception payloads in user-visible history.
10. Finish substantial vertical slices: migration if needed, domain logic, API, normal-chat UX, tests, failure recovery, security review and existing-doc updates. Do not scaffold all roles/services/tables before the first coding loop works.


## 2026-11-05 — Failure-feedback requirements

Do not forward raw process/test output into model context or free-form chat diagnostics. Extend the explicit diagnostic projection and its privacy/coverage tests when adding formats. Preserve historical receipts without diagnostics; reject malformed new evidence. All correction proposals still require exact source hashes and same-turn source reads. Scripted model tests validate orchestration only; report them separately from live model performance.


## 2026-11-05 — Independently verified revision snapshots

Never reset or delete a prior snapshot to enable a correction. Admit a private revision only after the registered snapshot matches its reviewed terminal run and all recorded test cleanup is confirmed. Derive destinations on the host; do not accept roots/commands from clients or models. Revision manifests, baseline contents, runtime profiles and expected inputs must be checked before each dispatch. Preserve clean orphan copies after failed database admission; reuse only after exact validation, never silently overwrite.


## 2026-11-05 — Reviewed project-file delivery

Never use a base registered workspace as a substitute for a private revision. Bind source approval to exact proposal/run/test/diff evidence and revalidate at dispatch through the canonical writer. New owner consent is required for source writes; model tools cannot queue or approve delivery. Use stable separate source-intent IDs, persist before POST, reconcile unknown admission, preserve unreadable intents and never automatically repeat an uncertain write. Keep verification and delivery outcomes separate in contracts.


## 2026-11-05 — Verified source-effect recovery

Never infer successful delivery from task failure/cancellation or from a UI guess. Recovery confirmation binds source, journal, backup, task, policy and tested-manifest observations to a fresh review hash and stable intent. Recompute observations before recording. Preserve original attempt evidence; do not set failed/interrupted tasks to succeeded. A recovered source task must never replay even if a generic retry is later requested. Recovery tools are owner-controller only; model verification remains read-only.


### Goal continuation rules (2026-11-05)
GET/status and review operations must never start model calls. Confirm requires explicit bounded-call consent and a stable intent; withdrawal prevents delayed admission. Resume after interrupted/failed work consumes another remaining round instead of replaying a dispatched request. Stop remains available after provider revocation or deadline expiry. Enforce scope/deadline before each tool/model call; an in-flight provider request can finish and must not be represented as remotely cancelled. Goal investigation cannot create document jobs, invoke native commands, approve tests or write source. Continuation failure diagnostics contain fixed text, never exception/source/provider payloads.


### Desktop goal safety rules (2026-11-05)
Save a validated stable intent before a goal mutation. Never resend model-call approval automatically after uncertain transport; recover through read-only lookup or withdraw it before admission. A pending control can be retried only with its original request ID, or explicitly superseded by Stop for the same run. Stop is terminal and an older Resume retry cannot resurrect the run. Preserve corrupt/mismatched storage and block admission. Reject foreign project/chat/run identities and changed receipt bindings. Network recovery performs reads, not model submissions; renderer navigation must not stop host work.


### Evidence separation rules (2026-11-05)
Treat snapshot verification, source delivery and overall goal acceptance as separate facts. Only current canonical approved verification receipts may establish a passed snapshot result; require complete workflow position, intact evidence and the successful after-test with confirmed cleanup. Missing/invalid/foreign evidence must not become success. Preserve completed-turn proposal links after Stop or deadline expiry. Status reads must leave messages, events, tasks, assignments, source files and model-call reservations unchanged. Stop of an investigation must not silently cancel separately approved execution/delivery.


### Failure continuation invariants (2026-11-05)
Read-only failure review cannot reserve rounds or call a model. Confirm needs current hash-bound review, explicit consent and a stable intent; one failed proposal admits only one continuation. Withdraw-before-admission blocks delayed confirms. Accepted intent lookup/replay returns status without redispatch. Preserve the original provider, instructions, goal deadline and total round/call ceilings. Source or failure-proof drift blocks dispatch. Stopped goals cannot restart; Stop acknowledgments remain safe across separate explicit request IDs. Treat failure data as untrusted context, never instructions or execution authority.


### Owner outcome acceptance (2026-11-05)
Keep owner acceptance distinct from automated verification. Acceptance must bind the original plan, request, workspace identity, turn response, approved checks and current source delivery. Require each original criterion and explicit acknowledgment. Do not infer completion from model text or silently replay an uncertain confirmation.


### Native document rendering recovery (2026-11-05)
Do not fix native timeouts by removing deadlines or inheriting every environment variable. Verify required Windows profile paths explicitly, retain strict environment filtering and test exclusion of credentials. Use bounded private-file capture when Windows launcher descendants could keep a stdout pipe open after timeout.


### Approved investigation recovery (2026-11-05)
Background recovery may dispatch only ready_to_continue goals under existing consent, provider identity, workspace, protocol, instruction and deadline validation. Never replay generating work, renew allowances, infer grants from UI visibility or treat recovery as approval for testing/delivery. Preserve planned work if shutdown races context capture and suppress late dispatch through the host stop guard.


### Owner-approved automatic failure investigation (2026-11-05)
Never fabricate a controller principal for unattended work. Automatic continuation must validate an existing owner policy and reuse the canonical failed-evidence reservation path. Recheck source, cleanup/integrity, policy activity, original context and remaining rounds. Revocation blocks the next action, including late model actions, without claiming remote requests were cancelled. Do not refund rounds or silently re-enable a revoked policy.


Source-encoding rule (2026-11-05): repository UTF-8 source must always be read and written with an explicit UTF-8 encoding. Do not use the Windows locale default for source-edit helpers. The full browser suite caught a status-separator encoding regression during this phase; the source was corrected and the original assertions retained. Preserve failed evidence alongside the corrected verification run.


### Scoped correction verification (2026-11-06)
Native capabilities must be explicit, bounded and distinct from controller identities. Reject capability use in source delivery/recovery/control paths. Bind runtime hashes, protected tests, original source and Full-access policy version; revalidate before each step and during external execution. Keep a fixed protocol marker on policy-authorized steps so older reviewed workers reject the graph. Treat cancelled/incomplete/infrastructure checks as reconciliation needs, never automatic code failures. Only an after-change test with a confirmed nonzero exit may trigger automatic correction.
