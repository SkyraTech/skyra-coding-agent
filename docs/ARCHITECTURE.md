

## Document orchestration and cancellation - 2026-10-30

Document job admission from a model turn now persists the canonical originating turn ID. A host admission guard serializes new document submission with dispatcher Stop; the guard is never held during document execution or a dependency wait. Stop interrupts the selected response and cancels only jobs admitted by that turn. Earlier independent jobs and other conversations remain unaffected. Cancellation still withholds late delivery rather than claiming native processes were killed. Missing/revoked cancellations are reported as unconfirmed counts. Legacy non-JSON tool messages are skipped safely when locating turn-linked requests.

Source-job conversions, artifact queries and reference queries wait for an owned source under a trusted-host maximum of 300 seconds, covering the bounded worker queue without extra model requests. Completion/Stop notifications wake waiters; a one-second fallback handles external controller interruptions. No database transaction or admission guard is held while waiting. Waiting/ready/source-terminal/deadline observations are idempotent canonical chat activity. Terminal or still-pending sources never create a dependent job. Host restart does not replay interrupted model decisions or automatically resume unsubmitted dependencies.

Restart reconciliation compares existing canonical status records through one read connection and only invokes the full authenticated callback for missing/changed observations. Startup errors release the document writer lock. Reported model token counts are validated and retained incrementally for generating/interrupted turns, so stopping a response does not erase known usage. Unknown counts/account charges are not manufactured.

Native renderer version and conversion processes now use separate private hardened profiles to avoid sharing office profile/IPC ownership across invocations. Allowlisted content-free error classifications identify version timeout/failure, conversion timeout/failure, missing output and generic worker failure without reflecting document paths/text/native output. Resource, wall-clock, format and output limits remain unchanged.

## Current document workflow - 2026-10-29

This current section supersedes older document checkpoint statements saying that chat tools, native routes or output controls are unregistered. Workbench installs DocumentHost when the isolated runtime exists and passes it to ProjectConversation. The investigation loop exposes strictly scoped create/inspect/read/edit/convert/render/status/artifacts/reference/stop decisions. Rendering/PDF appear only when the existing private LibreOffice executable matches the pinned verified hash. No downloads/installations occur at startup.

Source selection reuses document_inputs.py: approved relative DOCX paths or exact turn-selected attachments, or canonical owned completed source jobs. Shared DocumentAgent/DocumentJobs/DocumentArtifactStore own parsing, immutable bytes, bounded execution and output manifests. No parser or authoring implementation was duplicated. References are bounded to 2,000 Unicode characters and explicitly untrusted. Edits require source and paragraph hashes; source files are never overwritten.

DocumentOutputs presents up to 20 recently observed jobs in the selected chat, polls active jobs every two seconds, stops polling on error/unmount and cancels download observation on chat change. This never stops a host worker implicitly. Windows native-transport permits only scoped status/artifact/Stop/content routes with fixed filenames and bounded query fields. save_document_output accepts bounded bytes and a fixed safe suggested name, never a renderer path; a native Save As dialog chooses the destination. create_new preserves existing files and extension checks prevent changing document outputs into programs. A write failure can leave a partial new file.

packages/client/src/download.ts centralizes bounded base64/chunk/size/SHA-256 verification for uploaded and generated files. Backend output delivery caches only previously verified immutable bytes: four entries, 64 MB aggregate, 30-second age, owner/project/job/manifest/name key. Every chunk still reauthorizes live canonical scope and SDK permission revision, including after byte retrieval. Permission decisions are never cached; host close clears the cache.

Private rendering is not an OS/network sandbox; executable pinning does not audit every native DLL/font. Initial native PDF worker failures were followed by successful standard-worker and full-suite runs; broader cold-start reliability remains a release gate. Interactive native Save As automation was not performed; COM code compiles and native byte-preservation/filename tests pass.

## Planning authority - 2026-10-28

See 05_PROJECT_TASKS.md for the authoritative chat-first phased completion plan and release gates, and 02_SYSTEM_ARCHITECTURE.md for target orchestration and persistence boundaries. Existing dated entries here describe implemented checkpoints. The iterative model-driven tool loop and general normal-chat build cycle remain planned. Do not infer those capabilities from existing bounded inspection or legacy runner tests.

## Model execution handoff — 2026-10-26

An immutable PostgreSQL coding_model_bindings record now connects selected model metadata and a protected credential revision to a project-scoped runtime alias. The existing owner setup creates the actual source/budget grant. BoundProvider resolves the pinned key only at call time; optional canonical runtime guards reject cross-project, revoked and changed configurations. Existing coding/proposal/test/delivery logic remains shared. Per-chat approved-connection preference is stored locally; canonical execution records stay in SQLite and retain recorded model configuration. Full schema and lifecycle limits are maintained in 02_SYSTEM_ARCHITECTURE.md.

## Key vault and live model metadata — 2026-10-26

Provider credentials now live as Windows-DPAPI ciphertext in PostgreSQL; model discovery reads that vault and calls only official model-list endpoints. A separate provider_models table stores allowlisted non-secret metadata with owner scope inherited through its provider FK. Existing runtime/SQLite grants and key resolution are preserved. Dynamic metadata/Settings comparison is implemented; unrestricted model execution, account quota verification and inference latency benchmarks are not implied. Full schema, source provenance, importer/discovery commands and concurrency semantics are maintained in 02_SYSTEM_ARCHITECTURE.md.

## PostgreSQL development boundary — 2026-10-26

The workbench now mounts a separate owner-controlled PostgreSQL provider catalogue. Detailed table/column definitions, migration behavior and transition limits are maintained in `02_SYSTEM_ARCHITECTURE.md`; authenticated routes are in `07_API_AND_EVENTS.md`. The first business table is model_providers, with a technical checksummed migration ledger. Existing SQLite sessions, tasks and policy remain authoritative and intact. Catalogue edits are non-secret metadata only; they never issue paid calls or alter approved model connections. Models/credential references/execution bindings follow as individually completed vertical slices. See project memory for actual verification evidence.

## Runner status and task observations — 2026-10-24

The hidden runner publishes its local status file as best-effort telemetry. Windows readers can temporarily deny atomic replacement. Status publication retries only the same file replacement for a bounded 185 ms, retains the last complete JSON on failure, removes its temporary file where possible, and emits the allowlisted `runner.status.failed` operational event. It never retries a model request or restarts a coding job. Dispatcher errors and work authorization retain their existing behavior.

Explicit scoped `GET /v1/coding-tasks/{task}` reads can include optional `diagnostics`: server observation time, durable task update time, next eligible dispatch time, project worker-contact state and contact age. These are observations, not proof of a live OS process. `never_seen`, `recent`, `in_progress` and `stale` come from the canonical runner-contact lease logic. Old hosts without this field remain supported. Submission, cancellation, lookup and conversation command receipts exclude these changing observations so their idempotent responses remain stable. No new credential scopes, command routes, database fields or model-call grants are introduced.

