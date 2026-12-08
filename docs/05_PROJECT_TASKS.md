# Project tasks — Skyra Coding Agent

## Current orchestration checkpoint - 2026-10-30

- [x] Canonical turn-to-document linkage and admission/Stop serialization.
- [x] Dependency waits without extra model calls, event-driven wakeup and bounded deadline.
- [x] Selected-turn cancellation, older-source isolation and independent concurrent chat chains.
- [x] Terminal source/deadline handling with no phantom dependent submission.
- [x] Waiting/readiness activity and truthful unconfirmed-cancellation notices.
- [x] Incremental validated token observations retained through Stop.
- [x] Restart reconciliation skips unchanged history and restores missing observations.
- [x] Actual-owner abrupt-exit recovery tests in both Python environments; no Windows venv-launcher false target.
- [x] Separate private office profiles and safe renderer-stage diagnostics.
- [ ] Broad native cold-start/machine acceptance, live-provider quality and full coding edit/test/repair remain release/development gates.

## Current document workflow - 2026-10-29

- [x] Host-owned document jobs with canonical ownership/policy generations and progress history.
- [x] Normal-chat create/inspect/read/edit/convert/render/status/artifact/reference/Stop dispatch.
- [x] Exact selected attachments, relative project sources and owned completed source documents.
- [x] DOCX to Markdown/JSON and optional configured PDF rendering; hash-checked paragraph edits.
- [x] Inline output status, explicit Stop, bounded downloads, safe raster previews and chat-unmount isolation.
- [x] Fixed native routes, Windows Save As command, existing-file preservation and exact-byte unit tests.
- [x] Shared download verification and bounded verified-byte cache with per-chunk authorization.
- [x] Synthetic/scripted backend, browser, native and client regressions; source scans and desktop build.
- [ ] Broader cold-start PDF reliability and interactive Windows Save As acceptance.
- [ ] Live-provider compatibility/quality under a separately authorized call budget.
- [ ] XLSX/PPTX authoring, general PDF editing and multimodal/media creation.
- [ ] Complete normal-chat coding edit/test/repair workflow and product-wide release/security/commercial gates.

Historical checkpoint lists below describe their stage at the time; this section is the current document status.


## Authoritative delivery sequence - 2026-10-28

This section is the current plan and status. It supersedes ordering, old unchecked
boxes and stale status paragraphs below. Preserve dated implementation evidence;
never infer completion from a historical checkbox. Work one substantial vertical
slice at a time: implementation, independent tests, native/chat acceptance, security
triage and updates to existing documents. No staging, commits, pushes or deployment.

### Verified baseline

- Windows project selection, saved chats/model settings and protected provider keys.
- Read-only model-directed list/search/read/local-Git tools, currently four calls per
  investigation with 24 KB context bound and durable tool evidence.
- Text/code and long-paste attachments; PDF/DOCX/XLSX/PPTX extraction; PNG/JPEG English
  OCR; exact document/attachment search and first-two-eligible-page scanned-PDF OCR.
- Legacy scoped coding proposals, protected verification and separate source delivery
  exist. Arbitrary project development through ordinary Chat is NOT complete.
- Latest batch acceptance: 140 browser tests, targeted backend/client/native tests,
  Windows image/file and concurrent chat journeys. Scripted tests do not prove LLM quality.
- Existing top-level folders are appropriate. App.tsx (761 lines) and useWorkbench.ts
  (836 lines) need feature-oriented decomposition, with behavior preserved by tests.
- Remaining runtime/storage ownership is split between this repository and Jarvis;
  standalone runtime extraction and ordinary Jarvis UI file invocation remain pending.

### Ordered phases and exit gates

| Order | Scope and concrete deliverables | Completion gate |
| --- | --- | --- |
| 0 - Security/architecture baseline (active) | Triage current advisory matches; remediate applicable setuptools build-tool issue in a reviewed isolated environment; document Windows vs other-target dependency reachability; establish formatting/type/static/secret/dependency checks and a dated capability matrix. Reconcile docs and map current module dependencies before moving code. | Reproducible check commands/reports; advisory dispositions with sources; affected upgrades tested; baseline histories/keys/grants preserved. Patched builder/pip/setuptools and XML parser; initial Python SAST/secret checks verified. Windows Rust fmt/Clippy, JS AST checks, client type validation and native-file inventory now verified. Dynamic-index/native-advisory triage, broader Python typing, CI and independent release gates remain open. |
| 1 - Bounded file navigation (implemented; wider real-model evaluation remains phase 7) | Explicit PDF page windows and bounded worksheet/range navigation implemented; JSON Pointer, CSV record/column, XML subtree, YAML document/path and named Excel-table discovery/range navigation implemented; accurate coverage and tested format limits. | Later-page/mixed-document questions answered from actual evidence; missing/corrupt/protected/oversized files handled; hashes/originals unchanged; timeout and memory tests. |
| 2 - Attachments and submission lifecycle (active) | Immediate durable pending user message; safe send/reconcile without losing newer drafts; drag/drop and clipboard images; real image preview; searchable attachment catalogue; reviewed stale-upload cleanup with protected history and retryable tombstones implemented; complete historical retention/export/delete, untracked orphan handling and at-rest protection remain. Separate file-storage limits from model context limits. | Slow/offline/uncertain sends, reload, cross-chat denial, disk failure, orphan cleanup and exact Unicode bytes; no duplicate admission; exports do not escape destination or expose credentials. |
| 3 - Concurrent runs, Stop and connectivity (active) | Host-owned fixed two-worker dispatcher, bounded global/per-owner admission, independent chat UI state, selected-turn Stop, local-service/device-network indicators and durable status reconciliation implemented. Safe provider failure labels and offscreen failure recovery implemented. Round-robin fairness, host-restart reconciliation and broader network-flap tests remain. | Real Windows acceptance: two chats generating concurrently; Stop A leaves B running through view switch/reload; one canonical interrupted turn, one completed turn, one assistant reply, no late A reply or online calls. Restart, failure taxonomy and fairness gates remain open. |
| 4 - Conversation, context and investigation quality | Safe richer Markdown/tables/copy/citations; feature-oriented chat state refactor; objective/fact/gap tracking; long-session compaction, hash-aware per-scope caching and configurable governed investigation budgets. Real progress only. | Long-history/follow-up tests, changed-file invalidation, omitted-context disclosure, small-screen/light/dark/keyboard checks and measured responsiveness. |
| 5 - Normal-chat edit/plan tools | Bring scoped plan/create/patch/delete/diff and inline concrete approvals into ordinary chat; infer conventions from project evidence, not client-specific rules; expected hashes and preservation of unrelated edits. | Create a small useful internal app and modify another through chat; stale/conflicting changes rejected; proposed/applied changes distinguished; undo limits explicit; no setup wizard required. |
| 6 - Normal-chat build/test/debug | Manifest/lockfile runtime discovery; reviewed package-manager/dependency provisioning; structured command/cwd/args; bounded build/type/test/browser execution; failure classification and repair loop. Protect independent tests. | Real failing-test repair, correct exit codes/artifacts, cancellation/process cleanup, restricted network/install behavior and per-file reviewed delivery; never relabel failed checks as success. |
| 7 - Supervised E2E product dogfooding | Assign meaningful skyra-e2e-suite backlog tasks through normal chat; independently inspect every diff and verify tests/browser behavior; diagnose agent defects and feed corrections back as messages. Then two other useful internal projects with different architectures. | Three reproducible useful project evaluations, accepted-task and correction metrics, latency/context/call/cost evidence. Live calls only within a current explicit grant; synthetic success is not a real-model benchmark. |
| 8 - Standalone engine and Jarvis | Extract the canonical runtime behind provider/storage/policy/tool ports without copying orchestration/history; package independently; authenticated Jarvis submit/observe/cancel; complete delegated-scope and document invocation. | Independent install/start/restart without sibling source dependency; same canonical history and permissions; unauthorized impersonation/revocation tests; Jarvis background and direct app paths both work. |
| 9 - Extended skills/providers/connectors | Versioned skill manifests and maintained adapters; media transcription/frame sampling; semantic vision only with authorized provider; local-model adapter; MCP discovery/connections/OAuth, then requested Google/Figma/Canva/Dropbox/Jira workflows individually. | Each capability independently tested for fidelity, consent, revocation, scope and failure recovery. No all-format/all-provider claim, automatic remote download or arbitrary plugin authority. |
| 10 - Commercial release | Product UX/accessibility/performance pass; installer signing/updater integrity; account/login and tenant isolation; entitlement/usage/rate enforcement; BYOK and managed models separated; subscription support/privacy/retention. Ads are a later separate decision. | Reproducible release build, upgrade/rollback and migration tests, independent security review, billing abuse/tenant-boundary tests and documented residual risks. No deployment/publication in this chat without authorization. |

Dependencies: phases run in the order above. Security, tests and module boundaries
apply to every phase, not only phase 0 or release. Do not start commercial features
before meaningful coding-agent dogfooding. Within each phase finish one feature and
one necessary business-table slice before another; do not scaffold all future folders
or tables. A new risk discovered later returns to triage rather than being hidden.

### Every-phase implementation contract

1. Read actual source, manifests, current Git status and relevant architecture; preserve
   user changes. Record scope, observable acceptance and any required permissions.
2. Reuse an existing port/skill/parser/library where appropriate; inspect actual API,
   version/license and maintenance status. No project-specific hardcoded reasoning.
3. Implement the smallest cohesive domain slice with explicit runtime validation,
   typed interfaces, ownership, error/cancellation behavior and bounded resources.
4. Review all agent-written changes independently. Test important success and failure
   behavior, not tests that merely restate implementation. Keep protected tests intact.
5. Run relevant type/build/unit/integration/browser/native checks; use ordinary chat
   for product acceptance. Measure overhead separately from provider inference.
6. Run applicable SAST, secret/dependency and boundary checks. Record tool/version/date,
   exact scope, exit status, exclusions and unresolved findings. Network failure means
   scan incomplete, never zero vulnerabilities.
7. Update existing requirements/architecture/rules/tasks/memory. Check Git status and
   whitespace; assistant/agent never stages, commits, pushes or publishes.

### Security acceptance matrix

| Boundary | Required checks |
| --- | --- |
| Files/parsers | Traversal, ADS, links/junctions/hardlinks, stale identity, ZIP/XML bombs, encrypted/active payloads, pixel/page limits, native decoder failures, metadata redaction and cancellation. Resource limits are not an OS sandbox. |
| Chat/model/tools | Cross-project/chat leakage, prompt injection, untrusted skills/results, schema/scope/budget enforcement, stale evidence, unknown dispatch, key rotation and no silent provider fallback. |
| Desktop/service | Tauri capability/IPC allowlist, CSP and escaped Markdown/URLs, authenticated loopback/origin checks, renderer without secrets, bounded responses, native commands without shell interpolation. |
| Persistence | Parameterized SQL, owner-scoped reads/writes, transactional/checksummed migrations, concurrency/idempotency, encryption/key lifecycle, backups/restore and attachment retention/export deletion. |
| Commands/dependencies | Trusted executable and cwd, structured args, source/install hooks, network/SSRF boundaries, process-tree cleanup, protected checks, pinned locks, native DLL and license inventory. |
| Future accounts/billing | Server-side authorization and tenant boundaries, OAuth PKCE/token storage, entitlements, quota/abuse, webhook verification and signed update provenance. Not prerequisites invented for local read-only chat. |

Gate policy: confirmed critical/high applicable findings block the affected release
path until fixed or independently demonstrated not affected. Lower findings need a
named owner, rationale and target milestone; maintenance warnings are tracked separately
from exploitable vulnerabilities. Conflicting advisory ranges require primary-source
triage. Never automatically force a breaking transitive override to silence a scanner.

### Planning-turn dependency baseline - 2026-10-28

- Desktop pnpm audit: 95 reported dependencies, zero reported advisories. Root has no
  dependencies, so its zero result adds no meaningful coverage.
- OSV queried 467 distinct public Rust/Python package-version pairs: seven package
  matches, eight IDs (glib has aliases). This is NOT seven confirmed vulnerabilities.
- setuptools 84.0.0 matches GHSA-xmj3-9gf7-h52w, low severity; upstream patch 84.1.0.
  Applies to a legacy Windows wheel-install path. Remediation/test scope is phase 0;
  no installed environment or lockfile changed during planning.
- block-buffer 0.10.4 matched GHSA-qwgh-2vcv-g2f7, but upstream affected range is
  >=0.11.0,<0.12.1 while OSV returned introduced=0. Record as conflicting-range candidate,
  not confirmed affected. Windows graph places this version in Tauri code generation.
- glib 0.18.5 has an unsound-iterator advisory; not present in the checked Windows graph.
  proc-macro-error and zvariant also absent from that target graph. Maintenance findings
  for proc-macro-error/zbus_names/zvariant/zvariant_derive need target/lifecycle triage.
- Raw dated JSON and Windows dependency-tree evidence are under ignored .runtime/.
  Full shared-Python/native-DLL advisory coverage, SAST, secret scanning, exploitability,
  fuzzing and independent penetration/release review have NOT been completed.

Primary sources: https://github.com/advisories/GHSA-xmj3-9gf7-h52w and
https://github.com/RustCrypto/utils/security/advisories/GHSA-qwgh-2vcv-g2f7 .

## Historical task lists and implementation evidence

The remainder is retained for provenance; use the sequence above for current execution.

## Historical file-understanding milestone - 2026-10-28

