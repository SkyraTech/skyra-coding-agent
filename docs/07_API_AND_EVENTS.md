

## Turn-scoped document orchestration - 2026-10-30

POST /v1/model-turns/{turn}/stop may additionally return document_cancellation with bounded cancelled/unavailable counts for an interrupted response. The client validates these counts and never converts an unavailable cancellation into a confirmed stop. No new public submission, authority, timeout or filesystem parameter was added. Existing document-only Stop remains independent.

coding.document_requested optionally includes a trusted canonical turn_id. coding.document_dependency contains turn_id, source job_id and phase (waiting/ready/source_terminal/deadline), never source content or hidden reasoning. Dependency results distinguish source-pending/source-terminal and confirm that no dependent operation was submitted. Known numeric provider usage is retained in model_turns.usage even when Stop discards a final reply; this is observed token metadata, not a charge/free-tier estimate.

## Current document API - 2026-10-29

All document output endpoints require an authenticated owner/controller and a canonical conversation/job reference. GET /v1/conversations/{conversation}/documents/{job} returns allowlisted status; POST .../{job}/stop cancels delivery without claiming an OS kill; GET .../{job}/artifacts returns metadata; GET .../{job}/content?name=...&offset=...&limit=... returns verified base64 chunks (maximum 32,768 decoded bytes). Native transport permits fixed artifact filenames and rejects unknown/duplicate query keys, paths and oversized ranges. GET status has no history-write side effect.

Model document requests carry no actor/project/root/handle authority. Create/edit specifications are capped at 16 KiB; document references at 2,000 Unicode characters. Job submission identities are deterministic per canonical turn/round. coding.document_requested and coding.document_status are metadata-only canonical history records. Native save_document_output is a separate explicit user action with a bounded byte payload and fixed suggested name; no model tool may select a filesystem destination.

## Project model binding routes — 2026-10-26

Controller-only, canonical project ownership checked before operation:

- GET /v1/projects/{project}/model-bindings: schema_version 1, project_id, bounded binding list. May restore valid in-process provider registrations; creates no grant/task/call.
- POST /v1/projects/{project}/model-bindings/create: canonical UUID model_id/request_id, key_slot, max_output_tokens (256–8192), timeout_seconds (15–120). Strict extra-field rejection. Returns immutable binding projection, runtime provider alias and starts_work=false. Source/budget approval is separate.
- GET /v1/projects/{project}/model-binding-requests/{request_id}: binding projection or null, scoped to current owner/project.
- POST /v1/projects/{project}/model-bindings/{binding_id}/disable: repeatable disable acknowledgment. No key read, generic provider URL, implicit task submission or re-enable endpoint.

Binding projections exclude private credential IDs, key fingerprints, ciphertext and connection DSNs. Reused request with different content returns conflict; unavailable binding storage/configuration is sanitized; offline runtime does not prevent metadata registration, lookup or revocation. A metadata registration may have committed before a lost response: persist and reconcile the original request. Existing coding-setup preview/confirm remains responsible for disclosure of exact source, protected commands, permissions and call budgets.

## Read-only protected key/model projections — 2026-10-26

Controller-only `GET /v1/provider-credentials` returns schema_version 1 and credentials containing provider_id, provider_code, key_slot, is_enabled and protection_scheme. It returns no secret, ciphertext, key fingerprint or private connection data. Controller-only `GET /v1/provider-models` returns schema_version 1, owner-scoped enabled/available model projections, latency_status=not_benchmarked and account_cost_status=unknown. Invalid/missing authentication is handled by the canonical boundary; delegate roles are denied. Database/configuration failures are sanitized 503 responses. No native POST route for credential/model import, arbitrary discovery URL or inference was added. Both import/discovery are explicit host CLI operations, not implicit GET side effects. Reload saved models reads PostgreSQL only.

## Provider catalogue API — 2026-10-26

Controller-only routes mounted by the standalone workbench host, using the canonical principal:

- `GET /v1/model-providers`: schema_version 1, opaque owner scope_id, host adapter metadata, up to 100 providers.
- `POST /v1/model-providers/create`: provider_code, display_name, adapter_key, base_url, is_enabled, canonical UUID request_id.
- `POST /v1/model-providers/{provider_id}/update`: same metadata plus expected_revision.

Mutation acknowledgment: `{provider, replayed, request_id}`. Provider projection includes provider_id, metadata fields, revision and database timestamps; excludes owner and receipt hashes. All extra body fields are rejected. No API-key, arbitrary request, model invocation or delete endpoint. A reused request with changed content, duplicate code or stale/missing owned row returns 409; unavailable/unconfigured PostgreSQL returns sanitized 503; validation returns 422. Only the caller's rows are visible. Revision/canonical operation hashes guard safe retry. Lost acknowledgments require the same saved request identity; superseded update receipts can conflict. Catalogue state changes do not create canonical coding tasks or chat messages.

### Optional live task observations
`GET /v1/coding-tasks/{task}` includes optional `diagnostics` on compatible hosts. Fields: `observed_at`, `last_progress_at` and `next_due` are finite nonnegative epoch seconds; `runner_state` is `never_seen | recent | in_progress | stale`; `runner_age_seconds` is null or finite nonnegative seconds. Scope checks are identical to the task read. These fields contain no source, prompts, credentials or raw errors. Worker contact is a Core observation, not OS process health. Clients must support older task responses without diagnostics.

Changing diagnostics are deliberately excluded from submit/lookup/cancel receipts and durable conversation observations. Stable request identities still deduplicate commands and model-call reservations. A refresh does not create work, claim a lease, grant model calls or renew approvals.


### Source delivery handoff
Owner-controller routes: `GET /v1/coding-tasks/{task}/source-delivery` lists run-bound registered targets and canonical receipts. `POST .../preview` takes `{target}` and returns a fingerprinted review with destination, mode, policy version, source-grant consequence and canonical diff. `POST .../confirm` takes `{target, expected_sha256, request_id}` (request ID 1..128 characters), returning a canonical delivery receipt. `POST .../request` and `POST .../withdraw` take `{request_id}` and return `{delivery: receipt | null}`. A null withdrawal is durable and blocks delayed confirmation of that intent. An admitted withdrawal returns the existing task and is not cancellation.

The worker-only existing `/v1/runner/tick` may return `delivery` in addition to its coding/assignment result. Generic policy mutation, source filesystem access and `/v1/deliveries/{task}/advance` remain forbidden to the standalone renderer. Unknown routes and query expansions remain rejected. No new credential scopes or schema version are introduced.


### Bounded latest conversation pages - 2026-10-25
GET /v1/conversations/{conversation}/message-page?before=0&limit=20 returns {messages:[{id,role,content}],has_more:boolean,next_before:integer}. before=0 selects newest messages; a nonzero exclusive cursor must identify a message in the same owned conversation. limit1..50, cursor0..signed64 maximum. Messages within a page are chronological. next_before equals the first returned ID when older rows exist, otherwise0. Empty pages return no cursor. Controller/agent principal and project checks match the existing messages route; coding-agent/worker credentials cannot use it. Reads never create tasks/messages or reserve model calls. Invalid query/cursor uses the existing422 validation response; forbidden scope403. The legacy after/limit messages route is unchanged.