The coding inspector shows the latest observation and directs the operator to inspect worker logs or required review. Refresh only reads status. It does not replay work, restart the runner or renew permissions. Existing session/task selection guards prevent a late response from replacing a different selected task.


## Reviewed source delivery — 2026-10-24

The standalone app uses `SourceDeliveryClient` and a narrow native transport to a host-owned `SourceDelivery` adapter. That adapter reuses the canonical `Delivery.preview/prepare/apply` implementation; it does not copy the source writer. Only an owner controller can review, confirm, reconcile or withdraw delivery intents. Jarvis can delegate coding in the background, but its coding-agent credential cannot approve source promotion.

A completed coding task identifies the exact run and registered source target. Preview checks protected-test evidence, tested input hashes, current snapshot diff and unchanged source baseline. It reads the target without granting source write. The review binds the canonical manifest, source destination, caller credential, project policy version and mode. Confirmation compares that fingerprint again in a database transaction. If necessary it explicitly adds only the selected source resource to the current project policy (preserving mode and existing resources), then creates the canonical source-write task. Changing policy invalidates older coding connection approvals; the review UI discloses this consequence. The source grant remains until separately revoked through project permissions.

The existing project-scoped worker tick dispatches only delivery tasks marked by the reviewed handoff event. Ask mode retains exact-action approval; full mode still requires the separate delivery confirmation. Waiting approval does not prevent the project's coding/assignment lane from progressing. No model calls are involved in source delivery. Uncertain, interrupted, failed and partially applied writes are never automatically replayed. The canonical journal preserves changed originals and records per-file progress; delivery is not an atomic multi-file transaction or automatic rollback.

Stable request IDs recover admissions even when a response is lost. The renderer saves only target, review fingerprint and request ID before sending confirmation. Reconciliation reads the original admission. Withdrawal serializes with confirmation: it durably prevents late admission when none exists, or returns an already admitted task without cancelling or replaying it. A corrupt browser recovery record blocks new delivery actions rather than guessing a new identity.

There is no database migration: canonical tasks, task_requests, approvals, execution_attempts and events remain authoritative. New event kinds are `coding_delivery.queued`, `coding_delivery.withdrawn`, and a review-fingerprint-bound `coding_delivery.reviewed:<sha256>`. Evidence stays in the existing evidence directory. No commits, Git staging, publishing, deployment, deletion propagation or automatic source merges are performed. This delivery is bounded to 1..10 changed files and the existing 128 KB canonical plan limit. A new task against source modified by a previous delivery needs a fresh reviewed snapshot/continuation; automatic rebasing is not introduced.

Delivery/build exclusion is symmetric across workers: check/claim is transactional, and the canonical scheduler busy guard includes running handoff-marked source deliveries. Waiting approval remains non-executing and does not block unrelated coding-lane progress.


## Trusted selected TypeScript validation — 2026-10-24
The existing host-reviewed Node/TypeScript toolchain can now be advertised for a newly prepared project as `node-typescript-selected-v1`. Node and compiler executable hashes/version identities are bound to activation and restored through the canonical registry; the worker checks secondary compiler bindings before execution. The owner selects the runtime and exact protected Node test paths. Activation still starts no work or model call and grants only snapshot access.

This preset requires selected `src/**/*.ts` source and a selected ESM `package.json`. A fixed host driver generates `.skyra-typecheck.json` exclusively inside the disposable execution snapshot, with strict checking, no emit, NodeNext module semantics and no ambient type packages. The reserved filename is rejected case-insensitively in source admission to this preset. The driver runs the pinned compiler first and only runs protected Node tests if compilation succeeds. It does not run package scripts, use project tsconfig, install dependencies or copy generated configuration into source/persistent snapshots. Owner review explicitly discloses those choices. Native Windows execution retains the existing job-object cleanup, cancellation, timeout and output limits; it runs with the current Windows account and is not OS isolation.

The runtime is an additive JSON configuration kind, not a new database schema or duplicated execution engine. Legacy Python, fixed Node-test and earlier node-typescript-v1 scaffold profiles remain supported. No renderer build/route changes are required: the existing native activation inspector displays the server runtime catalogue and reviewed command/toolchain. This preset validates dependency-free selected TypeScript ESM; it is not a universal npm/framework/Playwright build environment or proof of complete dependency hermeticity.

### Next dependency/build layer
Keep five separate manifests: approved execution source tree, model context selection, protected verification inputs, immutable dependency artifacts, and trusted tool commands. Do not put node_modules or an entire repository into model context. Review lockfile/package-manager identity and resolve local Skyra artifacts by exact hashes; never silently substitute unpublished registry packages or overwrite workspace configuration. Dependency provisioning should use the pinned package manager and frozen lockfile in disposable execution state, prefer an approved offline cache, and request network authority only when necessary. Repository lifecycle/build hooks need separate explicit review; disabling them can make some packages unusable and must not be reported as a successful build.

Then add reviewed build/typecheck/browser-test adapters with durable attempt identity, input/dependency hashes, real exit status, bounded logs and confirmed process-tree cleanup. Playwright needs a separately reviewed browser/runtime cache, base-URL/environment scope and private credential/artifact handling. No automatic retry after uncertain effects and no Git publishing are introduced. Only after these execution paths pass should the agent resume meaningful E2E product tasks with independent review and an authorized model-call budget. Source continuation/review remains necessary between delivered generations.

## Fixed-JSON model observation flow

Explicitly approved host probe manifest → reservation journal → one official provider request per reserved entry → bounded sanitized terminal report → host-only import → PostgreSQL model_probe_observations → owner-scoped model catalogue → Windows comparison controls. Imports never execute inference. Storage capacity is not permission to make more calls. This pilot consumed four calls. The table stores client elapsed observations, not coding benchmarks or pricing evidence. See 02_SYSTEM_ARCHITECTURE.md for fields and 06_PROJECT_MEMORY.md for actual results.

## Review surfaces

Conversation result → scoped TaskEvidence → Overview / Changes / Checks / Application. InspectorPane controls only local layout width; Review controls file filter and diff preferences. The original task prompt and exact technical records remain available in disclosures. Historical proposal rendering consumes the already verified bundle. Live acceptance and source-application authority stay on the existing reviewed paths. See 02_SYSTEM_ARCHITECTURE.md and 04_DESIGN_SYSTEM.md for behavior and 06_PROJECT_MEMORY.md for actual verification.

## Local review reader