This is the immediate implementation scope and takes priority over the broader product roadmap below. Focus on reading user-supplied/project files and the normal-chat behavior already requested. MCP account onboarding, Google/Canva/Figma/Dropbox/Jira connections, commercial billing/ads, new dashboards and general code-writing expansion are deferred. Reuse research remains relevant to file readers.

### Supported-file contract

Do not promise literally every file format. Maintain an explicit tested capability matrix per reader/version: extension and detected type, supported operations, extraction limits, OCR/vision requirements and known fidelity limitations. Unknown, corrupt, encrypted, oversized or unsupported files produce an actionable in-chat explanation. Never guess contents from a filename or claim a complete review from a search count. Project files remain read-only in this milestone.

### Step 1 - Fix the submission and response foundation

- [ ] After durable local intent capture, clear only the submitted text and show a visibly pending user message immediately; reconcile it with the server's canonical message without duplication.
- [ ] Preserve full text/attachment references, newer drafts and exact request identity through rejection, uncertain admission, reload and retry. Avoid disappearing input or an accepted-looking local message before acceptance.
- [ ] Render assistant Markdown safely: headings/lists/tables/code, copy controls and validated file/page/timestamp references. No raw HTML execution or unsafe links.
- [ ] Progress belongs in history; show actual tools, bounded coverage and failed reads. Do not fabricate thinking, elapsed time or completed work.
Acceptance: slow admission, failure/reload and two themes; exact submitted text appears once, composer clears immediately after local capture and newer drafts survive.

### Step 2 - Durable attachments and long pasted text

- [ ] Native selection, drag/drop and supported clipboard files/images with preview/remove/status before sending. Attachments link to the exact chat submission.
- [ ] Oversized paste becomes an owned UTF-8 .txt attachment before textarea truncation; keep all content and an editable instruction. No automatic silent shortening.
- [ ] Application-owned original bytes, canonical owner/project/chat/message metadata, hash/size/type, safe filenames, private file permissions, retention/export/delete and orphan cleanup.
- [ ] Inspect the existing schema first; any necessary new table is implemented as one full migration/repository/API/UI/test slice before another.
- [ ] Separate file-size/storage limits from model token limits. Agent can read/search chunks rather than send every attachment in full.
Acceptance: exact Unicode/line-ending content round-trip; attach/remove/send/reload; duplicate-send reconciliation; disk-full/oversize/cancel cleanup and cross-chat access denial.

### Step 3 - Reusable text/code and structured-data reading

Updated foundation checkpoint: the shared package now includes text/code, document and image-text skills, attachment resolution and bounded model-directed investigation. Format-specific navigation and structured queries remain incomplete. See the current verified baseline above.

Investigation checkpoint: model-selected list/search/read/local-history decisions now run inside the canonical turn with a four-call bound, durable activity, context limits, ownership/folder freshness and no-retry recovery. Deterministic multi-round and native chat-only acceptance are implemented; broad live-model evaluation and semantic format readers remain pending.



Duplicate historical checkpoint removed; see the updated foundation checkpoint above.


- [ ] One governed reader tool interface resolves both selected-project paths and chat attachment IDs.
- [ ] Read/search text and coding files across supported encodings, preserving original path and line numbers; do not hardcode client/framework architecture.
- [ ] Structured JSON/YAML/XML/CSV readers provide bounded meaningful sections and parse-error reporting without executing content.
- [ ] Local read-only Git tools support source/history investigation, with no fetch or repository mutation.
Acceptance: unrelated project layouts, references/comments/history, large files, malformed encodings, symlink/junction/hardlink escape and unchanged originals.

### Step 4 - Digital PDFs and Office documents using existing readers

- [ ] Evaluate narrow local/stream MarkItDown conversion on synthetic PDF/DOCX/XLSX/PPTX fixtures; inspect dependency/license compatibility and select/pin only tested extras.
- [ ] Preserve paragraphs/headings/tables and page/sheet/cell/slide provenance where the chosen reader provides it. Do not fabricate locations when conversion loses them.
- [ ] Spreadsheets distinguish formulas from cached results, include sheet names and expose truncation/hidden-sheet limitations. Never execute macros, refresh connections or external links.
- [ ] Legacy DOC/XLS/PPT/ODT and embedded objects are separate capability decisions; support via verified safe conversion or report unsupported.
Acceptance: independent expected-content/table/formula fixtures, precise citations, corrupt/password-protected inputs, embedded links and faithful no-write behavior.

### Step 5 - Images, scanned PDFs and visual evidence

- [ ] Safe image decode/orientation/dimensions; preview and bounded page/image rendering.
- [ ] Evaluate Docling/OCR as an optional worker for scans/layout. Prefer extracted text for text tasks; retain visual regions for diagrams/charts/tables where needed.
- [ ] A vision-capable configured model may inspect images under approved disclosure rules. A text-only model receives OCR/extraction with explicit limits, never a false visual-understanding claim.
- [ ] Validate requested image/page coverage and citations; state unclear/unreadable regions.
Acceptance: rotated scans, multi-column/table PDFs, screenshots/diagrams, OCR errors, huge dimensions and image-based prompt injection. No online inference unless separately authorized.

### Step 6 - Audio and video evidence

- [ ] Evaluate maintained transcription/media tooling, including Docling's documented media pipeline, rather than build codecs/transcription models.
- [ ] Extract bounded media metadata, timestamped speech and sampled visual frames; expose language/quality/sampling limits.
- [ ] Long jobs run in cancellable resource-limited workers; optional dependencies/downloads are explicit and not part of basic text-reader startup.
- [ ] Audio-only analysis is not full video understanding. Visual actions require sampled-frame/vision evidence; never claim every frame was examined.
Acceptance: silent video, speech-only audio, mixed-language/poor audio, timestamp lookup, long-media cancellation, decoder failure and sampled-event coverage.

### Step 7 - Model-directed file investigation

- [ ] Coordinator lets the model choose additional governed search/read/page/sheet/frame/history tools, then reassess missing evidence over multiple rounds.
- [ ] Retain original objectives on follow-ups such as "try again"; track requested items, verified findings, contradictions and unresolved gaps.
- [ ] Evidence-aware context selection/caching uses original hashes, bounded chunks and provenance. Changed files invalidate cached results; token budget is explicit.
- [ ] Final response answers the user's request, cites actual evidence and explains remaining gaps after available investigation. Do not hand available file-reading work back to the user.
Acceptance: mixed source + PDF/Office/image investigation, misleading initial matches, missing facts and unchanged-file repeated queries. Test on unrelated synthetic/internal projects; client data is not the default fixture.

### Step 8 - Independent concurrent chats, Stop and connection recovery

- [ ] Background coordinator owns each run; switching project/chat or closing the UI never cancels it. PC sleep/shutdown still interrupts local execution; recover honestly.
- [ ] Bounded fair concurrent runs, separate context/progress/events and provider quotas. Keep decoding/OCR/transcription off the UI/event loop.
- [ ] Real Stop control for selected active run: persist cancellation, prevent future tools/model calls, stop owned local workers safely, handle late results and report uncertain remote cancellation.
- [ ] Distinguish host offline, network/DNS/TLS/proxy error, provider unavailable, authentication failure and quota. Local reading can continue when only remote inference is unavailable.
- [ ] Bounded safe-read retries; unknown generation/upload/mutation completion is reconciled, never blindly replayed. Stop cancels waiting/retry timers.
Acceptance: two chats in different projects continue while switching; Stop A leaves B running; reload/reopen, network flap, 401/429/5xx, provider timeout and no duplicate external dispatch.

### Cross-cutting security and performance acceptance

Each step includes type/contract/unit tests, real local reader integration tests, primary chat E2E and relevant Windows screenshots. Separately test native picker/necessary authorization without reintroducing setup wizards.

Untrusted files, OCR text, document links, metadata and skill instructions never grant permissions. Validate actual file type, ownership and path identity; disable scripts/macros and unsolicited remote resource loading. Restrict parser process rights and CPU/memory/time/output, reject decompression bombs and unsafe nested archives, and scan/pin dependencies. Redact logs and verify secret canaries do not enter unapproved model payloads.

Measure per-format first useful evidence, extraction time, memory, context bytes, actual pages/frames read, model/tool calls and multi-chat responsiveness on documented fixtures/hardware. Do not choose a reader on a feature list alone. No missing-evidence claim without coverage; no all-formats/all-files/fully-secure claims.

### Milestone completion

Normal chat can accept text/files, recover a long paste, investigate a selected project's supported mixed file types over multiple tools, present a useful cited answer and persist everything through reload. Two project chats run independently and either can be stopped. Unsupported cases are explicit; originals and newer drafts stay intact. Publish the tested format matrix and real performance/security results in existing project docs.

Start with Steps 1-3 as the first complete implementation batch; then add format readers incrementally. Do not install every candidate or create all tables at once. No staging, commits or pushes.


## Authoritative chat-first product completion plan - 2026-10-28

This plan supersedes the priority/order and UX requirements in older dated roadmaps below. Those entries remain historical implementation evidence. A checked historical task does not establish completion of the phases here. All phases below are planned unless explicitly marked verified. Target: a commercial Windows coding product, usable directly or through Jarvis's authenticated background interface. Do not stage, commit, push, publish or deploy.

### Current baseline and gap

Verified foundations: Windows folder selection, persistent project chats, protected provider keys/model selection, bounded source/Git retrieval, canonical model turns, scoped legacy coding execution, proposal/test/delivery records, and chat activity placement. Latest verification: 120 desktop browser tests, 71 client tests, 30 conversation tests and isolated native ask-mode acceptance. These results establish covered workflows only.

Updated baseline: normal Chat now supports bounded model-selected investigation and verified file readers. General autonomous edit/build/test development through normal chat remains incomplete; use the current sequence above. Raw Markdown presentation, immediate pre-admission message UX, richer session continuity and task-aware execution remain work. A high search count is not proof of code comprehension. Current dependencies on Jarvis core and split SQLite/PostgreSQL ownership remain explicit.

### Product interaction contract

1. Open/select a project folder; create or resume a named chat.
2. Choose a configured model and a clear permission mode in the composer. Persist valid preferences.
3. Send a natural-language request. After durable local submission capture, show it immediately as a pending user message and clear only the captured input.
4. Agent investigates through governed tools. Stream real activity and readable assistant updates in the conversation. Reconcile pending display against canonical message IDs without duplicates.
5. For requested edits, discover the project conventions, plan when useful, make scoped changes, run appropriate checks and repair failures within limits.
6. Show a useful final answer and changed-file/test evidence. Ask inline only for missing essential information, additional authority or an exhausted explicit budget.

No mandatory connection, test-profile, selected-file, runtime-ID or call-reservation form for an ordinary chat. Resolve supported runtime details internally; explain unsupported tooling in chat. Configuration belongs in Settings. Approval must show the concrete action and scope, not an engineering setup wizard. Full access is scoped project authority, never implicit whole-PC authority. No fake controls.

### Phase 0 - Establish trustworthy chat behavior and measurements

- [ ] Immediate locally journaled pending message; no accepted-looking message before server confirmation. Reconcile accepted, rejected, uncertain and interrupted admission; preserve unsent/newer drafts and exact request identity.
- [ ] Safe rich text: paragraphs, lists, headings, tables, inline/fenced code, copy actions and file references. Disable raw HTML and unsafe links. Correct visible literal Markdown and malformed-code fallback.
- [ ] Actual activity states in history; scoped busy/Send state, errors/retry/cancel affordances and no composer status text.
- [ ] Record baseline response quality, prompt/tool counts, input/output/context bytes, latency and dispatch identity without logging source bodies or secrets.
- [ ] Establish deterministic normal-chat test harness plus opt-in live model evaluation with explicit provider/data/call limits.
Exit: an ordinary chat passes slow admission, failure, duplicate-click, new draft, reload, project-switch and Markdown tests in both themes and real Windows. No setup dialogs appear.

### Phase 1 - Read-only iterative investigation (highest engine priority)

- [ ] Typed tools for listing files, literal/regex content search, bounded line reads, manifests, reference lookup and read-only local Git log/show/diff/blame. Expose only implemented tool capabilities.
- [ ] One canonical loop: interpret request -> select tool -> policy validate -> execute -> persist evidence -> reassess -> continue or answer. Model chooses follow-up investigation; no client-specific component names or injected search synonyms.
- [ ] Provider adapters translate native tool calling or validated structured action requests into the same internal protocol. Reject malformed/unsupported tool arguments; do not execute prose as commands.
- [ ] Capture task objectives, requested entities, unresolved questions, verified facts, evidence references and contradictions. Follow-ups such as "try again" retain the original objective.
- [ ] Context assembly keeps recent dialogue and provenance-linked findings; fetch missing sections on demand, deduplicate, invalidate changed-file evidence and disclose omitted context.
- [ ] Stop on fulfilled objective, user cancellation, unrecoverable dependency/permission failure, no-progress threshold or approved limits. Unknowns trigger investigation before speculative answers.
- [ ] Avoid claims about the whole repository from partial search. Final output covers each requested item, separates facts/inferences/unknowns and cites actual file lines or commit evidence.
Exit: normal chat solves source-tracing, stack discovery and historical-change questions across unrelated synthetic repositories; it follows references over multiple tool rounds, corrects a misleading initial match and states genuine unknowns. No writes or network fetch.

### Phase 2 - Durable sessions, recovery and responsive output