Native IPC explicitly allows only this GET route with bounded before/limit keys; unknown, duplicate, encoded and mutation parameters remain rejected. Desktop validates strict increasing unique safe IDs and cursor binding, merges immutable pages without duplicates, preserves the older cursor during status refresh and resets it on session change. Response-too-large retries a single-message page without silently truncating source/history. Both desktop and canonical service must be updated together; older hosts do not provide this additive endpoint.


### Owned chat organisation - 2026-10-25
POST /v1/projects/{project}/chat-catalog accepts {search?:string(max120),archived?:boolean(defaultfalse),limit?:integer(1..100,default50)} and returns {project_id,chats,has_more}. Each chat has id,title,custom_title,pinned,archived,revision,message_count. Search is Unicode-casefolded literal TITLE search, including automatic titles from the first instruction; it is not message-body search. Results order pinned first, then latest recorded conversation-creation/message-append event ID, with conversation order as a legacy fallback. A newly created blank chat therefore stays discoverable; no timestamps are invented. Desktop requests50 and shows a refine-search notice when more match. Catalogue POST is a read, with no model calls or task admission. Native transport excludes it from mutation-uncertainty reporting.

POST /v1/conversations/{conversation}/chat-metadata accepts request_id(1..128),expected_revision(nonnegative safeinteger), and at least one title(string1..120 or null reset),pinned(boolean),archived(boolean). Missing fields preserve current values; null flags are rejected. Owner-controller access and project ownership are required for both routes. Titles reject control/format characters; values are bound SQL parameters. Wrong revisions return409; identical normalized request identity recovers the original immutable receipt even after later edits. Reusing an identity with different edits conflicts. Successful changes advance revision once and record an ID-only event, not the title or chat text.

Client recovery persists only the bounded chat-edit intent, never credentials. Network/response uncertainty locks editing until the same intent is reconciled. Definitive conflict/validation rejection may be explicitly discarded and refreshed. Invalid local recovery data is retained and blocked. Archiving never deletes messages, changes policy, cancels tasks or hides protected evidence from the owning account.

## Read-only message search and context routes — 2026-10-25

- `POST /v1/projects/{project}/message-search`: `{query:string(1..120 code points),include_archived?:boolean=false,include_tools?:boolean=false,before?:safeInteger=0,snapshot?:safeInteger=0,limit?:integer(1..50)=20}`. Returns `{project_id,query,snapshot,results,has_more,next_before}`. Each result has `conversation_id,message_id,role,title,archived,snippet`. IDs descend within the project-bound snapshot. Continuation uses the returned snapshot and exclusive before cursor. Native dispatch retains POST while treating this as a read, with no mutation-uncertainty classification.
- `GET /v1/conversations/{conversation}/message-window?message={positiveSafeId}&limit={1..50}`: bounded contiguous message page plus `project_id,conversation_id,anchor_id,has_newer`. The exact anchor must belong to the authorized conversation. Existing older-page cursor semantics are retained.
- `GET /v1/projects/{project}/chats/{conversation}`: `{project_id,chat}` using the existing metadata projection; the conversation must belong to that owned project.

All routes require controller authorization and project ownership. They emit no transcript/task events and do not grant execution permission. Results are validated again in the TypeScript client for scope, types, ordering, snapshot/cursors and anchor presence. Search does not consume provider reservations. Canonical schema remains20.

## Proposal review projection — 2026-10-25
No new route is introduced. The desktop uses the existing authenticated `GET /v1/repair-proposals/{proposal}` result: `id`, `project`, `state`, context/response SHA-256 receipts, selected `context.files` and normalized `response.patches`. File context includes `path`, `sha256`, `content`, `protected`, and explicit `exists:false` when absent. Patches include `path`, `expected_sha256`, `old`, `new`. The client validates target/input bindings and computes proposed text for display only; the host independently enforces freshness and execution permissions. Existing accept-proposal receipt payloads and source-delivery APIs are unchanged.

## Historical task reads — 2026-10-26
No new host endpoint is introduced. Desktop navigation reads `GET /v1/coding-tasks/{task}`, validates schema/project/session/task bindings, then reads the bound proposal, run and source-delivery catalogue. Existing `GET /v1/coding-runs/{run}` returns owned/project-scoped workflow data; native UI transport now permits this one GET shape without query arguments. Advance/cancel/create workflow routes are not added to native permissions. The client projects only bounded step/result/expectation/evidence references for display. Historical inspection does not invoke acceptance, cancellation, delivery preview/confirmation or a provider call.

## Consistency-checked evidence reads — 2026-10-26
No host route changes. The shared reader performs scoped task GET, up to three independent GETs (proposal, execution run, source-delivery catalogue), then a second scoped task GET. No acceptance/generation/advance/delivery command is sent. The final task evidence identity must match the first. The proposal run reference must match the task run before its content can participate in a combined result. Facet availability and delivery/run identity failures remain typed read outcomes. Result cards do not append conversation messages or reserve provider calls.

Connection projections for invalid catalogue bindings use state provider_unavailable. Existing idempotent task lookup remains readable, but a new submission is denied before reservation.

## Additive model observation projection

GET /v1/provider-models may return probe_summary for each owner-scoped model: probe_kind, state, elapsed_client_ms, observed_at and nullable error_code. Absent observations are null; older responses without this optional field remain compatible. Terminal states are valid_json_response, unexpected_response, request_failed and preflight_failed. No token usage, raw output, key data or plan body is projected. There is no renderer probe-write or inference endpoint. latency_status remains not_benchmarked for representative coding workloads even when a small JSON observation exists.

## Conversation paging presentation — 2026-10-26

Automatic upper-boundary loading reuses GET /v1/conversations/{id}/message-page with before and limit=20 and the existing one-record fallback for oversized responses. No new endpoint, request field, event, schema or authorization grant. The caller awaits completion to serialize older-page admission. Local turn previews use already loaded message content; they neither append history nor invoke a model. Canonical search/window routes retain project ownership and stale-response checks.

## First-submit model preparation — 2026-10-27

Selecting a composer model changes only the local project/chat preference. First submit without an eligible connection may GET model bindings, protected credential status and coding-setup options; if necessary it POSTs an exact saved model-bindings/create request. It then opens the existing coding-setup review. It does not POST a coding task or create an execution grant. Only explicit owner confirmation creates the scoped connection; a subsequent explicit send uses the existing conversation task route. No new route or response contract.

## Compact chat output projection — 2026-10-27

No route or response change. TaskEvidenceClient retains the GET-only task/proposal/run/delivery/task recheck sequence. chatOutcome adds a local presentation projection; the inspector continues to use original outcomeFacts and complete validated records. No history write, task admission, provider call, source application or approval command is issued by displaying or refreshing a result.