Selected captured/proposed file → bounded syntax worker → exact-text token verification → React spans. Unsupported or failed input stays plain text. Grammar code runs in a separate origin-local worker with a1.5-second deadline and is never sent to a model. File and displayed edit-region navigation change only the view; proposal approval and source application retain their existing host-bound identities. Dependency notices are bundled in Settings. See02_SYSTEM_ARCHITECTURE.md for limits and06_PROJECT_MEMORY.md for evidence.

## Project opening and authorization

Windows Browse → owner-bound native folder selection → directory-identity preview → explicit registration/open-chat request → atomic bookmark + conversation receipt → selected chat (no setup wizard). Stable local intent survives uncertain responses; the server reuses the original conversation. Existing project policies and histories are preserved. Project-management and machine-control follow-ups are tracked in05_PROJECT_TASKS.md; see02_SYSTEM_ARCHITECTURE.md for boundaries.


### Request-guided project evidence

Normal Chat captures bounded, read-only source/comment excerpts and local Git evidence from the registered project. Selection uses request terms, matching content/path relevance and directory diversity; it must not inject client vocabulary or prefer named architecture components, languages, service directories or production files over tests. Shared monorepo packages remain eligible. Matching related lines derive from the request itself.

This deterministic retrieval supplies evidence to the model; it is not an autonomous reasoning/tool loop. A governed model-driven search/read/history loop is still required for iterative investigation beyond the initial evidence budget. The response must distinguish inspected evidence from inference and disclose limits. No remote fetch, source writes or external inference occurs during local inspection tests.


## Local document-reading skill - 2026-10-28

Shared implementation: packages/file-skills, skill document-reading. Both Skyra Code
and Jarvis load the same maintained guidance; FileTools is the reusable authorized
boundary. Jarvis's ordinary UI does not yet upload/read documents automatically.
Skyra Code normal chat can list/read PDF, DOCX, XLSX and PPTX in the registered folder
or uploaded attachments. Directory search remains text-only and says so in the protocol.
No client names, integration IDs or project-specific paths are encoded in the skill.

The host supplies SKYRA_FILE_READER_PYTHON, an absolute trusted interpreter. The local
development launcher uses .runtime/document-reader-env/Scripts/python.exe when present.
A missing interpreter/dependency fails with a safe capability error, not fabricated text.
Create an isolated venv; install packages/file-skills/documents-requirements.txt; install
the shared package/wheel with --no-deps. Do not install parser extras into the provider
runtime. MarkItDown 0.1.9 was evaluated but not selected: its broad Office installation
adds ONNX/pandas and flattened Markdown loses useful source provenance. Thin adapters use
pypdf 6.21.3, python-docx 1.2.0, openpyxl 3.1.5 and python-pptx 1.0.2 directly.
All resolved dependency versions used in local verification are pinned in the requirements file.

Original bytes remain hash-verified with the existing attachment ownership/storage
layout; no new database table or schema migration. Upload completion validates type
signature and bounded Office ZIP structure, not successful extraction. Read invokes
an isolated -I Python worker over bounded stdin/stdout. No source paths, URLs or model
commands are worker arguments. Windows Job Object limits process memory to 512 MiB
and CPU time to 10 seconds; parent deadline is 15 seconds. The worker blocks socket and
subprocess audit events. These are resource/defense controls, not a full OS sandbox.
Parser code remains trusted; dependencies need ongoing security maintenance.

Limits: 1 MiB input, 2,000 archive entries, 16 MiB expanded archive total, 4 MiB per
entry, compression-ratio guard, 500 extracted units, 100 PDF pages/slides, 20 sheets,
2,000 rows/100 columns per sheet. Traversal/duplicate/encrypted archive entries, XML
DTD/entities, macros/embeddings/ActiveX and external non-hyperlink relationships are
rejected. Hyperlinks remain inert; there is no remote conversion or resource refresh.
Secrets are redacted before evidence enters chat/model context; redaction is defense
in depth and cannot guarantee detection of every sensitive value in arbitrary documents.

PDF: embedded text with real page/text-line locators; blank/image-only pages explicitly
warn that OCR may be needed. Word: body block/paragraph/table-cell locators, no invented
page numbers. Excel: sheet/cell values and formula text, never formula evaluation.
PowerPoint: slide/shape/table-cell text. Layout, charts, images, grouped shapes, notes,
headers/footers and tracked changes are not fully interpreted. Legacy Office, encrypted
PDF, OCR, image understanding and media remain unavailable.

The existing read start_line/max_lines arguments select extracted units for documents;
results state line_basis and return unit locators, warnings, hashes and partial flags.
The transcript shows extraction warnings alongside evidence. Document previews show an
honest local extraction notice instead of binary-decoded text or a fake rendered preview.
No provider calls are required for parser tests or scripted local chat acceptance.


## Local image OCR extension - 2026-10-28

The explicit image-text-reading skill reuses the same authorized FileTools boundary
and isolated worker for PNG/JPG/JPEG project files and conversation attachments.
Tesseract is host-selected through SKYRA_OCR_EXECUTABLE; the development launcher
uses the existing C:/Program Files/Tesseract-OCR/tesseract.exe when available. No
installation, cloud inference, model download or document URL fetching is involved.
Tesseract 5.4.0.20240606 and installed eng data were functionally verified locally;
this does not certify their native dependencies as vulnerability-free or approve their
redistribution. Review/update native distribution and licenses before product release.

Pillow 13.0.0 verifies PNG/JPEG format, single-frame and 4-million-pixel ceiling,
applies EXIF orientation, strips metadata and sends normalized RGB PNG over stdin.
The only allowed subprocess is the exact fixed Tesseract command: stdin/stdout,
English language, psm 6 and TSV output, with a trusted executable-directory cwd.
There is no user-supplied command, executable, file path, language or config flag.
OCR has an 8-second deadline within the 15-second worker deadline. The Windows job
also limits combined job memory to 512 MiB and kills child processes on job close.
Process limits/audit restrictions are defense controls, not a full OS sandbox.

OCR units retain image-relative pixel boxes after orientation and engine confidence.
Recognized lines pass through the shared redactor before chat/model context. Confidence
is not proof and OCR can misread sensitive text, so redaction is not a confidentiality
guarantee. Results explicitly state English-only recognition and no semantic image,
chart, object, color or design interpretation. No recognized text is not proof of no
text. Image-only PDF OCR still needs a separately verified page rendering adapter.
Animation, SVG, TIFF, GIF and media remain unsupported. Existing 1 MiB source/upload
limit, caller ownership, immutable turn context and byte hashes remain unchanged.

References evaluated: https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html
and https://pillow.readthedocs.io/en/stable/reference/Image.html .


## Named-file search and scanned PDFs - 2026-10-28

