# Product requirements — Skyra Coding Agent

## Current document workflow - 2026-10-29

Normal project chat can invoke private DOCX creation, inspection/read jobs, bounded text references, exact-hash paragraph edits, conversions to Markdown/JSON and optional native PDF/render jobs. Read-only/Ask never silently author; Full permits private output creation, not source replacement. Outputs have inline status, per-job Stop and verified downloads. Windows saves require an explicit Save As selection; existing files are preserved. No model tool opens that dialog.

This is a tested document workflow slice, not completion of the coding product or all file-format authoring. XLSX/PPTX authoring, broad media/vision support, remote MCP and commercial release remain outside this slice. PDF layout is never automatically declared visually verified. Native timing/reliability, interactive Windows dialog acceptance and live-provider compatibility still need broader acceptance.

## Product flow and acceptance priority - 2026-10-28

The primary experience is select project -> new/resumed chat -> natural-language request -> actual investigation/work -> readable result and file/test evidence. Ordinary conversation must not require engineering setup forms. Settings is for configuration; concrete permissions belong at the action requiring them.

A usable agent must choose follow-up read tools, preserve the objective across messages, resolve missing evidence where possible and report uncertainty honestly. Later it must plan, edit, test and repair through this same interaction, with explicit authority and independent checks. A single generated answer based on prefetched excerpts does not meet this requirement.

The phased development, testing, security and commercial exit gates in 05_PROJECT_TASKS.md supersede older roadmap ordering. Subscription features, advertising and broad release are deferred until normal coding behavior is verified. No competitor-equivalence or security claim follows from the existing preview.

## Selected model to coding execution — 2026-10-26

An owner can register an exact discovered model and protected key slot for a project, then review selected source and a bounded model-call budget using the existing approval flow. Registration alone starts no task. Persist binding identity and restore it after restart; changed keys/configuration require a new binding and approval. Save the explicit approved connection choice per chat on this device, and display recorded model configuration in task results. No automatic model switch, retry or source promotion. Live per-model compatibility, free-account allowance and latency/quality benchmarks remain independently unverified.

## Existing-key onboarding and model comparison — 2026-10-26

Import authorized Gemini/Groq key slots as protected database records, disclose only status in Settings, and fetch provider-listed model metadata without inference. Let users compare coding models by capability, published throughput and context. Clearly label unknown account free/billing status and unmeasured latency. Existing approved project execution stays selectable; newly listed models require explicit subsequent access binding and validation. This supersedes the earlier statement that protected credential/model tables are entirely unimplemented.

## Dynamic provider setup — 2026-10-26

Users can maintain non-secret provider catalogue metadata in Settings, scoped to their authenticated owner. The initial PostgreSQL slice supports add/edit/disable and interrupted-save reconciliation. It does not yet configure API keys, models or generic runtime execution. Existing approved Gemini/Groq coding connections retain their reviewed identities/budgets. Provider-model configuration is the next table, following complete verification of this table.

## Current delivery — 2026-10-22

Implemented the reusable background coding connection and direct-client task interface. Jarvis can use a host-bound tool adapter to submit, inspect, reconcile and cancel tasks without opening a coding panel. Connections enforce owner-approved scope, model budgets, skill versions and permissions. Both review-based and explicitly full-policy unattended execution were verified on a real temporary native project. Explicit conversation commands now record requests, receipts, status and cancellation atomically; ordinary chat still does not start execution.

An internal Windows workbench now implements registered-project/session navigation, task submission, exact proposal/action review, cancellation and durable history. Arbitrary folder admission and natural-language conversation routing remain pending. The service currently runs in the existing core host and uses the existing engine; full extraction is not complete. See the architecture document for the implemented protocol and ownership boundary. No commercial model-quality or production-readiness claim follows from this service milestone.

## Product overview
An independent commercial Windows coding product, with its own application identity, projects, durable sessions and model settings. Jarvis can request the same coding capabilities through an authenticated service port. It must also run while Jarvis UI is closed. Working name only; final branding is not chosen.

## Problem
The current engine has useful supervised repair/build features but its controls live in Jarvis and development sessions are split across private databases. A dedicated product needs a coherent repository/session workflow and clear source, evidence and execution boundaries. Merely putting build forms in Jarvis does not meet this requirement.

## Goals and target users
Initially Skyra developers and the owner; later licensed teams using their own hosted or local model endpoints. Build internal products before client work. Model reasoning quality must be evaluated on accepted tasks, independent tests, correction rate, latency and total cost. UI animation or a reasoning label does not establish reasoning ability.