- [ ] Versioned turn/tool records with stable request/call/event IDs, ordered progress, outcomes, evidence digests and interruption state; preserve current canonical history.
- [ ] Stream supported provider responses/events, handle disconnect/reconnect and display only actual progress; provider unsupported features have a truthful fallback.
- [ ] Serialize conflicting work within a chat; bound cross-chat concurrency. Restore background state on reopening without duplicate dispatch.
- [ ] Cancellation revokes future actions, stops owned local child processes where possible and marks remote requests as uncertain when cancellation cannot be confirmed.
- [ ] Resume only safe/idempotent operations. Never automatically resend an external generation with unknown completion.
- [ ] Improve recent chats, editable meaningful titles, project organization, search and long-history paging/virtualization without losing scroll or drafts.
Exit: kill/restart and network-loss tests preserve history, tool order, drafts and dispatch uniqueness; no activity leaks between chats.

### Phase 3 - Governed document/edit/build/test loop

- [ ] Plan mode produces reviewable objectives, architecture/tasks and acceptance criteria using project conventions; simple questions do not generate unnecessary documents.
- [ ] Patch/create/delete tools use expected file identity/hash, safe paths, atomic updates and explicit deletion semantics. Preserve unrelated user changes and reject stale edits.
- [ ] Detect runtime/package manager from manifests and lockfiles. Execute structured command/argument/cwd requests with scoped authority, time/output limits and owned process cleanup.
- [ ] Classify network installs, destructive actions, external writes and access outside the project; apply the actual user policy before execution.
- [ ] Validate syntax/type/build/appropriate tests, review failures and repair within budget. Independent protected acceptance tests cannot be rewritten to manufacture a pass.
- [ ] Present proposed versus applied changes per file, real command exit codes, failed checks and rollback/restore limitations. Never call untested work production-ready.
Exit: build a small new internal project and modify an existing one entirely through normal chats, including a real failing-test repair and stale-file conflict. No manual legacy setup wizard.

### Phase 4 - Meaningful supervised product dogfooding

- [ ] Use skyra-e2e-suite as the first useful target, with a reviewed backlog of actual remaining features and independent acceptance criteria. Verify its current baseline before choosing tasks.
- [ ] Supervisor enters tasks through the normal chat UI, watches activity, reviews every diff and independently checks build/test/browser results. Correct the agent through follow-up messages.
- [ ] Diagnose agent failures separately: retrieval, objective loss, provider/tool protocol, patch quality, execution, verification or presentation. Fix the responsible layer and add a general regression.
- [ ] Repeat on two additional useful internal projects with different architectures after the E2E milestone; do not use client source as the default benchmark.
- [ ] Score accepted task completion, unsupported claims, missed requirements, corrections, tool rounds, duplicate calls, latency and token/cost usage. Publish exact samples and failures.
Exit: three useful project evaluations with reproducible evidence; no claim of competitor superiority from small samples. Completion targets are product-specific, agreed before each run.

### Phase 5 - Security hardening and independent review

Security tests accompany every earlier phase; this phase consolidates release evidence.
- [ ] Threat model renderer/native IPC, local service, malicious repository/skill/tool output, provider API, filesystem/process access, credentials, storage, logs, updates and future billing endpoints.
- [ ] Review capabilities/CSP, escaped Markdown, unsafe links, loopback authentication/origin controls, authorization and revocation on every tool operation.
- [ ] Test traversal, symlink/junction/hardlink escape, TOCTOU, command/SQL/HTML injection, SSRF, unauthorized scope expansion and cross-owner/project/chat access.
- [ ] Prompt-injection fixtures cannot acquire tools, read protected files, leak secrets, change permissions, disable tests or modify budgets. Treat model conclusions as untrusted until tool/policy validation.
- [ ] Verify encrypted keys stay outside renderer, model context and logs; allowlist diagnostics and source disclosure; test canary secrets in all output channels.
- [ ] Run language-appropriate SAST, dependency/advisory scans, secret scanning, lockfile/license review and fuzz/property tests for trust boundaries. Triage findings with owner and remediation evidence.
- [ ] Independent release review; no unresolved critical/high findings in the supported threat model. Other findings require documented acceptance, scope and expiry.
Exit: reproducible security evidence and residual-risk statement. Native Windows account execution must not be described as an OS sandbox.

### Phase 6 - Standalone runtime, skills and Jarvis integration

- [ ] Extract/package the canonical engine behind storage, provider, policy and tool ports; no copied orchestration loop or competing chat database.
- [ ] Same engine supports direct Windows chats and authenticated Jarvis submit/observe/cancel. Jarvis identity gets explicit delegated scope and cannot impersonate owner actions.
- [ ] Versioned skill/MCP/connector manifests with explicit capabilities, approved endpoints, provenance, revocation and untrusted-output boundaries.
- [ ] Add document/browser adapters incrementally, tested for original preservation, output correctness and privacy. No skill text grants execution authority.
- [ ] Hidden host lifecycle, installer/uninstaller, crash handling, signed update process, migration/backup/restore and support diagnostics.
Exit: Windows works with Jarvis closed; Jarvis completes an approved task in the background without opening the coding UI; direct and delegated work have distinct provenance.

### Phase 7 - Commercial readiness

- [ ] Define supported OS/runtime/project/provider matrix, model capability requirements, privacy/retention/export/deletion policy and support boundaries.
- [ ] Authentication/account recovery, server-enforced entitlements, usage limits and payment reconciliation on a separately secured control plane. BYOK versus company-funded inference clearly separated.
- [ ] Subscription or ad design must never expose code/context to ad vendors or grant code-execution privileges. Advertising remains deferred until normal coding UX and privacy gates pass.
- [ ] Release rollback, signed distribution, monitoring/LogHub, incident response, penetration review and usability/accessibility acceptance.
Exit: launch review backed by actual product, security, operational and commercial evidence; no launch solely because a build succeeds.

### Test strategy and measurable quality gates

- Unit/contract: policy decisions, tool schema validation, evidence/context selection, parsers, patch conflicts, provider protocol, state transitions and repositories.
- Integration: real filesystem/Git/process fixtures, canonical transactions, encrypted credentials, current PostgreSQL/SQLite boundaries and provider fake servers. Include denied/failing/timeout paths.
- Primary acceptance: open folder -> new chat -> prompt -> observe tool activity -> follow-up -> inspect answer/diff -> verify results -> reload/resume. Assert Settings/setup dialogs never appear in this ordinary flow.
- Secondary acceptance: only relevant Settings/key onboarding, native folder chooser and concrete action approvals. These remain separately tested; never use them as a substitute for the primary journey.
- Security: negative tests at every trust boundary plus scanning and independent review. Coverage is risk-based; percentage alone cannot demonstrate safety.
- Native visual: actual Windows/WebView screenshots of pending submission, investigation, answer, inline approval, diff, failure and recovery; light/dark, compact/large, keyboard/focus and reduced motion.
- Live models: opt-in scoped payloads and budgets; deterministic tests first. Test actual multi-round tool capability, response quality and latency; do not assume listed models support every feature.
- Proposed UX targets (must be measured, not claimed): pending message visible within 150 ms p95 after durable local capture; cancellation UI acknowledgement within 250 ms p95; 1,000-message bounded-render fixture interaction within 200 ms p95 on a documented machine. Report sample size and separate local overhead from provider latency.
- Hard invariants: zero duplicate model dispatch on uncertain completion; zero foreign-project evidence/tool access; no secret canary leakage; no silent overwrite of user edits; no fabricated successful checks.
- Persist safe run metadata: model/config version, request/turn/tool identities, counts/bytes, duration, state and diagnostics. No source/chat bodies, fill values or keys in operational logs.

### Architecture and database delivery discipline

Reuse current TypeScript/React desktop, narrow Rust native boundary and Python engine while addressing responsibilities through typed ports and modules. Do not rewrite languages or add microservices to solve orchestration defects. SQLite remains canonical chat/task storage and PostgreSQL remains provider/configuration storage until an explicit migration design is implemented. Inspect existing schemas before any new schema proposal. If a new table is necessary, deliver one vertical slice at a time: migration, constraints/indexes, repository/service/API, UI where relevant, ownership tests, recovery and docs. No bulk table generation, duplicate session store or silent history migration.

### Attachment and multimodal reading workstream - 2026-10-28

Current state: canonical messages/model turns are in local core.sqlite3; drafts are WebView localStorage. Normal Chat has an 8,000-length input limit and bounded text/source retrieval. No complete chat attachment, long-paste conversion, PDF/Office/image/video reading pipeline is implemented. Existing skills alone do not provide these capabilities.

- [ ] Phase 0: attach/browse/drag-drop/clipboard UX with preview, remove, progress, failure and accessible controls; durable attachment references are part of exact-request admission/recovery.
- [ ] Phase 0: intercept oversized paste before textarea truncation; preserve the exact full text as an owned UTF-8 .txt attachment with a short editable instruction and visible preview. Never silently truncate. Define configurable byte/storage limits separate from model token limits. Reject safely before data loss when a hard limit is exceeded.
- [ ] Phase 1 foundation: a reusable file-ingestion/tool interface shared by selected-project files and chat attachments. Tools detect file content/type and capabilities, return bounded evidence with provenance and never execute the file.
- [ ] Store attachment bytes outside the source repository in an application-owned attachments tree; canonical metadata binds owner/project/conversation/message, opaque identity, original display name, MIME/type, size/hash, processing status and extraction version. Database records reference binary storage; no base64 blobs in chat rows. Any new table follows one complete vertical slice at a time.
- [ ] Track extracted content and derivative thumbnails/OCR/transcripts separately with original hash and page/slide/sheet/timestamp provenance. User files stay read-only; copying an attachment never modifies a project file. Define retention, backup/export, deletion and failed-admission orphan cleanup before production use.
- [ ] Implement text/code/CSV/JSON first, then images/PDF, then Word/spreadsheets/slides, then video/audio. Each format gets independently verified native/backend tests before claiming support.
- [ ] Images: safe decoding, dimensions/orientation, OCR where useful, visual understanding only through a vision-capable authorized provider/local adapter. OCR text is not equivalent to seeing a diagram.
- [ ] PDF: bounded text extraction plus page rendering/OCR for scans/layout; preserve page citations. Word: paragraph/table extraction with headings and original reference. Spreadsheets: sheets/cells/formulas versus cached values; never execute macros. Slides: text/layout/image references; legacy/binary formats require explicit supported conversion.
- [ ] Video/audio: bounded metadata, sampled frames, audio extraction/transcription and timestamp citations. Disclose sampling gaps; no claim every frame was inspected. Long media uses cancellable background jobs and resource limits.
- [ ] Provider capability checks select compatible image/audio/video input or an explicit extraction path; text-only models receive extracted text, never unlabelled media bytes. Do not silently switch models, upload whole folders or consume a new external grant.
- [ ] Selected project scope enables relevant document reads requested by the user, subject to the same per-tool path/secret/output checks. Report unsupported/encrypted/corrupt files accurately; request passwords locally through a protected mechanism if support is implemented.
- [ ] Reader security: validate content independently of extension; prevent traversal/link escape, decompression bombs, huge dimensions, nested archive expansion, remote links/resource fetching and document-script execution. Parse untrusted formats in restricted workers with CPU/memory/time/output limits. Treat extracted text/images as untrusted task data.
- [ ] Tests: oversized paste exact-byte recovery/reload/resend; attachment/message dedup and cross-chat denial; malicious filenames/MIME mismatch/corrupt files/secret canaries; scanned versus digital PDFs; Office tables/formulas; image orientation/diagrams; video timestamp evidence; cancellation and disk-full cleanup. No client documents in default fixtures.

### Reuse-first skills, readers and MCP - researched 2026-10-28

Use existing maintained implementations behind Skyra's typed policy/evidence interfaces; do not build document parsers, OAuth or MCP framing from scratch. Research identifies candidates, not installed/verified integrations. Pin exact releases only after dependency, license, Windows compatibility and security tests. Review model-weight/codec/transitive licenses separately.

| Capability | Preferred evaluation source | Decision/limit |
| --- | --- | --- |
| Office and basic PDF/text extraction | Microsoft MarkItDown, https://github.com/microsoft/markitdown | Evaluate narrow local/stream conversion with only required extras; block arbitrary URL fetching. Local mode is not automatic OCR/vision/video understanding. |
| Layout-aware PDF/OCR/media | Docling, https://docling-project.github.io/docling/usage/supported_formats/ | Evaluate as optional heavier worker; benchmark scanned tables, provenance, CPU/memory and model downloads. Media capabilities/FFmpeg/dependencies need Windows validation. |
| Portable skills | https://agentskills.io/specification | Support SKILL.md progressive loading with reviewed origin/version/capabilities; format compatibility does not grant tool permissions. |
| Existing skill content | https://github.com/anthropics/skills | Audit each skill's license before reuse. Repository explicitly labels docx/pdf/pptx/xlsx skills source-available, not open source; do not assume commercial redistribution rights. |
| MCP client | https://github.com/modelcontextprotocol/python-sdk | Evaluate official SDK in existing Python host; negotiate supported protocol, validate capabilities and use tested transports. No version guessed/pinned by this research. |
| Google Workspace | https://developers.google.com/workspace/guides/configure-mcp-servers | Official service configuration; verify account/admin/scopes and exact tools. Do not equate docs-search tools with actual Gmail/Drive/Calendar operations or assume every Google product is covered. |
| Canva | https://www.canva.dev/blog/developers/canva-mcp-ga/ | Official remote MCP and developer OAuth registration; tool/plan limits require validation. |
| Figma | https://developers.figma.com/docs/figma-mcp-server/ | Official remote/local server, plus reviewed vendor skills; new-client eligibility/catalog onboarding and account/seat limits must be confirmed for Skyra Code. |
| Dropbox | https://help.dropbox.com/integrations/connect-dropbox-mcp-server | Official remote MCP; docs restrict dynamic registration to trusted clients. Skyra eligibility not established. Use official API/SDK fallback only after explicit app registration/scope review. |
| Jira/Confluence | https://developer.atlassian.com/cloud/rovo-mcp/ | Official Rovo MCP; OAuth/admin restrictions, tool groups and credit usage apply. |