files.search_text now searches bounded extracted units of exact authorized PDF/Office
or PNG/JPEG paths. AttachmentStore.search_text uses the same reader; canonical chat
search dispatch distinguishes directories from named files using the authorized path
boundary. Directory search remains text-only. Matches retain file hash, extracted
unit index and real document/OCR locator. Secret lines are omitted and output remains
bounded. units_searched counts examined units; units_available describes extracted
coverage. A partial no-hit result is never proof of absence. No persistent content
cache or global file index was added; authorization/hashes are checked on every read.

Digital PDF text remains preferred. For pages without embedded text, the isolated
worker can use pinned pypdfium2 5.14.0 / PDFium 156.0.8076.0 and existing English
Tesseract. Only prebuilt binary wheels were installed in the separate reader venv.
PDFium runs inside the existing resource-limited process, not in concurrent worker
threads. The adapter never initializes a JavaScript/form environment and disables
annotation drawing. Catalog open/additional actions, JavaScript name trees, embedded
files, encrypted PDFs and page additional actions are refused by the PDF reader.
This is not a full PDF sanitizer or OS sandbox; native dependencies require maintenance.

At most two image-only pages are OCR-processed per extraction. Each render is capped
to a maximum side of 1800 pixels and four million pixels total; page dimensions must
be finite and no more than 20000 PDF points. OCR has a three-second per-page timeout,
within the existing worker deadline/CPU/job-memory ceilings. Native bitmaps, pages
and documents are explicitly closed. Skipped/failed/unconfigured OCR pages mark the
result partial. The first two eligible pages are selected; later-page selection is
not yet exposed. Mixed pages with embedded text do not undergo image-region OCR.
Pixel citations refer to rendered images, not original PDF point coordinates.

The transcript renders document search as readable cited regions plus warnings and
coverage, not raw JSON. OCR text remains escaped. Existing read/upload APIs, SQLite
schema 21, ownership, cancellation, model-call limits and source immutability remain.
No online model request is needed to test parsers; native acceptance uses a scripted
provider and generated PDF. Live-model reasoning quality is a separate evaluation.

Upstream API evaluated: https://pypdfium2.readthedocs.io/en/stable/python_api.html .
The installed distribution includes PDFium/wrapper third-party license notices;
retain/review those when preparing a product installer. No package publishing occurred.


## Maintained folder and dependency policy - 2026-10-28

The existing top-level layout is retained; no framework/language rewrite is justified
by the review so far. A folder convention alone does not prove SOLID or security.
Current responsibilities:

```text
skyra-coding-agent/
  apps/desktop/                  Windows React/Tauri application
    src/                         presentation and interaction state
    src-tauri/                   native commands/capabilities, private transport
    tests/                       browser/native acceptance and synthetic fixtures
  services/coding/src/skyra_coding_service/
                                 authenticated application orchestration/adapters
    migrations/                  explicit PostgreSQL migrations
  packages/client/               reusable validated TypeScript service client
  packages/protocol/             shared protocol definitions
  packages/native-transport/     narrowly allowlisted Rust transport
  packages/file-skills/          reusable guidance/readers/private parser workers
  tests/                         domain/contract/integration/security verification
  tools/                         development/bootstrap/migration/audit entrypoints
  docs/                          maintained initial docs plus architecture
  .runtime/                      ignored disposable build/test/audit evidence
```

Canonical user state is application-owned private storage, not .runtime or a selected
project folder. PostgreSQL provider/settings metadata and SQLite canonical history
remain separate intentional current stores. Do not duplicate chat history while
extracting the engine. Sibling Jarvis core imports are a documented transitional
coupling; remove them through the standalone phase with migration/compatibility tests,
not by copying source or creating a second coordinator.

Frontend target organization (proposed; create as features are migrated):
`src/features/{projects,chat,settings,review}` for feature views/hooks/state;
`src/components` for genuinely shared UI; `src/lib` for pure helpers;
existing validated packages/client for service contracts; one branding token source.
Keep App as shell/composition and useWorkbench as a coordinator of smaller scoped
hooks, not a growing collection of unrelated behavior. Current sizes are 761/836 lines;
these are review signals, not arbitrary line-count failures. Extract one tested feature
at a time, preserving request journals, ownership, history anchors and native routes.

Backend dependency direction: UI -> validated client -> native transport -> authenticated
service -> application/domain ports -> persistence/provider/filesystem/runner adapters.
Skill guidance never bypasses policy or calls a shell. Routers validate/authorize and
map results; application services own use cases; repositories own parameterized storage
operations/transactions. Share abstractions only when real consumers need them.

The future independent runtime package is a migration destination, not an already
implemented folder. Add it only when moving the single canonical engine, and test both
Skyra Code and Jarvis against the same contracts. Pure skills/readers remain packages;
long-running orchestration is the service. Do not create a microservice for every helper.

Tests should become clearly grouped unit/contract/integration/security suites as the
related slices are changed; do not duplicate or mass-relocate historical fixtures just
to make a tree look clean. Preserve real browser/native acceptance separately. No empty
future feature folders, per-task Markdown files or client-specific fixtures.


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


## Explicit physical PDF page windows - 2026-10-28

The shared DocumentReader/FileTools read and search operations accept optional paired
start_page and max_pages for PDFs only. start_page is a 1-based physical page number,
1..1000000; max_pages is 1 or 2. Both are required when either is supplied; booleans,
null model fields, invalid ranges and non-PDF requests fail closed. Defaults preserve
legacy bounded extraction (up to 100 text pages/two OCR pages), not unrestricted reading.
No new HTTP route, native capability, database table or file-storage limit was added.

Worker page selection occurs before text extraction/OCR. Later windows retain physical
page numbers in text and rendered OCR locators. A window outside the PDF yields empty
evidence with explicit warnings and null examined start/end; it never reads page 1 as
fallback. The same 1 MiB input, 500-unit, pixel, CPU/memory and subprocess deadlines apply.
The two-page OCR ceiling is now per explicitly selected request rather than a permanent
barrier to later pages. Mixed text/image regions still require separate future work.

Results include page_window: total_pages, requested_start_page/requested_max_pages,
actual start_page/end_page, pages_examined, window_complete and next_page. The parent
validates metadata shape, primitive types, requested scope, order/contiguity and page
bounds before accepting it. window_complete describes only bounded selected-window
extraction; global truncated remains true when other pages are outside that evidence.
No-hit/empty OCR results remain uncertain; pixel coordinates are rendered-image pixels.
Search extracted_line values are local to the window: follow-up read must repeat the
same page window. next_page identifies an available continuation or skipped OCR page.