## MVP
Native folder selection and reviewed workspace admission; repository/session sidebar; durable streaming conversations and visible tool activity; plan/review/execute modes; selected hosted provider/model with explicit budgets; typed tools for inventory, search, read, patch and protected test execution; diffs, test evidence, cancellation and restart recovery. Preserve history, approvals and selected-file limits. No automatic staging, commits or pushes.

## Extensible capabilities
Versioned attachable skills with declared permissions and dependencies. Separate adapters for PDF, Word, spreadsheets, presentations and browser/E2E work; skill instructions alone cannot parse files or grant access. Provide original-format preservation, generated artifact review and safe write destinations. A local inference provider port must support model discovery, capability checks, context limits, cancellation and usage accounting. Hardware and model benchmarks decide useful parallelism and context size.

## Product acceptance
Run independently of the Jarvis desktop; Jarvis submits a typed task and observes its task events without editing the source itself. Every mutation has scoped authority and provenance. Session/task/tool relationships survive restart. Deliver and independently verify the E2E suite and two further internal products before claiming broad autonomous coding reliability. Commercial licensing, installer/update signing, tenant isolation, secrets management and support/export workflows are separate release gates.

## Current state
Current internal Windows preview includes the separate native workbench, explicit conversation dispatcher, reviewed folder/source/runtime/access onboarding, scoped coding tasks, approvals, protected tests and reviewed source delivery. Chat organisation supports durable titles/pins/archive, title and message-content search with anchored navigation and newest-first SQLite history; per-chat unsent drafts are a separate local WebView cache. A compact project chooser and configured-model/access details are implemented. The canonical host/runtime still depends on Jarvis core. General Ask/Plan authoring, live source comparison and a complete file editor, standalone distribution, broad skills/providers and commercial release remain incomplete. No equivalence with other coding products or blanket security guarantee is claimed.


## Reviewed local folder onboarding
The Windows workbench supports Browse or an explicit local path, a project name, directory-identity preview, explicit owner review and read-only project registration. Existing folder registrations reopen the same project. New projects support normal durable sessions, but require separately configured source snapshots, protected test profiles and scoped connections before coding. Folder selection is not permission to scan files, execute package scripts or send source to a provider. Full arbitrary-project execution onboarding remains future work.


## Direct-owner coding access review
For an already host-configured project, the desktop can now select an approved workspace, protected test profile, configured provider/model and up to 20 context paths, then approve a bounded direct-owner connection. The current interface reserves at most one model call per task, requires proposal review, uses a one-hour connection lifetime and allows a total budget of 1..64 call reservations. It does not install tools, approve arbitrary repository scripts, change project policy, start tasks, launch a runner or invoke a provider. Newly bookmarked read-only folders still require separate source admission/test/runtime/policy setup.


## Non-executing source/test preparation
Registered folders can now prepare an explicit 1..20-file UTF-8 source/test selection. The owner supplies relative paths and marks the protected test subset, reviews hashes, then approves copying into private snapshot storage. There is no recursive scan, dependency installation, model request, test execution, source write or policy/connection grant. Saved preparation history and integrity/source-freshness status support recovery. This prepares input for later runtime/test-command registration; it is not arbitrary-project execution onboarding.


## Prepared-project runtime activation
A prepared folder can now activate a reviewed native runtime/test preset, choose ask/full project permissions and grant one exact owner-owned background worker access to that project. Only already configured host Python/Node executables are offered. Presets are Python unittest and Node's built-in test runner, with selected protected paths and a 1..300-second timeout. No arbitrary executable/command or dependency installation is accepted. Activation starts no test, task or model call; a separate scoped coding connection is still required. Original-source promotion remains a separate reviewed action.


### Tested snapshot to source handoff
The Windows coding tool must distinguish passing tests in an isolated snapshot from updating the user's project. Only an owner-reviewed, fingerprint-bound source delivery may promote those changes. The user sees the real destination, diff, source-resource permission consequence, delivery status and recovery evidence. Source conflicts block overwrites; uncertain writes require inspection instead of automatic replay. The same backend adapter supports authenticated headless callers. Jarvis coding delegation alone does not imply source-write approval. Delivery never stages, commits, pushes or deploys. Subsequent source iterations require a fresh baseline/continuation until automatic rebasing is separately implemented and verified.

## Proposal file review — 2026-10-25
The owner can inspect every proposed file using captured before/after text, a unified diff or a paired split diff, and expand review into a wider native modal. Added and modified identities, line counts and final-newline differences are visible. Large line diffs fall back explicitly to full text; the owner still approves the exact complete change set. This is a proposal projection, not a live filesystem editor, automatic source delivery or selective patch acceptance. Deletion is not part of the existing patch protocol.