- [ ] Run a bounded local reader proof of concept on synthetic PDF/DOCX/XLSX/PPTX/image fixtures; compare extraction fidelity and performance, then choose one default rather than install all alternatives.
- [ ] Add Settings > Connections: provider search/add, Connect account, permissions/tool list, account identity, allowed projects, test status, reconnect, disable and revoke. Custom MCP is advanced, not the main chat flow.
- [ ] Native OAuth with PKCE/state, verified redirects, protected token storage and refresh synchronization. Do not share model keys with connectors. Account connection is distinct from action/data-disclosure permission.
- [ ] Namespace discovered tools by connection and pin/review changes; validate schema and output, limit tools per task, enforce project/account scope, audit redacted events. Server annotations and skill text are not authority.
- [ ] Remote HTTPS and reviewed local stdio processes; reject unsafe URLs/redirects/SSRF, executable substitution and untrusted install commands. No arbitrary community server execution merely because listed in a registry.
- [ ] Reuse connectors across Jarvis/Skyra Code through governed interfaces; keep identities, permissions and provenance separate. Revoke blocks subsequent work; do not claim in-flight remote actions are undone.

### Concurrent background chats, Stop and network resilience - required in Phase 2

- [ ] Move run ownership entirely to the background coordinator. UI project/chat selection subscribes/unsubscribes only; component unmount, navigation or closing a chat never cancels the run.
- [ ] Multiple chats in different projects execute independently with configurable global/provider/tool concurrency, fair queues, rate limits, per-run limits and backpressure. Unlimited simultaneous calls are not promised.
- [ ] One active mutation workflow per shared workspace or isolated execution snapshots; serialize final apply with file-hash/conflict checks. Two chats must never silently overwrite each other's changes. Read-only investigations can run concurrently.
- [ ] Each chat row shows queued/running/needs-approval/waiting-network/completed/failed/cancelled state and unread result indication. Composer switches Send to an actual Stop action for the selected active run; a next draft cannot submit conflicting work.
- [ ] Stop addresses owner/project/chat/run identity and is idempotent: persist cancel_requested, prevent subsequent model/tool dispatch, propagate cancellation to owned processes/provider/MCP where supported, discard unauthorized late output and record final outcome. Unknown remote side effects remain explicit; no automatic rollback claim.
- [ ] Durable event cursor and per-run lease/heartbeat support reconnect without coupling run lifecycle to UI polling. Lost worker recovery never blindly repeats a non-idempotent action.
- [ ] Network health distinguishes local host unavailable, DNS/TLS/proxy failure, provider/MCP unavailable, 401/403 expired credentials, 429 quota/rate limits and 5xx service errors. OS online status alone is insufficient; never disable TLS validation.
- [ ] Show actionable in-chat waiting/reconnect status. Local reads may continue offline; only dependent network work waits. No silent provider/key/model substitution.
- [ ] Retry bounded safe reads with backoff/jitter/Retry-After; do not automatically retry generation, messages, uploads or mutations whose delivery is uncertain unless the remote contract provides verified idempotency/reconciliation. Preserve original request identity and account for unknown usage.
- [ ] Recover tokens through a single refresh per connection, scope revocation and user-required reconnection; no secrets in diagnostics. Resume waiting work only while prior authority/budget still applies. Stop must cancel waiting/retry timers too.
- [ ] Acceptance: submit tasks in two project chats; switch repeatedly; both progress and persist independently. Stop A while B continues; reload/close/reopen UI; simulate network flap, expired token, 429, 5xx and lost response. Assert no duplicates, cross-chat activity, secret leakage, stale writes or cancellation resurrection.
- [ ] Measure fair scheduling, provider quota compliance, database write contention, slow disk, resource saturation and UI responsiveness with multiple runs. Record concurrency setting and tested hardware.

### Next implementation batch

Phase 0 submission/rich-text corrections plus Phase 1 governed read tools and iterative loop, followed by a complete normal-chat source-investigation acceptance journey. Do not spend the batch on popup refinements, commercial features or decorative activity. A phase finishes only when code, relevant tests, native behavior, security checks and existing documentation agree.

## Incremental PostgreSQL roadmap — 2026-10-26

- [x] Create only `skyra_code` database and dedicated schema using CLI; preserve other project databases and global roles.
- [x] Add pinned driver, private Windows-protected development DSN and explicit checksummed migration infrastructure.
- [x] First business table `model_providers`: owner-scoped repository, strict controller API, native allowlist, typed client and Settings add/edit/disable/reconcile flow.
- [x] Verify real PostgreSQL API, concurrency, receipt replay, ownership, migration checksums, privacy and unavailable-database behavior; browser Settings journeys.
- [x] Finish Windows-native PostgreSQL catalogue acceptance and record evidence in project memory.
- [x] Add protected provider credential slots and discovered model metadata sequentially, with database tests and read-only Settings projections.
- [x] Import existing Gemini/Groq slots encrypted and discover coding-filtered official model lists without inference.
- [x] Add capability/context/published-throughput comparison dropdowns with honest latency/account-access labels.
- [x] Add immutable model/protected-key/project binding and reconstructable runtime adapter using existing Gemini/Groq clients.
- [x] Hand the exact selected model into existing owner source/budget review; validate scope, key/provider revisions and context/output limits.
- [x] Retain explicit approved access per chat locally and expose recorded model configuration in result details.
- [x] Separate model preference from execution authority, add compact themed model popup/circular submit, register the three supported protected-key bindings and route first unapproved submit through exact source/test/budget review.
- [x] Complete final native encrypted-binding execution acceptance and record evidence.
- [x] Run the separately approved four fixed-JSON compatibility probes, persist immutable observations and expose qualified response-time comparison in the Windows app.
- [ ] Evaluate representative coding tasks, time to first token, quality and total generation duration under a separately scoped provider budget. A single fixed-JSON response is not a coding benchmark.
- [ ] Preserve remaining commercial-product roadmap: Ask/Plan modes, skills, standalone engine distribution, broader useful product dogfooding and release/security acceptance.

## Authoritative completion roadmap - 2026-10-25

This roadmap supersedes older pending/current summaries below; dated implementation evidence remains historical. Target: a commercial Windows desktop coding application, not a hosted browser IDE. No staging, commits, pushes or deployment. Preserve current sessions, credentials, task identities and user changes. Deliver substantial verified milestones rather than cosmetic checkpoints.

### Baseline
Implemented internal preview: native folder registration, persistent sessions/tasks, reviewed source preparation/runtime activation, scoped online providers, approvals, cancellation/recovery and tested source delivery. Canonical runtime still relies on Jarvis core. Real supervised E2E visual workflow delivered; its backend passed148 tests and four dashboard journeys passed. This is not broad autonomous reliability or commercial release evidence.

### Phase A - Usable desktop workspace (first priority)
- [x] Compact searchable project chooser/Ctrl+K, New chat, preserved folder onboarding and fixed-access Settings footer.
- [ ] Account/subscription entry after the secured control plane is ready; title and message-content search are implemented.
- [ ] Finish resizable inspector. Implemented conversation scroll surface, inspector closed by default, compact-window overlay with close action, and contextual Settings for source/runtime/access.32 browser tests pass; latest Windows ask/full and background-close acceptance passed.
- [ ] Shared electric-blue branding tokens, white/black themes, Inter and JetBrains Mono. Remove competing violet accents. Responsive layout, keyboard focus, scalable text and reduced motion.
- [x] Local per-session/project drafts with guarded recovery, exact submitted-snapshot cleanup and no implicit task submission.
- [ ] Finish resumable background-task badges; meaningful automatic/custom titles are implemented. Implemented canonical newest-first bounded paging, older-page prepend without jumps/duplicates, retained selection and project-switch cursor reset;32 browser tests and actual saved-chat SQLite comparison passed.
- [x] Add durable rename/reset, pin and archive/restore metadata with revision/idempotency checks, project-bound title search and native modal recovery; API/migration/browser regressions passed.
- [x] Add project-scoped literal message-content search, stable snapshot paging, anchored message navigation and Back to latest; archives/tool records require explicit opt-in, drafts remain separate.
- [ ] Finish provider onboarding and Ask/Plan mode execution. Implemented configured model labels and separate truthful Build/Repair, execution, change-review and budget details. Existing approved scope is never broadened by a dropdown. Missing provider configuration has an actionable setup path.
- [x] Readable saved tool summaries with expandable original evidence, aligned message/composer column, safe paragraph/list/code rendering and separately labelled inline current-task status. Preserve exact history/search identities and scroll anchors with Jump to latest.
- [x] Evidence-based chat/history result details from recorded proposal/file changes, confirmed execution and separately verified delivery receipts; shared GET-only reader with task recheck and stale-response guards.
- [x] Replace the default technical result card with a compact conversational projection; collapse all saved activity, suppress duplicate terminal-status blocks and tighten the history rail while preserving full evidence on demand.
- [x] Add flat conversation alignment, automatic 20-record history paging, loaded-turn previews, keyboard/touch navigation and grouped consecutive saved tool updates. Preserve canonical identities, drafts, search and reader position.
- [ ] Add a full-history lightweight turn index and virtualized rendering for very long conversations.
- [ ] Finish richer canonical assistant summaries and immutable proposal-iteration/artifact timelines. Current summaries are fixed display projections of recorded states; unsupported facts/timestamps/private reasoning are never fabricated.
- [x] Read-only proposal file review: added/modified identities, captured full before/after files, numbered unified and paired split diffs, expanded modal and immutable review receipts. Reject invalid/foreign/protected/ambiguous changes before approval.
- [x] Chat-to-task historical links with scoped read-only proposal, execution and delivery views; preserve current work/drafts and reject foreign task responses.
- [ ] Finish full-file editor/live source comparison and deletion protocol support. Current replacements can empty a file but do not delete it. Preserve separate proposed/tested/source-delivered states; defer selective acceptance until dependency/retest rules exist.
- [ ] Tests: existing workflow regressions plus real history paging/search/resume, project switches during async work, stale proposals, keyboard/layout/theme/reduced-motion and diff/source-delivery identity. Inspect native Windows screenshots and exercise restart with real retained history.
Exit: the owner can open a project, create/resume/search a chat, submit an authorized task, inspect each file/test result and apply tested changes without navigating engineering setup forms in the everyday chat.

### Phase B - Reliable general coding and standalone runtime
- [ ] Extract canonical runtime ownership through explicit authorization/storage/tool ports; no copied agent loop or second database history.
- [ ] Independently package hidden host/worker lifecycle, health, crash/restart recovery and background work while UI is closed. Avoid visible terminal windows.
- [ ] Complete separated execution/context/protected-test/dependency manifests, frozen package-manager workflows and trusted framework/build/browser adapters with explicit lifecycle/network policy.
- [ ] Durable planning/edit/test/repair continuation, bounded context selection/compaction with provenance, truthful limits and no silent provider fallback or duplicate paid calls.
- [ ] Secure BYOK/provider settings; capabilities for streaming/tool calls/cancellation/usage, custom compatible endpoints and future local-model adapters. Provider-specific privacy/availability disclosures.
- [ ] Use meaningful E2E product tasks to evaluate success, corrections, latency, tokens/cost and history integrity. Complete two further useful internal products before broad autonomous-reliability claims. Do not spend approved provider grants outside their declared scope.
Exit: a newly admitted supported project can complete a reviewed coding journey through the independently packaged application and authenticated Jarvis API, with restart and failure evidence.

### Phase C - Security and extensibility
- [ ] Threat model local malicious repositories, model prompt injection, command execution, IPC, credentials, updates and integrations. Native account-level execution is explicitly not an OS sandbox.
- [ ] JS/Python/Rust dependency scanning, static analysis, secret scanning, lockfile/license review and triaged findings; no blanket secure-code claims.
- [ ] Review Tauri capabilities/CSP/IPC, path/link traversal, SQL/HTML/command injection, token revocation, authorization, output/log privacy and cancellation races.
- [ ] Typed versioned skills/tools with declared capabilities; separately permissioned MCP/apps/connectors, project isolation, revocation and untrusted tool-output handling. Document/office adapters added incrementally with protected round-trip fixtures.
- [ ] Security verification for generated projects is explicit per stack; distinguish not-run checks, known findings and verified results.
Exit: release-relevant findings resolved or explicitly accepted with evidence; no critical untriaged findings, fabricated scan results or secrets in diagnostics.

### Phase D - Commercial Windows release
- [ ] Local BYOK operation without mandatory account. Account/subscription functions require a separately secured online control plane, not a web IDE.
- [ ] Email and Google account flows using system browser and appropriate desktop OAuth flow; Google app scopes require separate consent. Credentials never embedded in the shipped executable.
- [ ] Server-enforced entitlements, verified billing webhooks, usage ledger/quotas and managed-inference gateway before offering Skyra-funded credits. Never ship company provider keys.
- [ ] Signed installer/updater, migration/backup/restore, clean-machine installation, uninstall/data-retention choices and support diagnostics with privacy review.
- [ ] Ads/sponsorship deferred until desktop-compatible distribution and privacy terms are verified; no arbitrary ad scripts or source/chat targeting.
Exit: clean Windows acceptance, signed distribution/update path, account/payment failure recovery, documented limitations and owner release approval. External accounts/certificates/provider approvals are genuine dependencies; prepare reviewable implementation before requesting them.