### Folder open receipt

`POST /v1/coding-workspaces/register` accepts optional `open_chat: boolean` (default false for existing host callers). When true, the receipt additionally requires `conversation_id`; the owner/request identity is bound to one durable conversation through a `workspace.chat:<SHA-256>` event in the registration transaction. Retries reuse that chat; a newly reviewed open request creates a new chat in the existing project. Registration still returns `execution_enabled: false`, describing registration itself rather than overriding existing project runtime permissions. Preview `plan.mode` reflects an existing project's saved policy; new folders remain read-only until explicit setup.

### Ordinary chat transport

The existing controller-only `/v1/conversations/{id}/model-turns` POST creates an idempotent user turn with a catalogue provider, chat/plan mode, content and request_id. `/v1/model-turns/{id}` GET recovers status; `/generate` POST dispatches a planned turn at most once; `/interrupt` remains available at the service boundary. The native route allowlist now admits these exact routes. No renderer-selected host URL, command or unrestricted filesystem endpoint is added. Existing canonical model_turn.* and message.appended events remain the history source.


## Read-only investigation records - 2026-10-28

Existing model-turn create/generate/get/interrupt and conversation message-page routes are reused; no new public action endpoint. Newly admitted Skyra Code normal chat turns can perform at most four validated model decisions, with server-side read-only tool dispatch. API request fields cannot provide arbitrary tool code, a root path override or a higher call allowance.

Canonical tool messages:
- coding.investigation_call: turn_id, round, context_bytes, context_sha256. Prepared/reserved request; not proof of model success or network delivery.
- coding.investigation_result: turn_id, round, action (read/list/search/history), path and bounded result with actual evidence or safe error/coverage flags.

Records share the owning conversation/project and deterministic turn/round request identity. Existing turn state and final response contracts remain unchanged. Terminal limit/no-progress replies state that no verified conclusion was produced. Interrupt prevents subsequent tool/model dispatch and discards late output; it cannot guarantee a remote provider stopped processing.


## Text attachment API - 2026-10-28

Controller-only, conversation-owned:
- POST /v1/conversations/{conversation}/attachments: name, size (1..1048576), sha256 (64 lowercase hex), request_id (32 hex). Stable begin/replay.
- GET /v1/conversations/{conversation}/attachments/{attachment}: metadata/status only.
- POST /v1/conversations/{conversation}/attachments/{attachment}/chunks: offset and base64 data, at most 32768 decoded bytes.
- POST /v1/conversations/{conversation}/attachments/{attachment}/remove: remove an unreferenced upload; referenced history returns conflict.

Responses wrap attachment metadata (attachment_id, original_name, size_bytes, sha256, received_bytes, state). No arbitrary filesystem path, original-byte download or URL-fetch endpoint. Existing HTTP body/transport limits remain. Model-turn creation optionally accepts attachment_ids; the immutable request binds that selection. Default runtime does not silently accept attachments without a compatible project reader.

Canonical coding.attachments messages display original names/sizes. Operational attachment lifecycle events have opaque subjects only. Removing local draft metadata is distinct from deleting persisted history or cancelling an accepted model turn.


## Document reading extension - 2026-10-28

Existing attachment begin/chunk/read routes now accept digital PDF, DOCX, XLSX and PPTX, within the existing 1 MiB limit and ownership rules. No new route or table. The investigation read action returns extracted unit locators, line_basis, format, warnings and truncated in its saved result; source text retains original line semantics. Archive/signature validation on upload does not imply full extraction success. Document body search is not yet supported.


## Image OCR extension - 2026-10-28

The existing attachment/read contracts additionally accept PNG/JPG/JPEG; read results contain OCR line/pixel locators and recognition warnings. No new database migration, endpoint or model-image transmission.


## Document search/scanned PDFs - 2026-10-28

Existing investigation search accepts an exact supported file/attachment path as well as a directory. Named documents return matches with extracted_line, locator, text, path, sha256, warnings, units_searched/units_available and truncated. Document search is literal; directory search remains text-only. No new route or schema.


## Physical PDF page windows - 2026-10-28

Model investigation JSON decisions optionally include start_page and max_pages for read/search. Existing six required fields remain. Both page fields must be integers, start_page 1..1000000 and max_pages 1..2; invalid/irrelevant fields fail. Saved coding.investigation_result records retain those fields and result.page_window metadata. The public ModelTurn/upload routes and SQLite schema remain unchanged.


## XLSX read/search scope - 2026-10-28

Investigation read/search optionally accept `sheet_name` (exact, at most 31 characters) and `cell_range` (A1 rectangle, at most 32 characters). A worksheet is required when a range is supplied; omitted range defaults to A1:T25. Limits: 500 cells / 200 rows / 50 columns. These fields cannot accompany PDF page selectors or non-read/search actions.

Results include `workbook`: total_sheets, a catalogue of at most 20 sheets (name/state/max_row/max_column), sheets_truncated, cells_examined, sheets_examined and selection. Selection records requested_sheet/requested_range, actual sheet_name/sheet_state/range, cells_examined/nonempty_cells/formula_cells and range_complete. Missing sheet leaves actual fields null and counts zero. Evidence locators retain worksheet and cell coordinates; start_line/extracted_line are local extraction offsets within the same selected scope. Global truncated remains true for a selected range. Formula counts do not imply evaluated results.


## JSON read/search selector - 2026-10-28

Optional `json_pointer` string (maximum 256 characters) applies only to read/search on a named .json source or owned JSON attachment. Empty string selects root; `/items/0/name` selects exact fields/array entries. Escape literal tilde/slash in keys with ~0/~1. No wildcard, append index, negative/leading-zero array index, expression or URI-fragment interpretation. Omission preserves existing text behavior. No mixed PDF or worksheet selectors.

Results use `line_basis: extracted units, not original source lines`, `format: json`, hash, pointer `locator` and local `extracted_line`. `json_selection` contains pointer, found, protected and selection_complete. Missing/protected selection yields no descendant values. Read returns units/content; search returns safe matching units and bounded coverage. Preserve json_pointer when using extracted_line to read a search hit. A selected subtree is not evidence about the entire file.


## CSV read/search selector - 2026-10-28

Optional csv_selection applies only to read/search on a named .csv source or owned CSV attachment. Fields: start_record integer 1..10000 (default 1), max_records 1..20 (default 10), columns null or 1..25 unique integer indexes 1..100 (default null, first at most 25), delimiter comma/semicolon/tab/pipe (default comma), has_header boolean (default true). Numeric columns are sorted canonically. Records exclude the header when present. An empty object requests defaults. No PDF/worksheet/JSON selector may accompany it.

Results: format=csv, extracted-unit line_basis, source hash, csv_selection metadata (normalized request, records_returned, records_scanned, next_record, selection_complete, header_columns, total_records_known=null). Units/matches include local extracted_line, locator, record, column, redacted header or null, missing boolean and safe text. Locators cite record, column and source line span. Read returns units/content; search returns matches and matches_truncated. Global truncated remains true because only bounded selected records/columns are evidence. Preserve the same normalized csv_selection on read-after-search. Out-of-range windows return no records and never fall back.