## Task review from saved chat — 2026-10-26
Saved submission and observed-task updates can open a read-only historical review in the existing details panel. It shows verified task status, the recorded instruction when available in the session catalogue, proposal full-file/diff review, workflow execution records and source-delivery receipts. Opening it preserves the draft, chat and current task; it does not resume or approve work. Back to current workspace returns to existing active controls. Test workflow evidence is not a per-test-case or coverage report, and successful snapshot tests are separate from source delivery.

## Evidence-based result details — 2026-10-26
A finished task can show Result details in the conversation: the recorded proposal summary, proposed file list, protected-execution verification and separate source-delivery receipts. The historical task overview uses the same presentation. These are fetched evidence projections, not new agent-written chat messages or private reasoning. Proposal text is labelled as a proposal; missing records never become an assumed pass, zero deliveries or applied source changes. Explicit read-only refresh and links open the existing Changes/Execution/Delivery sections.

## Model compatibility evidence

Users can compare saved models using separately approved small JSON response observations. Evidence must identify its time and limitation, exclude failed/stale samples from successful-response sorting and never imply coding quality or free access. Project execution continues to require an immutable model/key binding and the existing source, permission and budget review. Probe storage is independent of execution authority.

## Chat readability acceptance — 2026-10-26

Deliver borderless right-positioned user messages, left-positioned assistant responses, automatic upward history loading and a fixed composer below the latest content. Preserve reading position during incoming updates and show an explicit return-to-latest action. Provide loaded-turn hover/focus previews, keyboard/touch navigation and compact grouped activity with original evidence available. Search must still reach unloaded history and preserve drafts. Full-conversation indexing, virtualization and commercial release security remain separate milestones.

## Concise chat history requirement — 2026-10-27

Normal chat must show readable change summaries and evidence-backed status without technical result cards, repeated receipt/model metadata or duplicate terminal updates. Full file, test and delivery evidence remains accessible on demand. The compact navigation rail must retain usable wheel/keyboard/touch scrolling and history retrieval when native scrollbar chrome is hidden. Canonical history must be preserved.

### Project and conversation organization

A project has a user-selected local root and multiple independent named chats. Recent chats should expose editable titles, project identity and activity, with search and clear archive/delete semantics. Project actions should include rename, archive/restore, remove from the application, copy path and Open in Explorer. Application removal must preserve disk files. Any permanent history deletion must explain retained execution/audit dependencies. These lifecycle additions are planned and must not be presented as already delivered.

Project-scoped access remains the default. Whole-computer work is a distinct future opt-in capability with visible scope and approvals; a project Full access grant does not imply unrestricted machine access.


## Document reading capability - 2026-10-28

Normal project chat supports bounded local text extraction from digital PDF, DOCX, XLSX and PPTX through the shared document-reading skill. Users can attach these files or ask about authorized project files without source/test setup dialogs. Answers must cite real page/block/cell/slide evidence and disclose partial extraction. Visual layout, OCR, images, audio/video and legacy Office remain future capabilities. Input limit remains 1 MiB per file.


## Image OCR extension - 2026-10-28

PNG/JPEG English OCR is now a supported bounded text-reading capability when the local OCR worker is configured. It does not provide semantic image understanding. Scanned PDFs still need rendering/OCR integration.


## Document search/scanned PDFs - 2026-10-28

Exact document/attachment search now returns cited extracted matches. Image-only PDFs support bounded local English OCR on the first two eligible pages per extraction; skipped pages and uncertain recognition must be disclosed. This is not unrestricted full-document or visual understanding.


## Physical PDF page windows - 2026-10-28

Users can ask about later physical PDF pages through normal chat. The agent can select one or two pages per bounded read/search request and cite actual page evidence. Out-of-range selection must never fall back to earlier pages; selected-window coverage is distinct from full-document coverage.


### Verified bounded spreadsheet reading - 2026-10-28

For XLSX questions the agent can discover worksheet names, select later row ranges, search and reread matching cells through ordinary chat. Scope, formula text and hidden-sheet state are visible in evidence. Named Excel tables, workbook calculation, chart/image understanding and arbitrary whole-workbook conclusions remain unsupported.


### JSON field investigation - 2026-10-28

The agent can select/search JSON subtrees from project files or chat attachments and cite exact field paths, including large single-line files. Missing values, explicit nulls, redacted fields and partial evidence remain distinct. This does not add executable queries or structured YAML/XML/CSV support.


### CSV record inspection - 2026-10-28