The canonical model decision schema adds optional start_page/max_pages on read/search
only, retaining the existing required fields for compatibility. The instruction/schema
checksum changes, so old frozen turns cannot be silently regenerated under a new protocol.
No-progress identity includes the effective page window; requesting another page is
progress, while repeating the same window still stops. Actor/provider/file revalidation,
original hashes, redaction, four-call cap and uncertain-dispatch rules remain unchanged.
Source and attachment paths share the same reader; Jarvis guidance loads identical skills.
No UI setup wizard is required: ask about a physical PDF page in ordinary project chat.

Remaining navigation: sheet/range/table operations, structured data queries, efficient
long-document caching and broader mixed-layout/region understanding. Current tests use
scripted providers, not a new live model compatibility/quality benchmark.


### Shared spreadsheet navigation - 2026-10-28

`skyra_file_skills.spreadsheet` owns A1 selection, bounded extraction and workbook metadata validation. DocumentReader delegates format behavior; FileTools and attachment storage retain their existing authorization and identity checks. Investigation canonicalizes selectors before dispatch and persistence. This is one reusable reader, not separate Jarvis/Code implementations. Native and synthetic acceptance details are recorded in project memory.


### Structured JSON reader - 2026-10-28

Shared `structured.py` owns bounded JSON parsing, pointer selection, subtree redaction and evidence formatting. FileTools and AttachmentStore retain authority/storage responsibilities; investigation owns model decisions, scope persistence and call limits. No duplicated format reader, database schema or new runtime dependency. YAML/XML/CSV parsing and named spreadsheet tables remain in the active file-navigation phase.


### CSV reader boundary - 2026-10-28

`csv_reader.py` owns explicit dialect/record/column normalization, bounded standard-library parsing and safe evidence formatting. Existing FileTools and attachment ownership checks surround the shared adapter; investigation retains normalized selection in request identity and canonical history. No parallel chat history, duplicated Jarvis reader or new table.


### Shared XML adapter - 2026-10-28

`xml_reader.py` owns bounded safe parsing, ordinal child selection, ancestor protection and evidence formatting. FileTools/AttachmentStore retain scope and original-byte ownership, and investigation stores exact xml_path with canonical tool results. No duplicate Jarvis parser, new table or extra runtime dependency. Ordinary Jarvis UI invocation and structured YAML remain pending.


### Complete structured-reader routing - 2026-10-28

selection_tools.py consolidates fixed JSON/CSV/XML/YAML dispatch for sources and attachments. yaml_reader.py owns bounded event/node reading without constructors; table_catalogue.py owns named-table relationship discovery and metadata validation. Neither layer owns chat sessions, provider dispatch, permissions or storage. Existing documents/rules/API/tasks/memory remain the maintained sources of truth.


### Submission journal and file lifecycle boundaries - 2026-10-28

chatJournal.ts owns bounded saved-intent validation/CAS; useWorkbench orchestrates admission/recovery without replacing canonical history. imagePreview.ts owns raster header bounds, attachments.ts owns local payload/hash/upload operations, AttachmentInput owns capture/preview UI. ChatFiles and chatFileService separate inline catalogue UI from scoped metadata/chunk decoding and whole-file verification. Server AttachmentStore retains ownership/hash/removal authority; native transport allows only fixed bounded routes. Full orphan collection and encrypted-original migration remain open.

### Host-owned ordinary chat - 2026-10-29

chat_dispatch.py owns bounded worker scheduling and fixed start/status/stop API installation over canonical model_turns. useWorkbench.ts owns view-scoped state, saved-intent recovery and selected-turn controls; chatExecution.ts owns typed fixed-route decoding; ConnectionStatus.tsx observes local health/device offline separately. The native transport exposes only fixed bounded dispatch routes. The legacy trusted HTTP generation contract remains for compatibility but is not callable from the renderer. No new table or alternate history store was added. True host-restart reconciliation, provider-specific failure taxonomy and fairness beyond FIFO caps remain open.

### Reviewed cleanup boundary - 2026-10-29

attachment_cleanup.py owns eligibility, bounded review fingerprints, transactional tombstones and verified physical deletion. AttachmentStore remains the canonical ownership/content boundary. attachments_api exposes only fixed controller-scoped preview/apply routes; attachmentCleanup.ts validates their projections and receipts; ChatFiles renders explicit review/confirmation. No automatic scheduler, new table, arbitrary path or parser copy was introduced.

### Response outcome projection modules - 2026-10-29

chat_dispatch.responses reads canonical turn states for bounded owned message IDs through fixed parameter-only SQL. responseHistory.ts validates the projection; useResponseHistory.ts owns scope-bound observation and terminal caching; ResponseOutcome.tsx owns flat outcome text and exact-turn Stop for unobserved execution; Transcript places outcomes after recorded activity and reports layout changes through the existing anchor preservation callback. These modules do not own provider calls, message persistence or account credentials. The native route is classified as a read despite its bounded JSON POST body.

### Reusable Document Agent boundaries - 2026-10-29

packages/file-skills remains the shared wheel. document_agent/client.py owns path-free calls and artifact/result manifests; document_agent/worker.py owns the fixed private operation router and resource/audit restrictions. formats/word/inspect.py owns bounded declared-style/structure extraction and sanitized Markdown; formats/word/author.py owns validated DOCX creation and exact-hash plain-paragraph edits. skills/document-agent/SKILL.md supplies workflow guidance and explicitly requires a host adapter. Existing read-only file tools remain unchanged. The isolated parser environment receives the locally built wheel; no application environment or sibling project source is rewritten. Renderer, artifact store and MCP are separate pending adapters, not implicit side effects of loading the skill.


### Native rendering adapter boundary - 2026-10-29

DocumentAgent optionally delegates render/PDF conversion to document_agent/rendering.py. That module owns host-pinned runtime validation, canonical request hashing, parent-owned temporary lifetime and response/artifact bounds. render_worker.py owns strict package admission, a fresh hardened Office profile, fixed local export, PDF validation/font metadata and bounded PDFium rasterization. worker_limits.py accepts validated profiles while preserving existing extraction defaults. Native helper windows are hidden. New document theme alignment is confined to formats/word/author.py creation; original edits preserve existing themes. Neither renderer owns filesystem publication, model calls, session history or MCP. Persistent artifact/job storage, templates and product adapters remain explicit next layers.


### Artifact lifecycle boundary - 2026-10-29

DocumentArtifactStore is a host SDK in document_agent/artifacts.py, sharing existing Artifact/DocumentResult/RenderResult contracts. It owns immutable bundle publication, fixed filenames, integrity receipts and explicit reuse validation. Existing LocalFiles/linked/identity helpers provide common filesystem checks; no duplicated parser was added. The caller owns authentication, project membership, non-reused permission generations, private-root ACLs and durable storage of returned handles. The engine still receives authorized bytes and returns new bytes. Jobs, host logging, PostgreSQL metadata integration, retention/encryption, MCP and chat invocation remain separate unfinished adapters.