## XML read/search scope - 2026-10-28

Optional xml_path: array of at most 32 integer positions 1..20000, only for read/search on .xml source or owned attachment. [] selects root; [2,1] selects first element child of the second root child. No expressions, prefixes or name guessing. Cannot combine with JSON/CSV/PDF/worksheet selectors.

Results use format=xml and extracted-unit line_basis; xml_selection includes path, found, protected, root_tag, selected_tag, children (up to 20 {path,tag} rows), children_truncated and selection_complete. Missing/protected paths return no descendant evidence. Root_tag and qualified names are untrusted/redacted text. Units/matches contain locator/text and extraction-local extracted_line; read includes source hash, units/content and local offsets. Search/read follow-ups must keep identical xml_path. Namespaces are preserved; comments/processing instructions are omitted. DTDs/entities fail safely; inclusion/schema references are inert.


## YAML selections and named-table metadata - 2026-10-28

Optional yaml_selection is {document:1,path:[]} by default. Document: integer 1..20; path: up to 32 exact string keys (at most 128 characters each) or zero-based integer indexes 0..20000. Only read/search on .yaml/.yml sources or owned attachments; cannot mix with other selectors. Results include yaml_selection (document/path,total_documents,found,protected,selection_complete), safe units/matches with locator/scalar_tag/source_line and local extracted_line, warnings and source hash. Preserve identical selection on read-after-search. Dates and implicit scalars remain text with tags, never constructed runtime values.

Workbook metadata now includes tables: [{name,sheet_name,range}], tables_truncated. At most 20 actual referenced table definitions are exposed. Use exact sheet_name with a small cell_range within the declared range to inspect values; split large ranges. Existing worksheet extraction contracts/500-cell limits remain unchanged. No new table-specific model operation or database table is required.


## Attachment catalogue and original-byte download - 2026-10-28

GET /v1/conversations/{conversation}/attachments?before=0&limit=20 returns {items,has_more,next_before}. limit 1..50; before 0..9007199254740991 is an opaque row cursor. Items expose existing safe metadata plus referenced boolean; removed rows are omitted. No filesystem paths or file bodies. Catalogue reads do not create history/model turns.

GET /v1/conversations/{conversation}/attachments/{attachment}/content?offset=0&limit=32768 returns attachment_id,offset,next_offset,size_bytes,sha256,data (base64),complete. Offset 0..1048576; limit 1..32768. Ready, owned, hash-verified originals only; foreign/missing/removed/tampered bytes fail safely. Responses fit the existing native bridge bound. The fixed native route whitelist validates numeric query bounds/duplicates and grants no arbitrary path or remote host. Existing remove endpoint remains idempotent for unused files and rejects referenced originals. No schema/table change.

## Host-owned chat execution - 2026-10-29

POST /v1/model-turns/{turn}/start schedules an already admitted, owner-scoped planned turn and returns its fixed status projection. Repeated start never dispatches the same turn twice. GET /v1/model-turns/{turn}/dispatch returns only turn, project, conversation, state and scheduling; it does not disclose prompts, context or provider credentials. POST /v1/model-turns/{turn}/stop interrupts only that owned turn and is idempotent for a terminal turn. Full or per-owner capacity returns HTTP 429 while keeping an unstarted turn planned. The native renderer can call only these fixed endpoints; legacy direct generate/interrupt routes remain trusted HTTP compatibility endpoints and are unavailable through the desktop bridge.

The dispatcher has two worker threads, eight total outstanding items and four per actor. Canceled queued items continue counting until their executor work item drains; repeated Start/Stop cannot grow the physical queue without bound. A running provider call may continue remotely after Stop, but a late result cannot become a canonical assistant message. A generating turn from a previous host is reported as unobserved and is never silently replayed. These are local-process limits, not account billing quotas or a guarantee of round-robin fairness.

## Safe dispatch failure projection - 2026-10-29

The dispatch status/start/stop projection optionally adds failure for state=failed only. Allowed codes: dispatch_failed, generation_failed, invalid_model_response, context_budget_exceeded, provider_timeout, provider_connection_failed, provider_output_limit, provider_incomplete_response and provider_http_400/401/403/404/408/413/429/500/502/503/504. Unknown persisted error strings are mapped to generation_failed. Non-failed states omit failure. The desktop rejects contradictory/unknown codes. No provider error body, URL, key or source text is included.

## Reviewed cleanup API - 2026-10-29

POST /v1/conversations/{conversation}/attachments/cleanup-preview accepts {after:""} or a 32-character hexadecimal attachment cursor. It returns before (server cutoff at least seven days old), sha256, has_more, next_after and up to 20 items {attachment_id,original_name,state,stored_bytes}. State is uploading, failed or removed; ready/history-referenced/recently-written files are never candidates. Scanning is bounded to 200 metadata rows per page.

POST /v1/conversations/{conversation}/attachments/cleanup accepts {before,ids,sha256}, with 1..20 unique exact hexadecimal IDs and the reviewed fingerprint. The server validates the current canonical/file snapshot before marking those rows removed. Response {removed,pending} partitions exactly the selected IDs; pending means metadata removal committed but physical deletion did not complete. A stale or already-applied fingerprint returns conflict; obtain another preview to reconcile. No request accepts a filesystem path, arbitrary age relaxation, ready-file deletion, history deletion or automatic scheduling. Both endpoints require an authenticated controller and conversation ownership.

## Read-only response history projection - 2026-10-29

POST /v1/conversations/{chat}/response-status accepts {message_ids:[...]}, 1..60 unique positive safe-integer IDs of user messages in that owned conversation. Controller authentication and all requested message ownership are checked before disclosure; a foreign or mixed selection fails as a whole. Response: {project,conversation,items:[{turn_id,message_id,state,failure?,scheduling?}]}. Existing canonical turns only; no inference, retry, history append, task admission or filesystem write. Failure codes use the existing safe allowlist and occur only for failed states. Scheduling appears only for planned/generating states and reports not_started/queued/running/unobserved from the current local dispatcher, not provider-side completion or remote cancellation. Duplicate canonical user-message identities fail as conflicts. The native bridge treats this fixed POST route as read-only for uncertainty handling and denies query overrides.

## Document Agent SDK contract DA1 - 2026-10-29

The reusable Python import is skyra_file_skills.document_agent.DocumentAgent. The host configures a trusted absolute parser interpreter, supplies already-authorized bytes and controls output publication. These are library methods, not newly exposed HTTP/MCP/chat tools:

- capabilities(): reports supported DOCX operations, limits, absent renderer and absent MCP adapter.
- inspect(data,name): bounded structured declared formatting/content with source SHA-256 and coverage; no output artifact.
- read(data,name): inspection plus sanitized UTF-8 Markdown artifact.
- create(spec): new DOCX bytes from schema_version=1, title, optional theme and bounded blocks.
- edit(data,name,changes): new DOCX bytes; expected_sha256 and 1..20 exact body/block/N paragraph changes, each with expected_text_sha256 and replacement runs. Complex fields/links/drawings/revisions in the target paragraph are rejected.
- convert(data,name,target): only DOCX to md or json. PDF and other format pairs fail explicitly until their engine is registered.

DocumentResult contains operation, original source_sha256, canonical request_sha256, structured document and immutable Artifact tuples (format, media_type, bytes, sha256). manifest() excludes raw bytes and records schema/engine versions, python-docx 1.2.0, word-reference-v1 redaction policy, source/request/output identities, byte counts and render_verified=false. A manifest is returned to the caller; persistent artifact storage/cache is not implemented by this SDK slice.

Creation schema: {schema_version:1,title:string,theme?:{font_family?,body_size_pt?,accent_color?,margin_mm?},blocks:[...]}. A paragraph block is {kind:"paragraph",style?:"Normal"|"Title"|"Heading 1"|"Heading 2"|"Heading 3"|"List Bullet"|"List Number",runs:[{text,bold?,italic?,underline?,font_family?,size_pt?,color?}]}. A table block is {kind:"table",headers:[string,...],rows:[[string,...],...]}. Unknown fields/blocks are rejected; no raw XML, URI, output path or executable is accepted. Colors are six-digit RGB; sizes/margins have bounded numeric ranges. Source limit 1 MiB; 200 body blocks, 2000 runs, 1000 table cells, 100000 inspected/authored text characters, 20 sections and 50 image metadata entries. Shared ZIP bounds still apply.

The fixed isolated worker has a 20-second parent deadline, existing 512 MiB/10 CPU-second ceilings, python-docx version check and audit denials for sockets/subprocesses/file writes after parser import. These are defense-in-depth controls, not an OS sandbox or a parser security certification. The interpreter is host authority, never a model tool argument. Worker errors are content-free; no inference or cloud service is called. Original files are untouched; only bytes are returned.

Structured inspection retains declared run fonts/sizes/toggles/color references, used style/base-style identities, paragraph spacing/indentation, section geometry, body tables/merged aliases, header/footer paragraphs, base theme colors/fonts and embedded-image hashes/types/sizes. Null/inherited properties and unresolved tint/shade/cascade/visual appearance are explicit. Complex constructs and pagination remain outside verified coverage. Sensitive paragraphs suppress all run text; sensitive table headers/row labels protect values conservatively. Markdown has escaped text and generated table-column labels; it is not a reversible formatting representation.


## Document Agent SDK DA2 additions - 2026-10-29

DocumentAgent(python, renderer=LibreOfficeRenderer(absolute_executable, absolute_python, version="26.8.1")) explicitly enables native Windows export. capabilities() is instance-based; configured DOCX routes add pdf and render=true with separate render_limits. Without a renderer those routes remain unavailable. render(data,name) returns PDF plus bounded first-ten-page PNG artifacts; convert(data,name,"pdf") returns PDF only. No HTTP/MCP endpoint or model write tool is registered by constructing this library.

RenderResult has operation, source_sha256, canonical request_sha256, Artifact tuples, engine identity, coverage and warnings. manifest() excludes byte payloads and records renderer_policy=native-word-render-v1, content_policy=original-content-render-v1, render_completed=true and render_verified=false. The ephemeral temporary directory is excluded from canonical request identity. Coverage contains total_pages, preview_pages, previews_complete, visual_verified=false, bounded pdf_fonts, fonts_truncated and font_substitution=not_determined. PDF-only conversion has no preview pages. PDF fonts cover page resource dictionaries, not an effective font-substitution audit.

Accepted inputs are validated DOCX bytes up to 1 MiB and a simple basename. External relationships, invalid package targets and fields are unsupported; no network fetch or silent content stripping. PDF bound: 40 pages/8 MB; previews: first ten at 110 DPI, 4 million pixels and 3 MB each; aggregate 20 MB. Parent deadline 60 seconds; private worker memory 1 GiB and per-process CPU limit 30 seconds. Failures expose safe categories without document content. Original-content artifacts may contain confidential data; sanitized Markdown/JSON policy does not apply to exported PDF/PNG. Host publication, permissions and revocation remain external responsibilities until DA3.


## Document artifact SDK - DA3 foundation, 2026-10-29

Public imports: DocumentArtifactStore and ArtifactHandle from skyra_file_skills.document_agent. Construct DocumentArtifactStore(existing_absolute_private_root, authorize). authorize(actor,project) returns a current 64-lowercase-hex permission generation or None; never reuse generations after revocation/change. Actor/project identifiers are 32-lowercase-hex opaque IDs supplied by the authenticated host, not a model. Callback exceptions are mapped to safe access errors. This is a library boundary, not a new HTTP/MCP endpoint.

- put(actor,project,result,original=None): accepts a DocumentResult/RenderResult. Original bytes are mandatory when source_sha256 is non-null and must match exactly; new create results have no original. Validates artifact hashes/types/size before writing. Returns ArtifactHandle(bundle_id,manifest_sha256) only after the last-file manifest and permission checks. Every publication uses a fresh random directory and exclusive file creation.
- describe(actor,project,handle): authorized hash/schema/engine/revision-verified manifest metadata. It does not read every payload or imply visual approval.
- read(actor,project,handle,fixed_name): returns exact bytes only after bounded regular-file/single-link/identity/hash checks and final authorization. No arbitrary path, ADS, upload, original overwrite or model transfer is allowed by this API.
- validate_reuse(actor,project,handle,source_sha256=...,request_sha256=...,policy=...): checks current authorization, exact expected source/request, supported engine/schema and word-reference-v1 or native-word-render-v1, and verifies every stored payload. This is an explicit existing-handle check, not global cache discovery.

Manifest fields: schema_version=1, engine_version=0.1.0, storage_policy=document-bundle-v1, actor, project, permission_revision, result and files. Each fixed file entry records sha256, size_bytes, normalized media_type and content_class (original, reference or original-content-output). Payloads <=24 MB combined/14 entries, manifest <=32768 bytes. Original input <=1 MiB. Engine rendering limits still apply independently. No database/job table, server, encryption-at-rest, automatic retention or MCP capability is registered by constructing the SDK. Host ACL and persistent permission generation setup are required before application exposure.


## Document job SDK - DA3, 2026-10-29

Imports: DocumentJobs and DocumentJobRequest from skyra_file_skills.document_agent. Constructor: DocumentJobs(existing_absolute_journal_root, trusted_agent, artifact_store, workers=2, capacity=8, per_actor=4, max_records=1000, emit=None). Journal/artifact roots must be separate and non-overlapping. Existing host artifact authorization supplies current non-reused permission generations. Only one process owns a journal; Windows byte-range/POSIX flock ownership lasts until work drains. This is a local SDK, not HTTP/MCP registration.