Ordinary chat can inspect/search explicit CSV record windows and columns from project files or attachments, including quoted multiline cells. It preserves formula text without calculation and distinguishes missing from empty cells. Users/agent must state non-default delimiter or headerless input; automatic dialect inference and whole-file validation are not included.


### XML subtree inspection - 2026-10-28

Ordinary chat can read/search exact XML subtrees from project files and owned attachments, discover child paths and cite namespace-qualified evidence. Mixed content is preserved; missing/protected elements are explicit. This does not support XPath execution, XML rendering, DTD/entity evaluation, schema validation or remote inclusion.


### YAML and named Excel tables - 2026-10-28

Chat can inspect exact YAML documents/keys/indexes and identify named Excel tables before reading their actual cell ranges. Supported YAML deliberately excludes aliases, anchors, merges, duplicate/complex keys and custom/binary tags. Table metadata is bounded discovery, not execution or proof of values. Existing source-line reading remains available without structured selectors.

## Skyra Document Agent product scope - 2026-10-29

The immediate user priority is a reusable agent capability for document/media inspection, reading, creation, editing, conversion, rendering and verification across Jarvis, Skyra Code and other Skyra projects. The existing skyra-file-skills package is the shared engine boundary; do not duplicate parsers in each application or create a separate always-running process per format. A DocumentAgent workflow coordinates deterministic format tools under the calling application's model, identity and permissions. It is not a claim that an independent model or native chat integration already exists.

Reference artifacts comprise the immutable original, content.md, document.json, manifest.json and separately verified previews/assets. Markdown is a semantic text representation, not a lossless styling or round-trip format. Structured inspection must retain declared styles, colors/theme references, typography, paragraph/table/section structure, available data formats and stable source locators. Unknown/inherited/render-dependent properties must remain explicit; never infer complete appearance from extracted XML. Reuse requires original hash, engine/schema versions, options and policy identity to match. Changes or permission revocation invalidate cached evidence.

Creation uses a validated specification and versioned brand/template profile. Editing targets bounded locators with expected source/content hashes and writes a new output; it never reconstructs the original from a lossy Markdown summary. Conversion is an explicit supported input/output matrix with fidelity warnings. Every final visual deliverable needs render/inspection checks before it is described as verified. Original overwrite, arbitrary paths, network fetches, macros, plugins and paid image/video calls require independently enforced host authority.

First implementation: Word DOCX inspect, structured style/content evidence, Markdown/JSON conversion and bounded create/edit specifications. PDF rendering/export depends on a verified renderer; it is not available merely because python-docx is installed. Excel, PDF, PowerPoint and media capabilities follow independent acceptance gates. MCP exposes the same verified tool implementations; it does not supply file permissions, conversion fidelity or an autonomous reasoning engine.


## Authoritative goal-driven agent product plan - 2026-11-04 (planned)

Skyra Code is both a standalone Windows coding-agent product and a headless agent capability callable by Jarvis. Jarvis owns cross-agent coordination; Skyra Code owns coding execution. Both use the same governed runtime contracts. The desktop is an observer/controller, not the owner of a running task. Switching chats or closing a view does not cancel accepted background work. Closing the host, Windows sleep or loss of connectivity can pause execution; autonomous does not mean guaranteed continuous availability.

The initial complete product slice is: select a project -> enter a goal -> inspect evidence -> clarify material gaps -> plan -> propose changes -> approve when required -> apply -> build/test -> review -> repair -> report verified results. No mandatory technical setup wizard for ordinary chat. Detect conventions from the project, explain unsupported prerequisites only when relevant, and never hardcode client-specific reasoning.

Specialists: coding implements changes; research returns sourced findings; reviewing critiques changes; testing supplies independent execution evidence; project-document authoring maintains project artifacts through shared file skills; management tracks dependencies, blockers and milestones. Jarvis is the manager across these capabilities. Roles are configuration and capability boundaries, not six mandatory repositories, databases or microservices. ERP/payroll/billing implementation is outside this phase.

Every accepted goal has requirements, constraints, explicit deliverables and observable acceptance criteria. Missing non-critical details may become clearly labelled assumptions; missing authority or material business requirements require clarification. Success requires evidence for all required acceptance criteria. A model saying Done, a valid response, an existing file or a passed subset of tests is insufficient. Completion of document processing is separate from factual, visual and task-level acceptance.

First business evaluation: meaningful skyra-e2e-suite backlog work through ordinary Skyra Code chat, independently reviewed. Then two additional useful internal projects with different architectures. Keep client projects out of initial autonomous development acceptance. Paid product launch follows independent reliability/security gates; subscriptions and advertising do not precede a useful coding agent.