### Bounded document job orchestration - 2026-10-29

jobs.py owns detached request preparation, fixed operation dispatch, bounded executor admission, scope checks, Stop, output withholding, metadata events and shutdown. job_journal.py owns strict local record encoding, root/file identity, atomic replacement, bounded restart scanning and exclusive OS lock lifetime. Both reuse DocumentAgent/DocumentArtifactStore; no parser, author or chat history is duplicated. Journal and artifact roots are separate trusted host configuration. Jobs persist metadata, not input documents/specs. Interrupted jobs are never automatically replayed, and file/permission faults do not become successful handles. The local SDK is not yet a product database/MCP/chat adapter.


storage_paths.py is shared only by document artifact/journal orchestration. It normalizes trusted private roots for long Windows paths while retaining existing ancestor/root/file identity validation. Rendering still uses approved bytes and its own short-lived native job root; no general project-file path authorization was relaxed.


### Optional local document MCP adapter - 2026-10-29

mcp_binding.py owns one trusted actor/project/permission snapshot, approved inputs, operation policy and bounded projections over existing jobs/artifacts. mcp_server.py owns strict Pydantic input schemas and thin official SDK low-level Server handlers, local stdio, safe flagged errors, bounded physical dispatch and explicit tracing opt-out. It does not parse/author documents, own job shutdown, accept paths/secrets, return binary bytes or implement HTTP authentication. Optional SDK import is isolated from base workers; no normal chat/host connection is silently registered. The tested separate stdio fixture is synthetic acceptance code, not a production configuration launcher.


### Conversation document input adapter - 2026-10-29

services/coding/document_inputs.py captures exact approved DOCX attachments and workspace-relative files as shared DocumentInput byte snapshots. Canonical conversation ownership and workspace identity are checked before and after reads. Opaque input IDs are conversation-scoped; changed bytes, cross-chat attachments and protected paths fail closed. It does not grant authoring, launch jobs, register model tools or create duplicate history/storage. Host permission generations, durable conversation/job links and ordinary-chat output UI remain required.


### Canonical document conversation references - 2026-10-29

ConversationDocuments in services/coding/src/skyra_coding_service/document_chats.py wraps the shared bounded DocumentJobs implementation. The trusted host injects operation authorization and a stable conversation-scoped SDK principal mapping. Canonical tool messages persist a deterministic job reference and request hash before dispatch, not document/specification contents. Status observations can be recorded idempotently; Stop and artifact metadata/download access require the same canonical conversation reference and current host permission. Binary chunks are host-only (32 KiB maximum), reauthorized before release, and never a model tool. Independent chats retain distinct jobs. No new table or parser was introduced. Production permission-generation persistence, route registration, job lifecycle ownership, model tool wiring and transcript rendering remain incomplete; this class is not automatically activated. Admission recorded before a failed dispatch is not a completed job and must not be presented as one.


### Document output HTTP and transcript boundary - 2026-10-29

The optional document_api.install_document_routes installer accepts an already trusted ConversationDocuments host service. Controller credentials and canonical conversation references gate status, Stop, artifact metadata and bounded content chunks. No public submission endpoint, actor/root/handle parameter or model-facing binary tool exists. GET status performs no history writes. Existing API middleware owns request authentication/body limits. The installer is not yet registered in local_workbench: persistent permission generations and host lifecycle must be supplied before activation. Transcript renders validated document request/status records as compact activity summaries without internal hashes or automatic claims of visual verification. Output buttons/native bridge/download UX remain pending.


### Document application host activation - 2026-10-29

DocumentHost owns one bounded worker pool and the existing private artifact/journal roots under the trusted host state directory. SDK principals are canonical conversation UUIDs; actual owner authentication is still enforced by ConversationDocuments and controller HTTP middleware. Authorization reopens Core per thread and checks canonical project ownership, conversation membership and live workspace identity. A revision hash includes owner, conversation, project, monotonic project policy version, mode and folder identity; revoke/regrant through Core.set_policy cannot revive an old revision. No new permission table was introduced. Inspect/read and owned output/status/Stop are available to the owner; create/edit/convert/render require Full policy. Ask does not silently grant authoring. This covers private application outputs, never source overwrite/deployment.

local_workbench installs the host/output routes when the configured isolated document runtime exists. App lifespan closes admission without falsely claiming physical worker termination; SDK lock lifetime is retained until work drains. Metadata callbacks persist actual queued/running/terminal status observations to canonical chat history, and restart observations are idempotent without re-execution. Callback failures are counted by the SDK. Model-facing document tool registration and native output controls remain incomplete: route activation alone does not make an ordinary prompt invoke authoring. No renderer is automatically configured.


### Model-selected document tools - 2026-10-29

The normal bounded investigation loop accepts a strict document decision envelope alongside existing read tools. document_tools.py validates create/status/artifacts requests, obtains the shared creation specification from DocumentBinding, and delegates to the application-owned ConversationDocuments service. Host identity, conversation, operation policy, request identity and artifact handles cannot be supplied by the model. Creation specifications are capped at 16 KiB; the existing 24 KiB context and four-call turn limits remain. A deterministic turn/round request ID prevents a second job on replay. Job receipts are metadata only; background completion is separate from the assistant response. Read-only/Ask authoring is denied even if a model attempts it. Existing read tools continue handling project documents; edit/convert/render/reference and native output controls are not yet registered through this chat action.

Workbench passes the installed document host to ProjectConversation. Current host capabilities are included within the bounded model payload. No private binary output is sent back as a model tool result. Compact transcript projections summarize document receipts/status/output names without showing hashes or private handles in the normal view. Provider compatibility was tested using scripted adapters, not live paid/free APIs. Existing frozen in-flight turns use a protocol/instruction digest and may require a new request after a protocol change; they are not silently resumed against changed instructions.

## Model contract and document freshness - 2026-10-30

Investigation schema now advertises the same line/string limits enforced by the validator. NVIDIA supports an explicit host-only structured_output flag; it sends response_format JSON schema with no fallback/retry, and defaults off for unverified models. Synthetic acceptance opts in. Before subsequent model rounds, owned document receipts gain current_status from the scoped document service. The original receipt and canonical history remain unchanged; no binary/artifact content is implicitly added. Fresh status is an observation, not completion of the user's requested workflow.

## Shared document contracts and host-guided continuation - 2026-10-30

Word authoring now exposes CREATE_SCHEMA and EDIT_SCHEMA from the reusable file-skills package. MCP capabilities include the relevant schemas, and the coding decision schema references the same definitions. Authoring validation is a shared pure function used before constructing Word output and before DocumentJobRequest admission. JSON Schema describes field/type/range limits; runtime checks still enforce matching table columns and aggregate text/run/cell budgets.