Request fields: operation, data=None, name=None, spec=None, target=None. create requires spec and no input bytes/name/target; edit requires DOCX bytes, simple name and changes spec; inspect/read/render require bytes and simple name; convert additionally requires md/json/pdf target. Unsupported fields/combinations fail before dispatch. Job admission fingerprint binds operation/source/name/spec-hash/target and document-job-v1; it is distinct from the format engine's artifact request hash and is not a global cache key. Specs are copied, bounded and never persisted.

- submit(actor,project,job_id,request): validates 32-hex IDs, current scope, bounded capacity and stable request identity, then persists queued state. Matching repeated IDs return the original record, including terminal/interrupted states; conflicting payloads fail. No implicit retry.
- status(actor,project,job_id): current authorized metadata only; old permission generations cannot retrieve a prior job.
- stop(actor,project,job_id): idempotently changes queued/running to cancelled. Execution remains queued/running until it drains, then finished. No late completed handle is exposed. A previously completed job remains completed.
- diagnostics(): outstanding, capacity, closed, journal_faulted and logging_failures; trusted host diagnostics, not account usage.
- close(wait=True): reject admission, request cancellation and optionally wait for draining. wait=False retains journal ownership until the final physical task drains. Context-manager exit closes with waiting.

Record fields: schema_version=1, job_id, actor, project, permission_revision, operation, source_sha256, request_sha256, state, execution, created_at, updated_at, artifact and failure. State: queued/running/completed/cancelled/failed/interrupted. Execution: queued/running/finished/unobserved. Only completed+finished has {bundle_id,manifest_sha256}; failures use execution_failed/publication_failed/permission_changed/submission_failed; interrupted+unobserved uses host_interrupted. Cancelled has no failure/handle. UTC timestamps are generated by the host; no invented retries. Records <=8192 bytes.

Optional emit receives only job_id/actor/project/operation/state/execution/failure. No raw exception, bytes, spec, original filename, source text, key or path. Logging failures are counted, not converted into task failures. Restart never replays inputs; active records become interrupted/unobserved, and saved cancellation is preserved. Corrupt/unknown entries prevent recovery without deletion. Failed completion persistence is unavailable/unknown, never a successful receipt. Application database/authentication/MCP/normal-chat transport remains pending.


Private storage roots use extended Windows path syntax internally. The public caller still supplies an existing absolute trusted root; parent traversal is rejected. Artifact/job scope IDs and hashes retain their full lengths. These internal storage paths are not part of the normal job status response or model tool parameters. UNC prefix normalization does not establish tested remote-filesystem locking/durability guarantees.


## Local document MCP contract - 2026-10-29

DocumentBinding(jobs,actor,project,inputs=(),allowed_operations=frozenset({inspect,read}),allow_stop=False) is trusted host configuration. DocumentInput(input_id,name,data) holds immutable approved DOCX bytes; IDs are 32 lowercase hex, names simple basenames, bytes <=1 MiB, at most twenty unique inputs. Host operation policy is immutable per binding and current non-reused grant generation is pinned. No model may select actor/project, raw file paths, credentials, runtime or roots.

Import optional create_local_server(binding) and serve_stdio(server) from skyra_file_skills.document_agent.mcp_server. Exact mcp/mcp-types 2.3.0 is checked. The caller owns the job lifetime. This factory is only for trusted local stdio/in-process hosts, never unauthenticated network mounting; product host registration is not automatic. Standalone DocumentAgent.capabilities still reports no implicitly registered MCP server.

Tools (actual discovery follows host policy):
- documents_capabilities({}): supported operations, DOCX input format, actual conversion/renderer support, engine/render limits, edit scope and validated creation example/edit-template guidance.
- documents_inputs({}): only approved input_id/name/size_bytes/sha256 metadata; no bytes.
- documents_start({job_id,operation,input_id?,source_job_id?,source_file?,spec?,target?}): fixed inspect/read/create/edit/convert/render job. create has no input; other operations require exactly one approved input_id or owned completed source_job_id. source_file is original.docx/output.docx, default output.docx. spec is required for create/edit; conversion target md/json/pdf must be actually available. Identical job IDs are idempotent; changed requests fail.
- documents_status({job_id}): safe state/execution/timestamps/failure and has_artifacts; no internal principal/revision/path.
- documents_stop({job_id}): listed/usable only when host allows Stop; no claim of immediate native-process termination.
- documents_artifacts({job_id}): completed fixed-name file metadata, privacy labels and preview-page coverage; binary delivery stays with the host adapter.
- documents_reference({job_id,name=content.md,offset=0,limit=8192}): name only content.md/content.json/document.json; returns UTF-8 text window by Unicode character offset, exact file hash, total/next/truncated and untrusted_document_content=true. No original/PDF/PNG retrieval through this tool.

All input objects use strict types and additionalProperties=false. Argument/result JSON <=65536 UTF-8 bytes; spec <=32768 bytes; reference limit <=8192 characters, offset <=2400000, reference file <=2.4 MB. Four physical dispatch slots remain occupied until executor work drains even after waiter cancellation. MCP framing/parsing precedes these application limits; hostile public-ingress resource safety is not certified. Safe flagged failures include invalid_arguments, access_unavailable, permission_changed, input_unavailable, operation_unavailable, job_not_completed, capacity_reached, retention_limit, identity_conflict, request_too_large, result_too_large and transport_capacity_reached, with a content-free generic fallback. No raw exception or rejected value is echoed.

Optional environment installation uses the verified binary cache plus mcp-requirements.txt with --no-index --only-binary=:all: --require-hashes; then install the separately built local shared wheel with --no-deps. This lock is Windows x64/CPython 3.13 acceptance evidence, not a universal application dependency upgrade. SDK tracing is explicitly disabled on this server; application logging/account/authentication integrations remain separate.

## Internal model-context freshness - 2026-10-30

Document tool result receipts can include current_status, a freshly scoped job projection. Submission-time state remains unchanged. Unauthorized/unavailable jobs return a fixed status error with no paths or exception details. This does not change public RunResult, HTTP responses, database tables or canonical historical events.

## Document model-facing repair and continuation - 2026-10-30

Word MCP capabilities advertise specifications.create_schema and specifications.edit_schema. Coding document submission results can additionally include next_actions, bounded operation envelopes containing exact job IDs. These fields belong to internal model context; they do not change the public job status/HTTP response contracts. Suggestions do not run tools automatically and are not proof of output existence.

Invalid creation content returns the fixed invalid_document_specification error before canonical admission or worker dispatch. No raw specification values, exception details or document content are reflected in the error. The model can repair the specification within its existing bounded turn budget.

## Renderer failure values - 2026-10-30

Existing job status/history failure fields can carry fixed native codes on failed convert/render jobs: native_rendering_unavailable, renderer_version_timeout, renderer_version_failed, renderer_conversion_timeout, renderer_conversion_failed, renderer_output_missing, renderer_process_failed and renderer_deadline_exceeded. No free-form exception content is permitted. Terminal execution remains finished with no artifacts. Other job-state invariants and canonical event shapes are unchanged. Desktop consumers handle unknown codes generically and retain compatibility with omitted/null failure metadata.