## 2026-11-05 — Failure-feedback requirements

Failure feedback must support evidence-based correction proposals in chat. Bounded test locations are navigation hints; the agent must read current source, retain the distinction between snapshot and original source, and request existing owner review before any new execution. Failure observation alone never authorizes a retry or proves a root cause.


## 2026-11-05 — Independently verified revision snapshots

A reviewed correction may be verified in a new private copy of unchanged project source after the registered snapshot has a confirmed terminal run. Previous snapshots and evidence must remain intact. Each revised proposal still needs explicit owner approval, registered runtime permissions and independent tests; a revision is not an automatic retry.


## 2026-11-05 — Reviewed project-file delivery

Ordinary-chat coding proposals now support a separate owner-approved project-file delivery after snapshot tests pass. Approval must bind the exact tested change, current source baseline and destination registration. Delivery is distinct from verification, Git actions, deployment and overall project acceptance. Read-only agent observation must distinguish pending, delivered, cancelled and uncertain effects.


## 2026-11-05 — Verified source-effect recovery

Interrupted or failed source delivery now has an owner-reviewed recovery observation. The system may verify matching tested bytes or matching baseline bytes. It must not rewrite attempt history, replay/restore source files, guess an outcome for divergent files, or call baseline confirmation a successful delivery.


### Bounded goal investigation (2026-11-05)
Skyra Code now has an owner-approved investigation manager over saved same-chat plans. A phase reserves at most three chat rounds, four model calls per round (twelve total), with a ten-minute dispatch deadline. It preserves the original request and proposed acceptance checks. It stops for proposed-change review or a revised plan; it does not grant execution/source-write authority or mark acceptance verified. Inline desktop goal approval/control UX and the broader coding/review/testing goal loop remain pending.


### Desktop goal controls (2026-11-05)
Owners can now review a saved plan inline, use the model selected in chat, approve the existing bounded investigation allowance, and monitor/pause/resume/stop it. Switching chats leaves host work running and isolates composer blocking to the relevant chat. This remains investigation-only; source changes, native execution and independently verified acceptance use their separate review flows.


### Goal verification evidence (2026-11-05)
Goals now track the existing separately approved change-verification receipts. Owners can distinguish not-requested, pending, passed, failed, unavailable and unconfirmed snapshot evidence from source delivery. Snapshot success does not satisfy all goal acceptance criteria. Stopped or expired investigations retain their proposal/evidence links; reads never approve work, run commands, deliver source or restart model calls.


### Owner-reviewed failure correction (2026-11-05)
A goal with one confirmed failed verification can now investigate the failure within its existing remaining rounds and dispatch deadline. The owner reviews and explicitly consents; the original configured model receives the failed proposal and sanitized test findings. It can propose a correction, which still needs separate verification and source-delivery approval. This is a bounded reviewed loop, not unattended acceptance or a new model allowance.


### Owner outcome acceptance (2026-11-05)
Delivered coding goals can be closed by the owner after reviewing every original acceptance criterion. This records human acceptance, not independently verified goal completion. Test success alone, a model reply, or a proposed patch cannot close the goal. Read-only/report-only goals remain outside this acceptance path.


### Native document rendering recovery (2026-11-05)
The configured Windows DOCX-to-PDF path now passes real synthetic chat-tool conversion and styled two-page PDF/preview checks. Output remains original document content and requires appropriate access; successful rendering does not automatically claim visual approval or Microsoft Word layout equivalence.


### Approved investigation recovery (2026-11-05)
Approved bounded investigations recover missed completion callbacks and undispatched planned turns while the host and PC are running, including after host restart within the original dispatch deadline. This recovery does not authorize failed-verification continuation, native tests, source writes or owner acceptance. Uncertain generating requests remain blocked for review.


### Owner-approved automatic failure investigation (2026-11-05)
An owner can opt into automatic failure investigation for a single approved goal. After a confirmed snapshot-verification failure, the host may investigate and propose a correction using the original model and remaining allowance. This grants zero additional calls and no test execution, source delivery or goal acceptance. Revocation is final for that goal; manually reviewing existing proposals remains possible.


### Scoped correction verification (2026-11-06)
An owner may grant automatic private-snapshot checking for correction proposals in one existing goal, after a confirmed failed verification establishes the trusted test profile. This requires Full access for the registered workspace and a running registered worker. The supervisor queues the existing four-step workflow; it does not create another executor. No source delivery, additional model calls or whole-goal acceptance is granted. Current scope is one proposal per correction round, at most two future proposals.