### Delivery discipline
Each major milestone includes relevant unit/contract/browser/native checks, failure/recovery checks, source/index inspection and updates only to existing project documents. Preserve old evidence. Default free/paid plans and advanced features are proposals until implemented and verified. No model call, source disclosure or privilege is inferred from a UI choice. Implementation begins with Phase A; accounts/ads do not block the local dashboard.


## Current milestone — 2026-10-22

Completed: packaged canonical delegation capability; existing-core adapter; dedicated coding credential; approved connection lifecycle; atomic per-connection budget/job/provenance reservation; background/direct submission; session-bound clients; lookup/reconciliation; expiry, policy drift and revocation; pinned skills; native fail/review/repair/pass and explicitly full-policy unattended acceptance. No external model calls were used.

Completed next backend step: explicit conversation dispatcher and Python/TypeScript clients, with atomic history/admission, stable intent reconciliation, deduplicated observations and truthful repeated cancellation.

Completed native step: standalone Windows workbench/credential bridge, project/session selection, task composer, proposal review, exact-action approvals, cancellation, pending recovery/withdrawal and native history recovery.

Next: reviewed folder admission and direct-owner onboarding, permission-aware natural-language routing, richer editor/skills and canonical execution-host extraction, and extract the canonical runtime/worker host with preserved storage/permissions. Do not embed another IDE inside Jarvis. Remaining document/browser adapters, local model integration, broader agent evaluation and commercial release gates below are unchanged.

## Phase 1 — Separate product and canonical capability boundary
Completed: independent project/repository, six initial documents, dependency inventory, canonical delegation package, authenticated background/direct service port, Python/TypeScript clients, real-core contract tests and bounded native acceptance. Pending: full canonical runtime/worker extraction and independent host/desktop packaging. Do not advertise a standalone working application yet.

## Phase 2 — Independent Windows workbench
Current: internal native preview implemented and exercised against the existing core in full/ask modes. Remaining: reviewed arbitrary folder admission, native administrative onboarding, detachable editor/evidence panes, streamed reconnecting events and installer/signing.
Create native shell/service ownership and credential storage; approved folder picker/admission; project/session sidebar; message/tool history; streamed events with reconnect; editor/diff/test panes; launch independently from Jarvis. Validate native windows, restart and unsaved-draft handling. Remove deprecated coding authoring panels from Jarvis after verified parity.

## Phase 3 — Interactive coding loop and skills
Integrate plan/inspect/edit/test/review loop, bounded durable sessions, checkpoints/context compaction, explicit permissions and budgets. Add PDF/Word/Excel/PowerPoint adapters and skills incrementally, then E2E/browser tools and optional MCP connectors. Give Jarvis the same authenticated task port, not UI automation against the coding desktop. Wire target task contracts only after core semantics and idempotency are reviewed.

## Phase 4 — Model capability and evaluation
Hosted models first; add local endpoint discovery, hardware-aware scheduling, context budgeting and cancellation. Evaluate real accepted changes, mistakes/corrections, test success, latency and cost. Never assume a larger RAM machine or a local model automatically provides stronger reasoning.

## Phase 5 — Internal product dogfooding
Finish E2E suite through the agent and independently verify it. Build two additional useful internal products. Audit session history, privacy, tool failures and repeatability. Fix agent defects rather than weaken tests or send pointless tasks.

## Phase 6 — Commercial release
Installer/signing/updater, licensing, support diagnostics/export, threat model, multi-user hosting design if needed, durable migrations, backup/restore and paid-client readiness. Commercial readiness requires evidence beyond the foundation and a local demo.


## Native workbench review outcome

Completed a coherent Windows preview phase: own application identity/window and GUI executable; protected native HTTP boundary; registered project/session catalogue; persisted selection and request identity; exact proposal/action review; snapshot progress and cancellation; transcript pagination; compact-window controls and inspector; source build/link instructions and actual native verification. Browser tests caught recovery/layout issues, and native verification caught/repaired development-URL release packaging. Ask-mode native execution completed after four exact-action approvals.

Before calling this a complete coding product, implement arbitrary folder admission with protected tests, trusted native connection-approval onboarding, richer file/edit/tool interactions, live/reconnecting event streaming and artifact delivery review. Then finish the useful E2E product through the agent with independent acceptance and explicitly authorized online calls. Broader doc/PDF/office/MCP/local-model skills and licensing/installer work retain their planned release gates. No commit/push task is created by this checkpoint.


## Folder onboarding checkpoint
Implemented: native Windows folder picker and pasted-path input; owner review and fingerprint; durable read-only folder/project registration; request ledger and duplicate-folder reopening; read-only sessions; metadata availability; stable local recovery and corrupt-journal blocking; schema 17 preserving existing history. No source files or host execution configuration are changed by onboarding.

Next substantive execution-onboarding work: reviewed source-file selection/snapshot admission, protected test-command/runtime binding, explicit direct-owner connection approval, and safe multi-step recovery. Retain the existing host boundary rather than automatically trusting a repository package script. Then resume E2E product development through the agent under an authorized online provider budget. General editor/skills, model quality evaluation and full backend extraction remain separate incomplete milestones.


## Owner access checkpoint — 2026-10-23
Implemented direct-owner setup for existing host-configured projects: scoped option catalogue, protected context selection, exact review, explicit provider disclosure consent, native route/SDK, canonical connection creation, stable recovery and server-backed withdrawal. Creating access does not start a task. Current UI enforces proposal review and one reserved call per task within its explicit total budget.

Remaining before arbitrary newly selected folders can code: reviewed source snapshot admission, protected test-command/runtime onboarding and explicit project policy approval. Also retain richer editor/inspection/skills, event streaming, natural-language Jarvis dispatch, local models, full backend hosting extraction, E2E dogfooding and commercial packaging as incomplete work. Do not call this complete arbitrary-project onboarding or a finished general-purpose coding IDE.


## Source preparation checkpoint — 2026-10-23
Implemented: owner-scoped source/protected-test selection from registered folders; hash review; canonical isolated snapshot; schema 18 durable preparation journal; history/status; recovery after interrupted finalization; identical retry when no output exists; withdrawal before admission; retained partial-output handling; credential/path boundaries; shared SDK/native routes and desktop flow.

Still required before a newly selected folder can code: explicit trusted executable/toolchain/test-command registration, review of protected test binding, project permission approval and activation into the existing worker. Source preparation deliberately grants none of those. Continue from prepared snapshots into that reviewed activation flow, then use the coding agent to complete useful E2E work under an authorized provider budget. General editor/skills, streaming, natural-language Jarvis routing, local models and independent host extraction remain incomplete.


## Runtime activation checkpoint — 2026-10-23
Implemented: prepared source -> trusted Python/Node test preset -> exact owner/worker/policy review -> durable runtime registration -> canonical worker publication/restart restoration. Added exact-token worker project grants and bounded runner discovery so newly approved projects can progress without changing static auth files. Added one-time source activation, idempotent recovery, withdrawal, ask/full selection and source-write separation. Native acceptance now targets the newly opened/prepared/activated project rather than switching to a legacy fixture.

Next product work: dependency/build tool adapters and useful E2E dogfooding under authorized online model calls; reviewed source promotion/editor/diff UX; broader runtime/test integrations; independent host/runner packaging. General coding skills/MCP tools, streamed activity, natural-language Jarvis routing, local inference and commercial release still require their planned work. Python unittest/Node built-in tests are not universal project/build or Playwright dependency support.


## Runner reliability and truthful progress — 2026-10-24
- [x] Reproduce Windows status-file reader lock and make observation publication nonfatal.
- [x] Preserve idempotent command receipts while exposing scoped live progress on status reads.
- [x] Show worker contact age/state and required review without replaying or renewing work.
- [x] Verify saved-proposal restart with no extra model call and protected/source integrity.
- [x] Rebuild native branded assets and pass full Jarvis imported-project acceptance.
- [x] Pass separate coding desktop full/ask native workflows and session/history reload.
- [ ] Continue richer coding tools, dependency/build execution and actual E2E product tasks under explicit provider budgets.


## Reviewed source promotion — 2026-10-24
- [x] Reuse canonical evidence verification and journaled source writer.
- [x] Separate read-only target/diff review from explicit source-resource grant and queue admission.
- [x] Preserve request identity through lost responses and durable withdrawal.
- [x] Keep source execution worker-scoped, ask approvals exact, and uncertain effects non-replayable.
- [x] Add standalone branded review, recovery, status polling and delivery evidence history.
- [x] Verify service/client/browser/native-route regression and source/protected-test integrity.
- [x] Finish actual Windows source delivery acceptance in full/ask modes.


## Trusted build/test tooling
- [x] Add owner-reviewed selected TypeScript preset using existing Node/compiler hash bindings.
- [x] Generate strict host configuration only in disposable execution state; protect test inputs and reject reserved filename collisions.
- [x] Verify actual compiler failures stop runtime tests; verify real successful Node tests and fresh-worker restoration.
- [x] Preserve legacy Python/Node/scaffold profiles and source delivery authority.
- [x] Complete final native full/background acceptance and record evidence below.
- [ ] Separate approved execution-tree selection from bounded model context.
- [ ] Add frozen-lockfile dependency artifacts/cache with exact local Skyra artifact provenance and explicit lifecycle/network permissions.
- [ ] Add trusted build/typecheck/Playwright adapters and independently verified E2E product dogfooding.


## Real supervised product task -2026-10-24
- [x] Connect the visible native workbench to persistent real E2E project/session state without fixture providers.
- [x] Submit actual Groq-backed feature and corrective tasks through the native chat, retaining review/status history and original call accounting.
- [x] Review proposals, reject incomplete layout logic, independently test the actual candidate and deliver only tested source through the reviewed path.
- [x] Add a configurable stricter source-view byte cap and regression for zero network calls on rejected local payloads.
- [x] Fix revocation after completed tasks so successful revocation does not return a cancellation conflict; preserve history and reservations.
- [ ] Add safe, actionable context-size admission diagnostics and automatic bounded context planning; current96KB guard remains unchanged.
- [ ] Complete general execution-tree/dependency manifests, framework adapters, source continuation and standalone distribution.

## Task and file review usability — 2026-10-27
- [x] Visually inspect actual native chat, narrow task details and expanded file review.
- [x] Add resizable task details with compact headers, collapsed original request and technical metadata.
- [x] Separate overview, file changes, recorded checks and source application history.
- [x] Add file filtering, direct file selection and persistent diff display preferences.
- [x] Preserve read-only historical inspection, proposal-wide approval scope and conversation resize anchors.
- [x] Complete final native packaging and visual review; 87 browser and 58 client checks passed. Final artifact recorded in project memory.
- [ ] Complete full-history turn indexing, virtualization and richer persisted per-turn agent summaries.



## Local code review navigation phase — 2026-10-27
- [x] Add bundled worker syntax highlighting with exact text preservation, bounded work and plain fallback.
- [x] Add previous/next filtered files, full relative path and keyboard focus retention.
- [x] Add navigation among rendered diff change regions in unified and split views.
- [x] Add malformed/hostile source, multiline/Unicode/CRLF, timeout/failure and navigation regressions.
- [x] Bundle original code dependency licenses and expose them in Settings.
- [x] Complete final full browser/client regression and native package verification; results recorded in memory.


## NVIDIA setup phase — 2026-10-27
- [x] Normalize the supplied ignored dotenv entry without displaying its value.
- [x] Import and verify one Windows-encrypted NVIDIA key in the existing database vault.
- [x] Discover live official model metadata and retain six coding candidates.
- [x] Extend exact bindings/client decoding/primary-slot selection and pinned NVIDIA transport.
- [x] Verify deterministic NVIDIA transport and disposable PostgreSQL key/binding behavior.
- [x] Verify final packaged Windows catalogue and protected-key status.
- [x] Run the three explicitly approved NVIDIA compatibility attempts and persist their unsuccessful results without retries.


- [x] Complete the separately approved one-call Nemotron Ultra diagnostic: exact JSON returned in1.6361s; observation saved and native picker visibility verified. No remaining NVIDIA diagnostic call allowance.

## Model visibility phase — 2026-10-27
- [x] Add searchable provider-grouped checkbox controls for every saved coding model and unmatched legacy project models.
- [x] Persist device preferences and apply changes immediately across open windows.
- [x] Support all-hidden/recovery flows without silently selecting a different provider or discarding drafts.
- [x] Resolve exact catalogue bindings and distinguish duplicate model codes across providers.
- [x] Verify focused browser journeys and bounded saved-preference validation.
- [x] Complete full regression and native Windows acceptance, then reopen the app.


## Organized Settings and short model list — 2026-10-27
- [x] Replace the long mixed Settings popup with fixed navigation/header and focused categories.
- [x] Preserve provider drafts, pending intents, model setup and approval controls across category changes.
- [x] Add collapsed provider creation and align provider status/edit rows.
- [x] Verify focused browser layout, keyboard, theme and provider/model regression journeys.
- [x] Complete full regression and native acceptance for the redesigned shell.
- [x] Apply the owner's short real dropdown: Nemotron Ultra, GPT-OSS120B and GPT-OSS20B; verify persistence without changing permissions or making model calls.


## Evaluation-driven next work — 2026-10-27

Priorities after the supervised native Nemotron/E2E exercise:

- [x] Use a new project-scoped chat, real NVIDIA binding and protected tests for a meaningful E2E fix; review code independently and deliver only the verified file.
- [x] Measure actual adapter message count, selected context bytes, reported usage and canonical event intervals; verify history API against SQLite and preserve screenshots.
- [x] Explain known failed-generation reasons safely and label model summaries as recorded proposals.
- [ ] P0: Add a first-class Request changes action tied to the exact proposal and review diagnostics. Keep prior attempts immutable; require explicit bounded inference approval/admission and protect against duplicate uncertain calls.
- [ ] P0: Preserve a durable assistant summary for every turn, including cancelled/failed attempts. Previous task summaries must remain visible after follow-up; distinguish proposed, snapshot-tested and source-applied changes.
- [ ] P0: Build reviewed conversational context/compaction: current goal, relevant prior findings, exact current source and bounded history. Present what was included/omitted; do not replay all chat indefinitely or silently export additional files.
- [ ] P0: Configure the real workbench's host-pinned strict TypeScript runtime. Existing native selected-TypeScript implementation is not advertised by the current legacy real-host setup; Node tests alone missed an initial TS2345. Retain independent compile checks until enabled.
- [ ] P1: Expose safe per-attempt model, elapsed time, token usage, context bytes/file count/message count, timeout and budget details in chat/task details. Distinguish unknown usage from zero and human approval wait from provider time.
- [ ] P1: Add streaming/TTFT, cancellation semantics, queue/load/long-session benchmarks and deliberate provider failure experiments; never retry an uncertain call silently.
- [ ] P1: Improve long titles, duplicate notices, narrow split-panel reading space, earlier-attempt navigation and long-chat virtualization/full-history turn index.
- [ ] P2: Complete standalone engine extraction, skills/MCP/document adapters, clean-machine packaging/security evaluation and commercial account/subscription gates from the existing roadmap.

Ultra evaluation: 3 calls, 1 non-compiling proposal, 1 timeout, 1 reviewed repair. This does not establish a reliable default or justify unattended client work. No staging, commits, pushes, deployments or publishing were performed.

Additional UX observations to address: show a normal Sending state while initial admission is in flight, reserving durable-request recovery wording for uncertain outcomes; explain policy-change/renewal requirements after approved source delivery instead of leaving an unexplained empty model/access selection; retain readable provider/model identity for historical failed attempts without needing successful proposal content. These are pending, not claimed fixed by the timeout-message change.

### Earlier per-turn results — 2026-10-27

- [x] Keep previous terminal task summaries, statuses, checks, application evidence and exact file links inline through follow-ups/reloads, using durable existing records.
- [x] Deduplicate repeated saved task references and avoid duplicating the latest task's result.
- [x] Lazy-load scoped historical evidence near the viewport; bound background read concurrency and cancel queued work on navigation.
- [x] Preserve reading position when delayed historical evidence expands; verify foreign-project failure remains private.
- [x] Strict production frontend build,67 local tests and106 browser regressions.
- [ ] Canonical assistant-role result records and automatic reviewed follow-up context are still separate unfinished work. Inline projections do not close that entire P0 requirement.
- [ ] Direct Request changes / correction continuation remains pending; no new inference scope was created by history rendering.
- [x] Real Windows acceptance: earlier cancelled/failed turns, exact read-only rejected code, no duplicate current result, unchanged7-record chat and reload persistence; native screenshots inspected.
- [ ] Make versioned canonical assistant result records searchable through the existing chat-search API; inline evidence projections are not included in canonical message search yet.

### Exact-proposal corrections — 2026-10-27

- [x] Direct Request changes with exact proposal/context/response identity, explicit consent and bounded owner feedback.
- [x] Reuse canonical revision cycles and original reserved budgets; preserve rejected proposals and protected file scope.
- [x] Expose per-task correction reserve during owner setup, defaulting to the existing one-call behavior.
- [x] Persist unsent feedback drafts and uncertain request identity; recover without retargeting or duplicate inference/history writes.
- [x] Block competing acceptance during unresolved correction requests; retain corrupt journals and explicitly handle confirmed rejection.
- [x] Read-only earlier-proposal comparison, scoped history entries and stale-response protection.
- [x] Browser/client/HTTP-engine/authorization/concurrent replay regressions; no online model calls.
- [ ] General conversational follow-up/context compaction, automatic test-failure repair beyond configured cycles, and canonical searchable assistant-result messages remain separate pending requirements.
- [x] Native correction acceptance through DPAPI, PostgreSQL model binding, real local API/background worker, exact approvals, protected tests, separate source delivery and reload/history.
- [x] Disabled host execution blocks new corrections; concurrent/replayed requests preserve cycle and chat idempotency; provider context carries bounded exact feedback and prior response.
- [x] Optional stale reviewed-scope isolation keeps the local host/history available without registering invalid execution/provider capabilities or repinning dependencies.
- [ ] Fresh independent dependency reviews are required before re-enabling the two quarantined historical Groq E2E scopes; no automatic repair/reapproval was performed.

### Project organization and folder setup — 2026-10-28

- [x] Owner-bound Windows folder picker and explicit main-window native capability.
- [x] Browse entry in the project chooser, compact folder review, stable atomic new-chat registration and preserved existing permissions.
- [x] Single-action folder opening; remove the rejected setup wizard, duplicate review and technical disclosures. Keep validation/recovery internal and advanced execution controls in Settings.
- [ ] Replace prepared-file/runtime prerequisites with task-aware project discovery and supported runtime provisioning. This engine work is not complete; do not claim arbitrary projects can code immediately.
- [ ] Project metadata lifecycle: rename, archive/restore, remove from application without deleting disk files, copy folder path and Open in Explorer.
- [ ] Unified recent-chat view across projects with project names and last activity; retain existing per-project title, pin and archive support.
- [ ] Explicit chat deletion policy for retained task/audit references, with confirmation and clear retention semantics.
- [ ] Separate opt-in machine-control capability with bounded permissions; project Full access must not imply whole-laptop access.

### Normal agent flow priority

- [x] Normal chat uses existing durable model turns without runner profiles, coding connections or source activation.
- [x] Bounded project inventory and allowlisted package metadata; truthful source-review limits.
- [x] Compact composer, real Chat/advanced Build modes, keyboard sending, scoped Working indicator and canonical assistant messages.
- [x] Exact-request recovery, one dispatch, bounded history and matching-draft clearing.
- [ ] Add governed file search/read tools so the agent can inspect source relevant to a request, beyond the current metadata-only context.
- [ ] Add task-aware document/file creation, safe edits, command execution, test discovery and repair loops to the normal agent path. A general3D website cannot yet be autonomously built from normal chat.
- [ ] Replace the legacy advanced connection form with automatic execution configuration and action-specific permission prompts.
- [ ] Recorded expandable activity rows, accurate durations, cancellation UI and streaming reply support. Never substitute fabricated activity.


## Text attachment delivery checkpoint - 2026-10-28

Verified: scoped one-table SQLite schema 21; local-only resumable text/code uploads; inline previews/removal; oversized-paste capture before truncation; canonical ID-bound admission and cleanup; model-selected attachment reading/search; bounded recent attachment reuse on follow-up. File size limit 1 MiB, five new attachments per message, 64 MiB allocation per conversation.

Current milestone remains incomplete: drag/drop/image clipboard, PDF/Office/media adapters, automatic abandoned-upload cleanup, complete attachment export/deletion/encryption policy, immediate pending-message UX, full-history attachment catalogue and independent parallel-chat/Stop UI are pending. No unsupported-format controls were added.


## Document reader phase - 2026-10-28

Implemented shared digital PDF/Office skill, isolated parsers, source/attachment read routing, document-aware previews and evidence warnings. Local real parser/security, scripted chat, browser regression and Windows native acceptance passed (see project memory). Next: OCR/image readers; bounded document search/cache; complete attachment lifecycle/export/encryption; independent multi-chat execution and Stop UI. Do not label image/media or ordinary Jarvis UI document access complete.


## PNG/JPEG English OCR - 2026-10-28

Implemented shared image-text-reading, bounded Pillow normalization/metadata removal, exact-command local Tesseract invocation, geometry/uncertainty, source and attachment routing. Real OCR, synthetic normal chat and browser checks passed; Windows native image-chat acceptance passed (see project memory). Next file-reading milestone: scanned-PDF page rendering/OCR, document body search, then media adapters. Image semantics still needs separately approved vision-provider support.


## Document body search and scanned PDF phase - 2026-10-28

Implemented named-file/attachment literal extracted search, shared locators/redaction, bounded PDFium rendering and local English scan OCR. Parser/security and investigation regressions passed; final browser (129/129) and Windows scanned-PDF search/read acceptance passed; see project memory. Next: explicit page-window selection for longer scans, content-cache design with permission invalidation, media adapters and complete attachment lifecycle.

### Durable outcomes and restart recovery checkpoint - 2026-10-29

Implemented saved failed/stopped outcome projections and transcript rendering from existing canonical model turns. Reload does not require a retained browser journal. Generating turns unknown to the current host are shown honestly and can be explicitly stopped through the exact-turn control, including when the local journal is absent. Automatic replay remains disabled. Planned-without-journal handling, host execution leases/automatic resume and live provider/network-failure evaluation remain open; do not mark the full restart-recovery phase complete.

## Document Agent delivery plan - 2026-10-29

This user-directed capability is the immediate workstream. Earlier incomplete chat/coding phases remain tracked above; this plan does not mark them finished.

| Phase | Deliverables | Exit gate |
| --- | --- | --- |
| DA1 Contracts and Word engine (initial engine slice implemented) | Versioned capability/request/result contracts; separate agent/common/Word boundaries; byte-based inspect, create, targeted edit and DOCX-to-Markdown/JSON; explicit unsupported operations. No new database table. | Real DOCX fixtures retain semantic structure and raw styling metadata; bounds, unsupported constructs, source-hash conflicts, no network/paths, independent content/style checks and package tests. |
| DA2 Visual fidelity and Word output | Controlled renderer discovery, Word-to-PDF, page previews, fonts/assets checks, branded templates, headers/footers/tables/images and expanded edits. | Render every test deliverable; inspect pages; preserve originals; layout/font/pagination differences reported; unavailable renderer fails truthfully. |
| DA3 Artifact lifecycle and MCP | Authorized artifact store; content.md/document.json/manifest/previews; hash/schema/options/policy cache invalidation; bounded jobs, cancel/status and metadata-only logs; local MCP server over the same engine. | Independent client reads/creates/edits/converts in allowed roots; cross-project/path/link/overwrite denials; stale/revoked cache handling; no duplicate engine; MCP contract tests. |
| DA4 Spreadsheet agent | Separate XLSX engine: cell/range inspection, formulas and number formats, styles/themes, charts/images, template-based creation and scoped edits; explicit calculation engine. | Independent workbook inspection and render checks; no execution of untrusted formulas/external links; original values/formulas/styles preserved outside approved edits; export fidelity and unevaluated results explicit. |
| DA5 PDF and presentation agents | Dedicated PDF inspect/create/annotate/conversion routes; PPTX slide/layout/theme/media inspect/create/edit/render; adapters reused where justified. | Physical-page/slide evidence, OCR uncertainty, complex layout tests, no implied lossless PDF-to-editable reconstruction, original and target independently verified. |
| DA6 Media agents | Separate image inspection/generation/edit adapters and video/audio inspection/transcription/generation jobs; provider capabilities, consent/cost controls, provenance and cancellation. | Real supported provider evaluation under explicit grants; no accidental cloud transfer; job/asset limits, partial failure, safe stored media and truthful remote-cancel semantics. |
| DA7 Product integrations | Versioned skills and authenticated Jarvis/Skyra Code invocation; then other projects via MCP/API; useful internal-document dogfooding. | Same canonical jobs/artifacts/permissions; model sees sanitized bounded evidence; document creation/edit/export verified from ordinary chat without engineering setup forms. |

Per phase: inspect actual library API/license/version; prefer maintained adapters; pin isolated dependencies; implement one format/operation slice completely; test errors, scope, corruption and resource limits; run applicable static/secret/dependency checks; update these existing documents. Never stage, commit, push or publish. No client files or online model/media calls in synthetic engine tests.


### DA2 renderer checkpoint - 2026-10-29

- [x] Verify signed/hash-matched native runtime and actual Office version without changing system file associations.
- [x] Host-configured Windows DOCX-to-PDF, fixed private worker/profile, resource limits and cleanup.
- [x] Independent PDF text/page checks, bounded PNG previews, exact source/artifact identity and truthful coverage/font evidence.
- [x] Align new Word theme fonts/accent with the requested creation profile.
- [x] Real two-page synthetic PDF/PNG visual review and separate PDF-only conversion.
- [x] Boundary tests for timeout cleanup, tampered runtime/results, malformed relationships, oversized geometry and partial previews.
- [ ] Expanded versioned templates, headers/footers/images, broader exact edits and complex Word fidelity. DA2 is partially delivered, not fully closed.
- [ ] DA3 authorized artifact lifecycle/cache/jobs and local MCP transport over this same engine; then ordinary Jarvis/Skyra Code integration.
- [ ] Native dependency/advisory/license and untrusted-document isolation release review. Current controls are not an OS sandbox.


### DA3 artifact foundation checkpoint - 2026-10-29