## Response-format correction events - 2026-10-30

New canonical tool record kind coding.investigation_protocol has turn_id, round (1..4), phase (correction_requested or stopped), reason (invalid_decision, correction_exhausted or call_limit), and remaining_calls (4-round). These are fixed validation observations, not model reasoning. correction_requested is emitted only when another round is available and the single format correction has not been used. No rejected model response or validator exception text is stored in this record.

Internal model context may contain action=protocol with a fixed invalid_decision hint. This is not an executable tool exposed in the model decision schema. It grants no filesystem authority and starts no job. Ordinary state/error/response/usage contracts remain; a completed response turn can explicitly report an unverified task result.


## Internal reuse observations - 2026-11-04

Investigation document results may include reused_existing_job=true when an owned job ID has already appeared in that turn. This is observation metadata, not a public SDK completion field. document_admission_unconfirmed is fixed internal error metadata for an existing admission whose journal cannot be confirmed; no replacement job is dispatched. Canonical intent identities and existing scope checks remain authoritative. Terminal failed/cancelled/interrupted submissions return no next-action suggestions.


## Target goal/delegation contracts - 2026-11-04 (design only)

Before implementing endpoints, inventory and reuse current conversation/model-turn/task APIs. The target command contract carries stable request ID, canonical project/chat identity, goal/requirements, acceptance criteria, requested role, scoped capabilities and approved budgets. Actor identity comes from authentication; the model/caller cannot substitute another owner or credential revision. Parent delegation scope and budget are upper bounds, not suggestions.

Target commands: submit, inspect state/evidence, approve an exact proposal, supply clarification, pause/resume and cancel. Target event envelope: event ID, goal/task/step IDs, originating chat/project, role, event type, durable ordering and host timestamp, safe typed payload and provenance. Preserve distinct turn, tool call, process run, test run, artifact and delivery IDs. Do not introduce speculative routes or claim compatibility before contract tests.

Tool result states distinguish proposed, dispatched, applied, succeeded, failed, cancelled and unknown; model answers cannot convert unknown into success. Completion evidence includes criterion ID, expected check, actual execution/result identity, content/version identity, time and explicit pass/fail/unsupported status. SSE/streaming, if added, supports cursor-based resumption; durable event history remains authoritative. Jarvis and desktop share these contracts and idempotency rules.


## Implemented proposed-plan decision - 2026-11-04

The normal investigation decision adds action=plan and plan={objective,steps,acceptance,assumptions,questions}. Exact fields only; objective <=1000 characters; 1..8 distinct step/acceptance strings, 0..5 assumption/question strings, each <=500 characters; total encoded specification <=8000 bytes. Host validation rejects case/whitespace duplicates and model-supplied authority/status/identity. The existing empty irrelevant envelope fields apply. One plan uses one existing turn round; no new HTTP endpoint.

Canonical coding.investigation_result carries action=plan and host result: goal_id (turn ID), user_message_id, revision (round), state=proposed, acceptance_state=unverified, starts_work=false, objective, ordered host step/criterion IDs, proposed/unverified states and the supplied assumptions/questions. IDs are scoped to that turn/proposal. No public approval or completion contract is introduced. Legacy completed records remain readable; old pending turns with a different protocol checksum fail closed before dispatch.


## Implemented recall/change decisions - 2026-11-05

Existing normal-chat decision envelope adds action=goal with query=<exact captured goal_id> and empty path/reply. project_context.goal_plans contains at most three references with message/hash/original-request-hash/objective metadata and explicit 120-record discovery limits. Recall returns only validated proposed/unverified plan state plus source_message_id/source_sha256 and bounded original_request_excerpt/original_request_truncated. Continued plans add host-owned continued_from={goal_id,message_id,sha256}. No model-supplied actor, approval or passed criterion state.

action=change uses path and change={expected_sha256,before,after}. Exact keys only; strings are LF-based, before nonempty, each <=4000 characters, total specification <=10000 encoded bytes. Host result includes stable proposal_id, originating turn/path, source/proposed hashes, before/after, start_line, line_ending, state=proposed, applied=false and tests_run=false. A prior same-turn file read must expose the before text at the expected hash. Every result uses existing coding.investigation_result history; no new HTTP endpoint or application grant. Old pending protocol checksums fail closed.


## 2026-11-05 — Owner-reviewed snapshot verification

Controller routes under /v1/conversations/{chat}/changes/{proposal}: GET review/status; GET requests/{intent}; POST confirm, withdraw, control and approve-step. Strict bodies reject caller-supplied command/root/profile authority. Confirmation uses a stable request ID, expected review digest and explicit native consent. Canonical coding.change_approved records bind the run and assignment. The model verification action can only observe an existing same-chat approval captured in context (at most three); it cannot queue, approve, control or deliver source.


## 2026-11-05 — Bounded failure feedback and correction proposals

Verification checks may contain diagnostics: origin=untrusted_test_output, coverage=bounded, available/limited booleans, allowlisted categories and at most eight locations {path,line,code?}. Paths are drawn only from approved selected files; codes are TS/CS numeric compiler IDs. Older checks without diagnostics remain readable. No new mutation routes, schema migrations or model execution powers were added. Frontend decoders strip unrelated fields and reject malformed, traversal, absolute and control-character locations.


## 2026-11-05 — Independently verified revision snapshots

Approval plan metadata may include snapshot_kind=private_revision, prior_run_id, registered_workspace_sha256 and a host-derived workspace_sha256. prior_run_id anchors the terminal registered snapshot that permits creating a clean private copy; it is not a claim that every revision has run serially in one mutable snapshot. The existing review/confirm routes and native consent are reused; no new client-controlled path or mutation endpoint is introduced. Client review decoding validates the new kind/identity fields and remains compatible with historical plans.


## 2026-11-05 — Reviewed project-file delivery

New controller-only chat routes under /v1/conversations/{chat}/changes/{proposal}/delivery: GET review/status, GET requests/{intent}, POST confirm (expected_sha256, request_id, allow_source_write), withdraw, cancel (strict empty body), approve (approval_id). Callers cannot supply a source root, command, target alias or run. coding.source_delivery_approved links the proposal, run, intent and source task. Existing coding_delivery.queued/prepared events and canonical task/evidence records are reused. Verification source_delivery is now not_requested/pending/delivered/cancelled/reconciliation_required; optional source_current distinguishes historical delivery from later owner edits.


### Confirmed source-baseline continuation

After a successful chat-scoped source delivery, the next owner-approved task may derive a private baseline from that canonical delivery task's tested input hashes. The registered resource, file selection, protected tests and original snapshots remain unchanged. All selected project files must match the confirmed delivery; unrelated edits and uncertain/pending delivery receipts are rejected. The new approval records baseline_delivery_task_id and the baseline digest. Private manifest/baseline checks, native test approval and separate delivery approval still apply. This enables repeated supervised tasks without silently rebinding registrations or overwriting old snapshots.