Normal-chat submission results include next_actions with exact owned job references for artifact inspection, Markdown conversion and bounded reference reading. These are navigation suggestions, never implicit execution or completion receipts. Every subsequent action passes existing scope/policy/Stop/source-identity checks. Canonical submission receipts and public SDK job status projections are unchanged. Current status remains separately refreshed before each model round.

The normal provider factory enables JSON-schema output only for the NVIDIA Nemotron Ultra model whose transport capability was verified in the bounded synthetic trial. Other models retain prior defaults and explicit host settings remain authoritative. Schema compatibility is not a model quality or free-tier guarantee.

## Native document failure propagation - 2026-10-30

The SDK now uses NativeRenderError with a fixed code allowlist shared by the native worker, parent adapter and job journal. Only typed failures during convert/render execution can become renderer-specific failed-job codes. Permission/publication failures keep their existing classification; untyped, forged or unrelated-operation errors remain generic. Raw exception text and paths are never persisted as the failure reason. Existing journal fields remain; recognized failure values expand additively. Upgrade SDK consumers together: older journal validators can reject new codes rather than misinterpret them.

The desktop maps fixed codes to fixed messages in both document outputs and saved activity. Unknown codes use generic copy; exception/provider/document strings are never displayed. Failed outputs have no Save controls. Existing status payloads without a failure field remain compatible.

Native environment comparison did not identify a cause: both original filtered environment and an experimental profile-path allowlist produced valid PDFs. No environment expansion or timeout/resource relaxation was adopted. Startup/conversion reliability remains an acceptance concern.

## Bounded normal-chat response correction - 2026-10-30

Project investigation permits one format correction after a known completed provider response fails strict decision validation. It consumes a later round within the existing four-call turn limit; it is not a transport retry, fallback provider, replay or extra allowance. Invalid JSON is never partially parsed/executed, and validators do not coerce fields. Parseable unsupported actions/authority fields and oversized/non-text responses remain non-repairable. A second malformed response or final-round failure ends with a fixed unverified-result explanation.

Correction context contains a fixed validation hint, not the rejected reply or exception text. Existing evidence and owned document jobs remain; authorization/folder/Stop checks run again before each round. Canonical correction records contain only turn, round, fixed phase/reason and remaining call count. The desktop renders compact observable progress rather than private model reasoning or generic saved-record panels.

ProjectConversation now keeps validated failure-usage observations in a per-generate ContextVar snapshot and restores them to the existing model-turn usage column if shared-runtime failure finalization discarded them. Scope is checked against actor/turn; snapshots reset in finally and are not shared across chats. Unknown counts remain unknown. This is not an atomic billing ledger or crash-proof provider charge reconciliation, and the shared Jarvis runtime/source was not modified.


## Document identity and uncertain admission - 2026-11-04

Normal-chat document submissions use a versioned identity derived from the turn and the prepared request fingerprint (operation, captured source bytes, name, canonical specification and target). Repeating identical work within the same turn reuses its recorded job. Changed source bytes, changed specifications and new turns remain distinct; there is no fuzzy semantic merging. Existing completed job references remain valid. Pending investigations retain their instruction checksum checks.

A canonical admission intent with an unavailable execution journal is not replayed. The service returns a fixed document_admission_unconfirmed observation without starting replacement work. Failed, cancelled and interrupted receipts carry no automatic next-action hints. Known document requests and status polls may repeat within the existing four-call turn limit; identical invalid requests still stop for lack of progress. Scope, revision, permission and Stop checks remain authoritative on reuse.

History presents reused work as an observation of the existing job, preserves failure tone, and deduplicates outputs by job ID. Unconfirmed admission cannot imply completion or expose raw exceptions. No database schema or public successful SDK status contract changed.


## Final document execution-status guard - 2026-11-04

Normal-chat final answers now re-observe owned document jobs after the provider returns and before accepting its answer. Jobs referenced by tool receipts or pending source dependencies are deduplicated. Current scoped status, rather than submission state or the model's prose, determines whether processing is complete. Queued/running, failed, cancelled/interrupted, missing artifacts, uncertain admission and unavailable scope withhold the model's answer in favor of fixed incomplete-status text. No worker is restarted, no extra model call occurs and no wait is added. A final fresh turn/folder check still applies.

The guard is a processing-status boundary, not semantic task verification. A completed job with artifacts does not prove document quality, factual grounding, visual correctness, conversion quality or fulfillment of every user requirement. Ordinary file answers are unaffected. Invalid document attempts repaired by subsequent successful work do not permanently poison the answer; unresolved uncertain admissions remain explicitly unconfirmed. No schema, frontend contract, database table or native bridge change is introduced.


## Goal-driven specialist agents - 2026-11-04 (target)

Authoritative plan: docs/05_PROJECT_TASKS.md, Authoritative agent delivery plan - 2026-11-04. Product requirements are in 01; runtime/folder/storage boundaries in 02; implementation rules in 03; normal-chat UX in 04; target contracts in 07; acceptance in 08; trust/operations in 09. These planned capabilities are not marked implemented.

Skyra Code becomes a standalone desktop plus headless coding agent; Jarvis orchestrates it and other role-scoped capabilities through authenticated APIs. One durable governed loop and canonical history serves coding, review, testing and later research/document/management roles. Do not duplicate engines or create a repository/database/service per role. Online providers first; local models later. Next priority is goal/acceptance state plus ordinary-chat file changes, then build/test/review/repair, supervised E2E Suite dogfooding, durable autonomy and independent Jarvis-connected packaging. Reuse existing skills and boundaries; preserve current state and no-stage/no-commit/no-push constraints.


## Initial agent goal/plan implementation - 2026-11-04

services/coding/src/skyra_coding_service/goal_plan.py owns bounded proposal validation and host-owned identity/state projection. investigation.py integrates one proposed plan into canonical result history and preserves agent_goal within subsequent turn context. The desktop displays a validated compact proposal summary; final answers keep an explicit unverified notice. No new persistence, command authority or sibling runtime changes. The larger agent plan remains authoritative in docs/05_PROJECT_TASKS.md; Phase A is partial until cross-turn continuation and evidence lifecycle are implemented.


## Continued goals and proposed source replacements - 2026-11-05

Goal-plan discovery/recall/provenance remains in goal_plan.py; normal-chat integration is in project_chat.py/investigation.py. code_proposal.py owns pure read-only exact replacement preparation using shared LocalFiles. Canonical messages store both proposal types; no separate database. Transcript presents validated recalled steps/checks and before/replacement snippets. Same four-call/context limits, source invalidation, permissions and Stop gates apply. Next work is governed approval/application and independent build/test/repair, not an untested direct-write shortcut.


## 2026-11-05 — Owner-reviewed snapshot verification