- [x] Reusable owner/project-scoped immutable bundle SDK and opaque hash-bound handles.
- [x] Preserve originals, structured references and generated outputs separately with privacy classifications and manifest identities.
- [x] Exact content/source/request/engine/schema/policy checks for explicit reuse; revalidate current permission generation on access.
- [x] Deny foreign scope, stale grants, traversal/ADS, hard links, changed files, unsupported schema, duplicate output and overwrite.
- [x] Concurrent publication and interrupted-write tests; actual Word create/edit/convert store roundtrip; previously verified native PDF/PNG persistence.
- [ ] Host-owned permission generation persistence/ACL/encryption policy and canonical artifact-handle references; no implicit auth/database integration.
- [ ] Retention/quotas, reviewed incomplete-bundle cleanup and automatic cache index/eviction.
- [ ] Canonical bounded document jobs/status/cancellation/restart handling and metadata-only host logging.
- [ ] Authenticated local MCP transport and ordinary Jarvis/Skyra Code adapters. DA3 is partially implemented, not complete.


### DA3 document execution checkpoint - 2026-10-29

- [x] Shared DocumentJobRequest/DocumentJobs SDK over existing format engine and artifact store.
- [x] Bounded global/per-actor queues, detached request specs and exact-ID idempotency.
- [x] Owned status/Stop with physical capacity retained until draining and no late completed handle.
- [x] Versioned metadata-only journal, single OS writer lock, atomic file replacement and safe failure categories.
- [x] Interrupted restart reconciliation without replay, corrupt-record preservation and persistence-fault handling.
- [x] Metadata-only logging callback/diagnostics and deterministic shutdown/context manager.
- [x] Real Word job pipeline, actual abruptly terminated test-host recovery and race tests.
- [ ] Application canonical repository/permissions/handle references and journal ACL/encryption/retention/quotas.
- [ ] Native process-level cooperative termination beyond existing deadlines; current Stop withholds delivery and drains.
- [ ] Authenticated MCP adapter and ordinary Jarvis/Skyra Code invocation; these SDK operations are not yet model/chat endpoints.


- [x] Real native-job acceptance identified and corrected Windows deep artifact-path publication failure; preserve full identities using one shared private-root path helper and add a >260-character storage regression.


### DA3 MCP protocol checkpoint - 2026-10-29

- [x] Inspect/pin official SDK artifact and exact public API/license metadata; hash-verify isolated dependency wheels.
- [x] Host-bound principal/project, approved snapshots, explicit operation/Stop policy and revocation-safe results.
- [x] Strict typed schemas, authoring guidance, bounded status/metadata/reference tools and safe error codes.
- [x] Four physical transport slots retained through cancelled waits; no arbitrary paths or model-facing binary data.
- [x] Official in-memory/current/legacy and separate stdio-client tests; real Word read/create/edit/convert and native PDF job.
- [x] Reference canary redaction, Unicode windows, foreign scope, malformed input, Stop, revocation and callback-error tests.
- [ ] Product host identity/permission/source registry and canonical repository/handle integration.
- [ ] Ordinary Jarvis/Skyra Code tool registration, background service lifecycle, artifact download/preview UI and user acceptance.
- [ ] Remote authenticated MCP/HTTP transport, public-ingress framing/rate hardening and broader product release review.

The local MCP SDK implementation exists; loading the skill or building a wheel does not activate it in the running applications.


### Document application integration - 2026-10-29

- [x] Canonical conversation-owned DOCX input snapshots and exact-byte revalidation.
- [x] Local scope/tamper/concurrent-folder-removal tests and existing attachment/chat regressions.
- [ ] Persistent host permission generations and conversation-owned document job references.
- [ ] Register document tools in ordinary chat with progress, Stop and output retrieval.
- [ ] End-to-end application UI acceptance; no live provider calls were made in this checkpoint.


### Canonical document job adapter checkpoint - 2026-10-29

- [x] Conversation-owned deterministic job references and hash-bound idempotent admission.
- [x] Trusted host authorization/principal injection with access rechecks.
- [x] Owned status/Stop, idempotent observed status history and metadata-only artifact catalogue.
- [x] Bounded host binary chunks with current permission recheck before release.
- [x] Independent chat execution, cross-chat denial, principal-change and download-revocation regression tests.
- [ ] Persistent permission generations, host lifetime wiring and ordinary-chat tools/routes/UI acceptance remain required.


### Document output route and display checkpoint - 2026-10-29

- [x] Host-injected authenticated status/Stop/artifact/content route installer, no public job submission.
- [x] HTTP authentication, foreign-conversation, malformed-reference, download-range and revocation coverage.
- [x] Compact validated document activity rendering and truthful cancellation/visual-verification wording.
- [x] Presentation tests and desktop TypeScript/production build.
- [ ] Persistent host grants/lifecycle, application route activation, native bridge and output controls remain pending.


### Document host lifecycle checkpoint - 2026-10-29

- [x] Existing canonical policy versions reused for persistent permission generations; no extra database.
- [x] Thread-local Core authorization and live folder identity checks; revoke/regrant invalidates old jobs.
- [x] Full-only private authoring; Ask/read-only creation denied.
- [x] Workbench runtime detection, authenticated route installation and app-owned worker shutdown.
- [x] Automatic canonical progress records, idempotent restart observation and real isolated DOCX/download acceptance.
- [ ] Model-selected document tools, native route bridge and output controls still pending.


### Normal chat document tool checkpoint - 2026-10-29

- [x] Model-selected private DOCX creation, owned status and artifact metadata through normal chat.
- [x] Shared creation format guidance, strict operation envelopes and model-supplied identity/path denial.
- [x] Deterministic submission identity, canonical background progress and no duplicate job on completed-turn replay.
- [x] Read-only bypass rejection and truthful queued/running replies.
- [x] Compact validated document tool result summaries, TypeScript/build and presentation checks.
- [ ] Native output download/Stop controls, additional document operations and live-provider/product acceptance remain pending.

## Follow-up from synthetic NVIDIA acceptance - 2026-10-30

- [x] Execute the approved 12-call synthetic normal-chat trial and retain a durable reservation ledger.
- [x] Align advertised read bounds with validator; add explicit single-action guidance and opt-in NVIDIA schema output.
- [x] Refresh scoped document status between model rounds without replacing historical receipts.
- [ ] Verify model capability selection in the normal provider configuration before enabling schema output broadly.
- [ ] Prevent redundant document creation and require task-level completion evidence; live-revalidate chained conversion/reference.
- [ ] Improve draft factual grounding: do not invent contact details, operating hours or current implementation.
- [ ] Resolve repeatable native renderer conversion timeout without weakening process/resource boundaries.

## Document reliability follow-up implementation - 2026-10-30

- [x] Publish reusable Word create/edit schemas through MCP and coding contracts.
- [x] Validate creation content before journal admission/worker dispatch, including table column equality.
- [x] Return safe actionable repair feedback without creating a failed/phantom job.
- [x] Add host-guided next_actions reusing exact job references for conversion/reference workflows.
- [x] Prove offline invalid-spec repair and real Word-to-Markdown-to-reference workflows in normal chat.
- [x] Enable verified Nemotron JSON-schema transport in the normal provider factory, keeping other model defaults.
- [ ] Live-revalidate corrected model behavior and factual grounding when a new provider-call allowance is available. The previous 12 calls remain exhausted.
- [ ] Resolve native renderer reliability. Latest bounded diagnostic timed out during the version probe; earlier attempts reached conversion timeout. Cause is not established. Do not increase limits or claim PDF readiness.

## Native failure handling continuation - 2026-10-30

- [x] Preserve safe typed native failure codes through journal restart and canonical chat history.
- [x] Map failures to user-facing explanations in saved activity and document outputs without raw error details.
- [x] Retain legacy status compatibility and withhold download controls for failed jobs.
- [x] Compare native environment variants under unchanged deadlines; do not adopt unsupported changes.
- [ ] Establish reliable native cold-start/conversion behavior and repeatable visual acceptance. Latest environment comparison passed both variants but does not invalidate earlier timeouts.

## Normal-chat reliability continuation - 2026-10-30

- [x] Add one bounded response-format correction inside the existing four-call limit.
- [x] Keep transport errors, unsupported actions/authority fields and oversized responses fail-closed.
- [x] Preserve existing document jobs/evidence across format correction without replay.
- [x] Preserve observed numeric usage after a later provider timeout; isolate snapshots across concurrent chats.
- [x] Display compact correction progress and explicit unverified completion without raw JSON or extra setup dialogs.
- [ ] Live-revalidate model behavior with a separately authorized call allowance; previous 12 NVIDIA calls remain exhausted.
- [ ] Complete general coding edit/test/repair and commercial release acceptance; this format-recovery change does not complete those goals.


## Document reuse phase - 2026-11-04

Implemented content-based per-turn job identity, no replay of uncertain recorded admission, terminal-state preservation, bounded repeated status observation and compact reuse/unconfirmed history. Added synthetic worker, chat-loop, presentation and browser regressions. Live model quality and intermittent native PDF renderer reliability remain separate validation work; this phase changes no renderer execution policy.


## Current remaining gates after document reuse - 2026-11-04

Historical pending entries above describe their checkpoint, not the current implementation. Identical per-turn document reuse, native output controls and model-selected document operations are implemented. Remaining: live revalidation of chained authoring/conversion/reference quality under a newly authorized provider budget; task-level completion evidence for broader goals; factual grounding for user-supplied business details; reproducible native renderer timeout diagnosis; reviewed security findings, crash-safe billing reconciliation and commercial release gates. Non-identical model-generated specifications are intentionally not merged automatically.


## Final document status phase - 2026-11-04

Implemented a final owned-job status guard for normal-chat answers, including deduplication, late cancellation, scope unavailability, pending source work and artifact presence. Added offline unit/integration regressions and rebuilt the backend wheel. This closes the late execution-state gap; broader task acceptance, factual grounding, live provider evaluation and native renderer reliability remain pending.


## Authoritative agent delivery plan - 2026-11-04

This section supersedes earlier delivery ordering and stale unchecked boxes. It is a PLAN, not a claim that the target features exist. Existing implemented capabilities stay reusable. Priority returns to the ordinary-chat coding loop; document refinements only block this path when correctness/security requires them.

### Verified starting point

- Separate Windows desktop/client, project selection, canonical chats/history and provider configuration exist.
- Bounded read/search/list/local-Git investigation and file/document skills exist.
- Scoped proposal/protected-test/source-delivery workflow exists separately; arbitrary-project plan/edit/test/repair in ordinary chat is incomplete.
- Concurrent host-owned chats, selected-turn Stop and multiple recovery/attachment controls exist; complete fairness/restart/network coverage remains open.
- Document authoring/conversion/status/output controls, reuse/no-replay and final execution-status guard exist. Semantic/visual task acceptance and reliable native PDF cold starts remain open.
- Shared runtime/storage still depends partly on Jarvis. No standalone-engine, commercial-security or general autonomous coding completion claim.

### Phase A - Goal and runtime foundation

Deliver: map existing canonical entities and execution paths; define Goal, AcceptanceCriterion, AgentRole, ToolCapability, Step, Evidence and Outcome contracts using current storage where possible. Add explicit lifecycle transitions, immutable scope, versioned instructions, bounded budgets and checkpoint ownership. Build ports around existing provider/policy/storage/tools before extracting them.
Exit: a goal can be created/resumed/paused/cancelled with its original requirements and history preserved; duplicate admission does not dispatch twice; ambiguous/unknown outcomes reconcile safely. No broad table creation or second orchestrator.

### Phase B - Ordinary-chat planning and safe file changes

Deliver: inspect an arbitrary approved project; derive conventions; form a concise editable plan and acceptance criteria; ask only material questions. Introduce scoped create/patch/delete and per-file diff review through chat, expected hashes, project conflict locks and concrete inline approvals. Distinguish proposed/applied changes and preserve user edits. Detect prerequisites on demand instead of requiring an onboarding wizard.
Exit: through the UI, create a small useful internal feature and modify an existing one, reject stale/conflicting/out-of-scope changes, survive approval interruption and explain partial-apply/undo limits. Independent protected tests verify actual disk contents.

### Phase C - Build, test, review and repair loop

Deliver: manifest/lockfile runtime discovery, safe structured process execution, bounded provisioning when authorized, build/type/unit/browser checks, exit/artifact evidence and process cleanup. Add reviewing/testing role contracts using the SAME coordinator. Convert concrete failures/findings into bounded repair tasks. Accept completion only after all required acceptance criteria have valid current evidence; mark unsupported or skipped checks honestly.
Exit: deliberately introduce and repair real build/test failures through normal chat; review catches an independently seeded defect; protected tests cannot be rewritten to claim success; no-progress/attempt/deadline limits pause with useful evidence. A successful loop does not stage, commit, push or deploy.

### Phase D - Durable autonomous/background execution

Deliver: checkpoint recovery, fair bounded scheduling, separate chat state, conflicting-write locks, action idempotency, network/provider outage handling and lightweight lease/heartbeat monitoring. Preserve observed/unknown usage distinctly. No automatic replay of uncertain mutations or paid calls. Owner can stop, pause and resume exact tasks; host shutdown has explicit behaviour.
Exit: two independent chat goals survive view switching/reload; stopping A preserves B; kill/restart at dispatch/write/test boundaries does not duplicate work; offline/rate-limit/disk-full cases are recoverable. Overnight synthetic acceptance runs within approved budgets and has no silent stuck tasks. Windows sleep/power loss is not misrepresented as available execution.

### Phase E - Supervised E2E Suite dogfooding (starts once B/C work)