## 2026-11-05 — Verified source-effect recovery

Controller-only routes under delivery/recovery: GET review/status, GET requests/{intent}, POST confirm (expected_sha256,request_id,acknowledge_observation), POST withdraw (request_id). No caller-supplied outcome, root, command, restore or replay is accepted. coding.source_delivery_reconciled and chat_delivery.reconciled:<review hash> bind independent evidence. DeliveryReceipt may include recovery {id,request_id,classification,current_matches}; original state remains unchanged, while outcome can be delivered or not_applied only with validated recovery evidence. Verification observations carry source_recovery and support not_applied. Historical receipts without recovery remain valid.


### Bounded goal API (2026-11-05)
All routes require the owning controller and strict request bodies; caller paths, commands, authority overrides and budget overrides are rejected.
- GET `/v1/conversations/{chat}/goals`: bounded same-chat plan/run discovery, no dispatch.
- POST `/v1/conversations/{chat}/goals/{goal}/review`: `{provider}`; read-only hash-bound plan/budget review.
- POST `.../goals/{goal}/confirm`: `{provider, expected_sha256, request_id, allow_model_calls}`; durable bounded admission.
- GET `.../goals/{goal}/requests/{intent}` and POST `.../goals/{goal}/withdraw` (`{request_id}`): resolve/withdraw uncertain admission without replay.
- GET `/v1/conversations/{chat}/goal-runs/{run}`: evidence-derived state, reservations, scope and unverified acceptance.
- POST `.../goal-runs/{run}/control`: `{action: pause|resume|stop, request_id}`; durable idempotent control.
Messages: `coding.goal_started`, `coding.goal_round_reserved`, `coding.goal_turn_started`, `coding.goal_control`. Withdrawal event: `goal.intent_withdrawn`. Goal rounds retain canonical model-turn/call records. HTTP/controller endpoints are implemented; desktop native routing/client controls and delegated-agent access remain pending.


### Desktop goal transport (2026-11-05)
The native transport now allows only the existing goal list, approval review/confirm/withdraw/intent lookup, run status and run-control routes. Goal review is a read-only POST; confirm/withdraw/control remain potentially uncertain mutations. The client carries fixed bounded consent rather than caller-defined budgets or commands. Approval recovery uses GET intent lookup; it does not replay Start. Control recovery retains the original action/request ID; explicit same-run Stop can close an uncertain continuation. No new API, public role, delegated authority or event schema was introduced in this UI phase.


### Optional goal verification projection (2026-11-05)
Existing goal list/status receipts now add `verification`, bounded to their own `proposal_ids`. Each row contains `proposal_id`, `state` (unavailable/not_requested/pending/passed/failed/unconfirmed), `source_delivery` (null or the existing delivery outcome), and `source_current` (boolean only for recorded delivery, otherwise null). Older responses without this field decode to no supplied proof, not inferred success. No new route, mutation, authority or event was introduced. Goal source_writes stays false and acceptance_state stays unverified regardless of a separately approved workflow's result.


### Failure followup routes (2026-11-05)
All routes require the owning controller:
- GET `/v1/conversations/{chat}/goal-runs/{run}/followup`: read-only current failure/budget review.
- POST `.../followup/confirm`: `{expected_sha256, request_id, allow_model_calls}`; no budget/provider/command overrides.
- GET `.../followup/requests/{intent}`: `{state, request_id, receipt}`; receipt remains the original goal identity.
- POST `.../followup/withdraw`: `{request_id}`; only before admission.
Messages: `coding.goal_followup` (frozen private evidence), `coding.goal_followup_reserved` and the existing `coding.goal_round_reserved`/model-turn records. Withdrawal event: `goal.followup_withdrawn`. No GET dispatches work. Each continuation consumes existing allowance and requires a separate owner-approved test workflow for a new correction.


### Owner outcome acceptance (2026-11-05)
Controller-only GET /v1/conversations/{chat}/goal-runs/{run}/outcome returns the review. POST .../outcome/confirm accepts expected_sha256, request_id, criterion_ids and acknowledge_acceptance only. GET .../outcome/requests/{intent} reconciles admission; POST .../outcome/withdraw prevents late acceptance. Canonical coding.goal_outcome and goal.outcome_withdrawn retain audit history. Goal status adds owner_accepted plus an owner_acceptance outcome projection with criteria_count and evidence_current; source_writes remains false.


### Native document rendering recovery (2026-11-05)
No API, job/result schema, tool argument or permission changes for the renderer fix. Existing typed renderer failure codes remain in use. Version probing writes only a private temporary diagnostic file; raw native output and environment values are not exposed through chat events.


### Approved investigation recovery (2026-11-05)
No new HTTP route, renderer authority, model argument or approval contract. Recovery uses the existing canonical coding.goal_round_reserved and coding.goal_turn_started events/messages. Internal app.state.goal_supervisor diagnostics expose only counts plus closed/draining state; no prompts, keys, paths or raw failures. Start/Stop/Pause/Resume APIs remain authoritative.


### Owner-approved automatic failure investigation (2026-11-05)
Controller-only /v1/conversations/{chat}/goal-runs/{run}/failure-policy endpoints: GET /review; POST /confirm with expected_sha256, request_id and allow_model_calls; POST /revoke with request_id; GET /requests/{intent}; POST /withdraw with request_id. No extra flags/budgets/commands accepted. Canonical coding.goal_failure_policy and coding.goal_failure_policy_revoked messages plus goal.failure_policy_withdrawn events preserve decisions. GoalRun.failure_policy projects enabled/revoked/expired state, grant/revocation intent IDs, scope automatic_failure_investigation, additional_model_calls=0, native_execution=false and source_writes=false.


### Scoped correction verification (2026-11-06)
Controller-only /v1/conversations/{chat}/goal-runs/{run}/verification-policy endpoints: GET /review; POST /confirm with expected_sha256, request_id, allow_native_execution; GET /requests/{intent}; POST /withdraw and /revoke with request_id. Grant/revoke return the scoped GoalRun. verification_policy projects enabled/revoked/expired state, grant/revocation IDs, native_execution=true, source_writes=false, additional_model_calls=0, maximum_proposals and maximum_steps_per_proposal=4. correction_round is optional canonical status metadata for UI eligibility. Canonical kinds: coding.goal_verification_policy, coding.goal_verification_policy_revoked and goal.verification_policy_withdrawn. Policy-backed coding.change_approved records carry an explicit authorization reference.

### Auto routing for delegated coding

During connection approval a controller can set `template.provider` to `auto`. The service resolves the approved project route and stores its concrete alias and binding fingerprint. Jarvis submits the goal, project session and stable request ID through the existing connection. The job keeps the connection's execution and review permissions. A repeated submission returns the original job. A changed route requires a new connection for new work.