Chat proposal -> inline controller review -> explicit native consent -> atomic canonical run/assignment/approval -> guarded registered snapshot worker -> baseline/patch/test/diff -> compact evidence in chat. Read-only verification tool exposes confirmed observations to subsequent model turns; host completion notices distinguish pending/unconfirmed checks from snapshot success and separate source delivery. Verification UI is lazy-loaded. Closing/switching views does not cancel host assignments. No automatic source promotion, autonomous repair loop or arbitrary-project runtime admission is claimed.


## 2026-11-05 — Bounded failure feedback and correction proposals

Failed snapshot -> safe bounded diagnostic projection -> read-only verification observation -> same-turn source read -> new exact-text correction proposal. Host final-status guard states that the verification remains incomplete and any correction is unapplied/untested. A test-output location is a navigation hint, not trusted instructions, an automatic command or evidence of project-source delivery.


## 2026-11-05 — Independently verified revision snapshots

Terminal reviewed registered snapshot -> read original source -> correction proposal -> owner review/consent -> fresh private selected-file copy -> canonical baseline/patch/retest/diff -> independent evidence. The worker resolves revision copies per run without mutating the global workspace registry. All later dispatches validate private manifest and baseline bytes; a missing/changed copy requires reconciliation. Earlier receipts continue to resolve their original snapshots.


## 2026-11-05 — Reviewed project-file delivery

Verified snapshot -> separate hashed owner source review -> atomic source task/policy/approval receipt -> existing queued worker -> run-scoped canonical journalled writer -> delivery evidence -> readable chat receipt. Private revision workspaces are resolved per run at dispatch. Read-only verification observations include delivery outcome/current-file status and host completion guards; they cannot trigger source writes. Source delivery never stages, commits, pushes or deploys. Confirmed source-delivery inputs can form the next private baseline only after all selected source files match their recorded tested hashes.


## 2026-11-05 — Verified source-effect recovery

Uncertain source effect -> bounded selected-source/journal/backup inspection -> owner-reviewed hashed observation -> independent recovery evidence -> distinct tested_version/baseline_version status. Core task history stays intact. Recognized tested bytes can form a subsequent private baseline; baseline confirmation is not delivery. No source restoration, automatic retry, force outcome or new worker loop exists. The existing model observation tool exposes only safe status metadata.


### Goal manager foundation (2026-11-05)
The host now composes `GoalRuns` with canonical ProjectConversation and ChatDispatcher. Owner-approved same-chat plans carry original-request, plan-record, folder, model-settings and protocol bindings into at most three rounds/twelve calls. Canonical message records persist approval, reservations and controls; no schema migration/new table was required. Completion callbacks advance investigation only, while proposals/revised plans stop for review. Source execution/delivery/recovery remain separate existing services. GET never advances work, uncertain generation is not replayed, and desktop navigation does not own execution. Goal API is controller-only; inline goal controls, native route/client support, delegated Jarvis access and the complete coding/testing/review loop remain future work.


### Desktop goal surface (2026-11-05)
The desktop now reaches the existing manager through a strict reusable GoalClient and fixed native HTTP routes. Lazy GoalWorkspace provides inline review, explicit bounded-call consent, progress and controls. Scoped durable journals handle unknown admission/control outcomes; status polls are read-only and stale responses cannot overwrite a newer acknowledged control. A same-run Stop safely supersedes uncertain continuation. App tracks goal activity by project/chat and preserves background host execution when navigating. No new database schema or source-write path was added. Delegated Jarvis authority and the complete coding/review/testing manager are still separate pending work.


### Goal-to-verification evidence link (2026-11-05)
GoalRuns retains canonical change links independently of its investigation lifecycle and obtains a small safe summary through `goal_verification.observe` -> existing `ProposalReview.observe`. GoalClient validates summary scope/shape and GoalWorkspace displays/follows pending approved work using reads only. Verification and delivery remain existing owner-controlled services. A passed protected snapshot test, recorded delivery and full goal acceptance are distinct; the latter remains unverified. No automatic retry, approval, execution, delivery or model continuation is triggered by status polling.


### Reviewed failure correction loop (2026-11-05)
GoalFollowup reviews a canonical failed verification, admits one hash-bound owner intent and reserves the next existing goal round. The original model receives frozen safe failure context through the ordinary investigation runtime. Guarded continuation can propose a correction; the existing owner-reviewed private-revision workflow tests it without resetting failed snapshots or promoting source. Context persists across explicit pause/resume; model dispatch is blocked on drift, Stop, deadline or exhausted rounds. Lookup is read-only and withdrawal prevents delayed admission. UI and native transport expose only these bounded operations. Full unattended policy-based loops, delegated Jarvis grants and independent acceptance completion remain pending.


### Owner outcome acceptance (2026-11-05)
Owner acceptance is a terminal observation layer over the existing goal, verification and delivery services. It uses existing canonical message/event storage and the shared desktop intent journal. It never writes project files, dispatches tools or renews model budgets. owner_accepted means the owner reviewed the criteria; independent acceptance verification and unattended continuation remain future work.


### Native document rendering recovery (2026-11-05)
Resolved the native Windows renderer environment/pipe failure in the reusable FileSkills layer, so consumers receive the fix through packaged skills rather than duplicated per-app code. The desktop UI and coding-service contracts did not change for this repair. The private document worker runs the verified local wheel; development workbench imports this checkout and the configured worker runtime.


### Approved investigation recovery (2026-11-05)
Background recovery is orchestration over GoalRuns and ChatDispatcher, not a second executor. Durable authority remains in canonical approved goal/turn records. The supervisor holds no new paid-call, native execution, source-write or completion grant. Its service-owned partial goal-start index improves discovery with large chat histories. The host lifecycle starts recovery after dependencies and stops it before dispatcher shutdown.


### Owner-approved automatic failure investigation (2026-11-05)
The failure policy is a reusable orchestration capability over existing goal, verification and dispatcher services. Owner authorization and frozen failure evidence are canonical; the supervisor only triggers the shared continuation path. UI/SDK/native transport remain clients of strict scoped endpoints. Protected verification, source writes and owner acceptance remain distinct authorities. Jarvis delegation and a complete unattended execution policy are future layers, not implicit controller access.


### Scoped correction verification (2026-11-06)
Automatic correction verification is a policy layer over the shared ProposalReview/Assignments/CodingWorkflow/ReviewedFileWorker chain. It is independent of the model-call policy and source writer. A distinct internal capability is checked at review, admission, worker dispatch and native polling. Four-step graphs retain their normal payloads and add a versioned policy_guard marker. The UI is a typed client of owner-only routes; Jarvis still needs future explicit delegation. Source delivery and goal acceptance remain separately authorized. Existing worker scheduling is reused and must be configured/running; no separate executor is introduced.