Deliver: choose useful skyra-e2e-suite backlog tasks with fixed acceptance tests; open that project and give prompts through ordinary chat. Inspect each generated diff, test/browser output, user-facing response, recovery and context/call telemetry. Send concrete correction prompts and fix reusable agent defects rather than hardcoding project answers. Then repeat on two other useful internal projects with different architectures.
Exit: three project evaluations with reproducible task definitions, independent evidence and defect analysis. Record accepted-task rate, repair rounds, regressions, context/calls/tokens, response time and unknown costs. Synthetic fixtures and provider probes are not coding-quality benchmarks. Live evaluation requires a current scoped call allowance; old grants remain exhausted.

### Phase F - Standalone runtime and Jarvis orchestration

Deliver: remove sibling source/runtime dependency through reviewed ports and independent packaging; preserve canonical histories and policies. Jarvis submits a goal plus scope, observes events/results and pauses/cancels through authenticated API. Desktop and background delegation use the same coordinator and evidence. Add role delegation and dependency scheduling without letting children expand parent authority.
Exit: independently install/start/restart Skyra Code without sibling source imports; Jarvis completes one delegated coding task without opening the coding UI, and the same task is visible/controllable in Skyra Code. Revocation, spoofed identity, duplicate delegation and lost-response tests pass. Jarvis UI remains separate.

### Phase G - Additional specialists and reusable capabilities

Deliver incrementally: research with citations/source freshness; project-document authoring with factual/format acceptance; management summaries grounded in task records; maintained role/skill versions; local model adapter; individually reviewed MCP/OAuth connectors. Extend Office/media skills as actual workflows require them. Research and document roles may reuse current tools before receiving standalone product/UI features.
Exit per capability: bounded scope, retained provenance, independent result verification, revocation/secret handling, failure recovery and reusable desktop/Jarvis contracts. No all-format/all-provider/all-app claim or unreviewed remote skill installation.

### Phase H - Product release

Deliver: final UX/performance/accessibility pass; comprehensive dependency/native/security review; authentication/accounts and tenant isolation; BYOK/managed-provider separation; enforceable entitlements/rates/usage; installer signing, secure updates, migrations/rollback and privacy/retention/export/deletion. Ads remain a separate later product decision.
Exit: repeatable clean-machine install/upgrade, independent security assessment, tenant/billing abuse tests, reliability/load acceptance and documented residual risks. No public launch based solely on local test counts.

### Rules applying to every phase

- Trust modes: Ask, approved low-risk automation and project Full access. The server checks each action; machine-wide scope is a separate explicit grant. UI labels never grant authority.
- One table at a time only when an actual persistence gap requires it: schema review -> migration -> service/API/UI -> tests/recovery -> documentation. Preserve existing SQLite/PG ownership until a separately justified migration.
- No loop is unbounded. No-progress, exhausted budgets, unresolved requirements, denied access or unavailable infrastructure cause an honest pause/failure, not fabricated success.
- Keep staged/committed/pushed state untouched. No new provider calls under expired grants. Update existing documents, not per-task Markdown files.

Next implementation slice: Phase A goal/acceptance contract integrated with current normal-chat state, followed directly by the first Phase B file-change journey. Resolve applicable security issues in each touched boundary; do not spend further phases exclusively polishing document status.


## Phase A initial implementation - 2026-11-04

Implemented: bounded proposed-plan contract, host-bound goal/original-message identity, proposed steps/unverified acceptance checks, explicit assumptions/questions, one proposal per turn, canonical history persistence, same-turn context retention and compact chat summary. Existing permissions, four-call and context budgets preserved. Stop, repeated plans, malformed authority/status fields and completed-turn replay are covered offline.

Phase A remains PARTIAL: explicit cross-turn continuation/revision, acceptance-evidence lifecycle and durable goal scheduling are not delivered by this slice. Next: bind user follow-ups/revisions explicitly to existing goal identity without heuristic client-specific rules, then introduce the scoped normal-chat file-change journey from Phase B. No new database table is currently justified.


## Goal continuity and initial change-review slice - 2026-11-05

Implemented: bounded same-chat plan discovery; explicit recall with plan/request hash binding; retained criteria after history omission/restart; host-linked proposed revisions; readable recalled-plan details. Initial Phase B slice: read -> exact-text change proposal -> readable before/replacement review, with current-source hash, unique-match, secret/path/link/size/encoding checks and no writes. Plan/read/propose/answer shares the existing four-call budget and bounded final notices.

Remaining major gates: owner-approved application into the governed workspace, create/delete/multi-file transactions and conflict coordination; normal-chat build/test/repair using protected verification; semantic acceptance evidence and durable execution state; fair restart/network recovery; live model evaluation; standalone runtime/Jarvis/commercial gates. Recall is not execution resume. Existing snapshot delivery was not weakened or bypassed. Next coherent slice is proposal approval/application using the existing tested-snapshot ownership and permission boundaries, followed by actual verification/repair. No extra setup wizard or speculative database table.


## 2026-11-05 — Owner-reviewed snapshot verification

Implemented: inline proposal verification review; explicit native-account consent; durable intent reconciliation/withdrawal; per-step Ask approval; pause/resume/stop; before/after evidence; dispatch-time approval checks; read-only model observation. Next: generic project/runtime onboarding, bounded diagnostic feedback and supervised repair, multi-file/new-file operations, then independently reviewed source delivery. These remain incomplete; snapshot success is not overall goal completion.


## 2026-11-05 — Bounded failure feedback and correction proposals

Implemented bounded failure feedback and a scripted end-to-end correction-proposal journey (observe failure -> read original source -> propose correction -> honest final response). Next remain: review a revised snapshot against a controlled fresh baseline, bounded supervised retries, generic runtime onboarding and separately reviewed source delivery. Do not call this an autonomous repair loop or a production-ready coding agent.


## 2026-11-05 — Independently verified revision snapshots

Implemented owner-approved revised verification from a clean private baseline, preservation of failed snapshots, deterministic restart resolution, admission rollback/recovery, stale-baseline rejection and Ask/cancel coverage. Remaining: bounded autonomous repair orchestration, generic project/runtime onboarding, multi-file/new-file ordinary-chat changes and separately reviewed source delivery for private revisions. Existing delivery must never substitute the registered snapshot when its hashes differ from revision evidence.


## 2026-11-05 — Reviewed project-file delivery

Implemented complete supervised path: proposal -> owner-approved snapshot tests -> safe failure feedback -> revised private snapshot -> passing checks -> separate owner-reviewed source delivery -> durable receipt/current-file check. Covered pending cancellation, Ask action approval, lost response recovery, stale inputs and post-write interruption. Remaining: bounded autonomous repair scheduling, generic runtime onboarding, multi-file/new-file ordinary-chat proposals, release security review and live model quality evaluation. No claim of a completed autonomous commercial agent.


### Confirmed source-baseline continuation

After a successful chat-scoped source delivery, the next owner-approved task may derive a private baseline from that canonical delivery task's tested input hashes. The registered resource, file selection, protected tests and original snapshots remain unchanged. All selected project files must match the confirmed delivery; unrelated edits and uncertain/pending delivery receipts are rejected. The new approval records baseline_delivery_task_id and the baseline digest. Private manifest/baseline checks, native test approval and separate delivery approval still apply. This enables repeated supervised tasks without silently rebinding registrations or overwriting old snapshots.


## 2026-11-05 — Verified source-effect recovery

Implemented observed recovery of interrupted and terminal-failed source effects; baseline confirmation without delivery claims; immutable attempt history; deterministic no-replay guard; lost-response recovery; stale/divergent/tampered evidence rejection; continued supervised work after confirmed recovered delivery. Remaining: bounded autonomous repair scheduling, generic runtime onboarding, multi-file/new-file chat proposals, live model quality evaluation and release security review. Recovery intentionally cannot force, restore or resolve unverifiable/divergent source.


### Goal investigation foundation (2026-11-05)
- [x] Canonical bounded goal phases, original-request preservation and model/folder/protocol binding.
- [x] Controller-only review/confirm, durable intents/withdrawal, read-only status and pause/resume/stop APIs.
- [x] Background continuation using the existing chat dispatcher; uncertain-generation no-replay boundary.
- [x] Distinguish automated goal instructions and hide private goal metadata in history.
- [x] Typed desktop goal client, narrow native goal routes and inline approval/progress/control UX.
- [ ] Explicitly delegated Jarvis goal access; controller ownership is currently required.
- [ ] Coding/review/testing goal loop with independently evidenced acceptance and existing source-write controls.
- [ ] Live-model evaluation under a separately approved provider-call allowance.


### Desktop goal phase (2026-11-05)
- [x] Typed goal client and strict scope/budget decoding.
- [x] Narrow native goal routes; review POST remains read-only and mutations retain uncertainty.
- [x] Inline owner consent, progress, pause/resume/stop and recent-plan discovery.
- [x] Durable approval/control recovery across reload, with no automatic approval resend.
- [x] Current-chat Send blocking, independent chat navigation and network recovery checks.
- [x] Lazy goal/chat-file chunks and compact light/dark presentation.
- [ ] Explicit delegated Jarvis goal grants; owner/controller authorization is still required.
- [ ] Complete coding/review/testing goal loop and independent acceptance verification.
- [ ] Resolve the existing native PDF renderer timeout and outstanding security findings.


### Goal proof bridge phase (2026-11-05)
- [x] Read-only canonical proposal-verification projection scoped to the goal/chat.
- [x] Keep evidence visible after investigation Stop and deadline expiry.
- [x] Strict typed summary decoding and backward compatibility with older goal responses.
- [x] Observe separately approved verification/delivery progress without hidden work or model calls.
- [x] Actual private-snapshot and separately approved source-delivery tests on synthetic projects.
- [ ] Full automatic coding/review/testing goal continuation and independent acceptance evaluation.
- [ ] Explicit delegated Jarvis goal authority.
Existing native PDF timeout and unresolved security review remain separate open items.


### Reviewed correction-loop phase (2026-11-05)
- [x] Bind and review a confirmed failed verification within the original goal allowance.
- [x] Stable confirmation, read-only lookup and withdrawal; no uncertain-call replay.
- [x] Freeze failure/source context and retain it through pause/resume without refunding rounds.
- [x] Inline consent/recovery and narrowly allowed native routes.
- [x] Actual scripted-model failure -> correction -> separately approved passing private revision, preserving failed evidence and unchanged project source.
- [ ] Policy-authorized unattended correction loops and full goal acceptance evaluation.
- [ ] Delegated Jarvis authority and live-model quality evaluation under an approved allowance.
Existing native PDF timeout, PostgreSQL opt-in checks and security review remain open.


### Owner outcome acceptance (2026-11-05)
- [x] Canonical owner-reviewed outcome acceptance for delivered, verified coding proposals.
- [x] Terminal dispatch/control guards, hash-bound criteria and interrupted-response recovery.
- [x] Inline desktop review and strict native/client contracts.
- [ ] Independent evaluation of complete goal acceptance remains separate from human acceptance.
- [ ] Unattended policy-authorized loops, delegated Jarvis grants and live-model quality evaluation remain open.
Existing native PDF timeout and outstanding security findings remain open.


### Native document rendering recovery (2026-11-05)
- [x] Resolve the configured native DOCX/PDF rendering timeout with narrow Windows profile environment support.
- [x] Bound version-probe output and preserve timeout classification without inherited pipe draining.
- [x] Package and byte-verify the reusable skill; install its wheel only in the private document test runtime.
- [x] Real chat conversion and styled two-page PDF/preview smoke checks pass.
The historical native-PDF exclusion above is superseded by this verified fix. Independent goal evaluation, delegated Jarvis grants, unattended policies, PostgreSQL opt-in checks and security signoff remain open.


### Approved investigation recovery (2026-11-05)
- [x] Host lifecycle supervisor for already-approved investigation recovery.
- [x] Recover missed callbacks and undispatched plans; retain original budgets/deadlines.
- [x] Skip uncertain generation, changed providers, terminal goals and foreign actors.
- [x] Bounded indexed discovery, rotating cursor and throttled safe failure logging.
- [x] Read-only desktop observation and real background-dispatcher acceptance.
- [ ] Explicit policy grants for unattended verification/correction/source delivery.
- [ ] Delegated Jarvis grants and independent whole-goal acceptance evaluation.
The supervisor is bounded investigation recovery, not a complete unattended coding/review/testing loop.


### Owner-approved automatic failure investigation (2026-11-05)
- [x] Single-goal, owner-reviewed automatic failure-investigation policy.
- [x] Canonical consent/revocation/withdrawal and no-resend request recovery.
- [x] Supervisor-triggered correction proposals within original rounds/calls/deadline.
- [x] Separate native verification and source-delivery authority preserved.
- [x] Revocation before dispatch and during a model request; no wasted Resume reservation.
- [x] Inline typed desktop controls and narrow native routes.
- [ ] Policy grants for automatic protected verification and source delivery.
- [ ] Fresh-grant policy revision/re-enablement, delegated Jarvis authority and independent goal acceptance.
Revocation is intentionally final per goal in this version; no full unattended coding/testing loop is claimed.


### Scoped correction verification (2026-11-06)
- [x] Owner-scoped native correction-verification policy with Full-access prerequisite.
- [x] Existing four-step workflow queuing under a distinct capability, not a fake controller.
- [x] Protected-test/source/profile/executable/permission/deadline validation.
- [x] Worker protocol marker and execution-time/poll-time revocation checks.
- [x] Source-delivery separation, strict API/client/native transport and inline consent recovery.
- [x] Cancellation is not classified as a code fault for automatic investigation.
- [ ] Explicit scoped source-delivery policy and independent whole-goal acceptance.
- [ ] Multi-proposal-per-round verification policy, delegated Jarvis grants and live-model quality evaluation.
A running registered worker is required; this phase does not install/start a general project worker or claim a self-contained unattended product.
