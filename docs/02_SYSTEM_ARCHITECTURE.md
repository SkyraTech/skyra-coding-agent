# System architecture — Skyra Coding Agent

## Target chat-first orchestration - 2026-10-28 (planned)

Authority: docs/05_PROJECT_TASKS.md, Authoritative chat-first product completion plan. Existing implementation sections below remain historical/current details where explicitly verified.

Flow: Windows renderer -> narrow authenticated native transport -> canonical conversation/task coordinator -> provider adapter -> typed tool request -> policy gate -> scoped tool executor -> durable result/evidence -> next model step -> answer or governed edit/test cycle. Jarvis delegates through the same service contract; it does not drive the desktop or create a second loop.

Separate responsibilities: conversation/objective state, provider protocol/capabilities, context/evidence management, tool registry/execution, permissions, persistence, presentation and operational telemetry. Reuse existing modules through typed ports; avoid a language rewrite or per-tool microservices.

Initial tools are read-only inventory/search/line reads/reference lookup/local Git. Each request/result has a validated schema, stable call identity, project/workspace binding, bounded payload and truthful outcome. Writes/processes/network enter later through distinct capabilities. File evidence contains path, line range, content identity and scope limits; changed files invalidate old evidence. Model-selected paths/commands never bypass native/server policy.

The coordinator maintains public task objectives, unresolved items and cited findings, not private chain-of-thought. It checks completeness, contradictions, no-progress and budgets after each result. Context assembly retains the actual objective across short follow-ups; history summaries retain provenance. No hardcoded client vocabulary, component ranking or fixed architecture assumptions.

Durable admission: local pending user message after journal persistence -> canonical accepted user message -> ordered tool/assistant events -> terminal result. Pending versus accepted must be visually distinct. Stable request/message/call identity prevents duplicates through reconnect; persist dispatch ownership before remote generation. Unknown provider completion must not trigger a blind generation retry. Restore failures preserve the original request and newer drafts.

Current SQLite messages/model_turns/tasks remain canonical; PostgreSQL retains protected provider/configuration ownership. Do not add another session database or perform a bulk migration. New storage requirements need schema review and one-table vertical delivery, preserving historic references. Streaming progress is a projection of durable events, not the only record of work.

Security enforcement lives outside the model. Workspace authority, filesystem identities, credential ownership, action policy, revocation, budget, process/network scope and output privacy are checked for each action. Ask/automatic-low-risk/full policies share non-negotiable secret and ownership boundaries; project full access is not whole-machine permission. Windows native execution has account-level risk and is not isolation.

Implementation status: bounded prefetch plus one model response exists. Model-controlled iterative tools, immediate optimistic pending display, normal-chat arbitrary build loop and independent engine packaging are planned, not complete.

Design references: [Tauri security](https://v2.tauri.app/security/), [OWASP GenAI security risks](https://genai.owasp.org/initiatives/top-10-for-llm-and-genai/), [Playwright best practices](https://playwright.dev/docs/best-practices).

## Executable model bindings — 2026-10-26

Migration 0004 adds one business table, coding_model_bindings. Columns: binding_id UUID PK; owner_actor VARCHAR(128); project_id VARCHAR(64) referencing canonical SQLite ownership logically; model_id UUID FK; credential_id UUID FK; credential_revision/provider_revision BIGINT; pinned model_code/provider_code; max_output_tokens INTEGER (256–8192); timeout_seconds INTEGER (15–120); request_id UUID; request_sha256/binding_sha256 CHAR(64); is_enabled BOOLEAN; created_at/disabled_at TIMESTAMPTZ. Unique owner/project/request identity. Configuration is immutable; disabling is repeatable and cannot re-enable a binding. No secret values or key fingerprints enter its public projection.

BindingStore validates the selected listed model, exact official endpoint/protocol, protected slot ownership/enabled state, adapter model-ID syntax and output limit. Binding identity includes owner, project, model identity/name, protected credential identity/revision, provider revision, output and timeout. Creation is metadata only, with no connection, call reservation, source access or inference. A replay uses the same request and never silently changes configuration. Creating access still requires the existing owner preview/confirm flow with exact selected files/hashes, protected tests, current policy, explicit source disclosure and bounded call budget.

BoundProvider reconstructs the chosen configuration from PostgreSQL, checks owner/project and current enabled/revision state, then resolves the pinned DPAPI key immediately before one-attempt OnlineProvider execution. New bindings explicitly pin official SDK endpoints, overriding SDK environment base URLs, and reject Groq custom environment headers. Legacy clients retain their prior behavior. There is no fallback, automatic key rotation or model substitution. Model context is capped at 24 KB before key decryption/client construction; the existing engine independently validates selected context, schema and patches. Reduced/unknown model output limits, disabled/de-listed providers/models, changed provider revision, rotated/disabled credentials or binding revocation reject future use. An already-started external request cannot be recalled by a later revocation; post-response freshness checks prevent stale output acceptance.

The shared canonical BuildJobs.binding and RepairRuntime create/fresh checks invoke an optional provider scope validator; ordinary providers retain their existing behavior. Dynamic binding fingerprints participate in connection approval. The wrapper checks again immediately before model use. These narrow Jarvis runtime changes avoid implementing a second coding loop. Owner setup filters bindings to the current owner/project and discloses the slot revision/context cap. Runtime provider aliases derive from immutable binding UUIDs. Restart reloads metadata, not raw keys; unavailable PostgreSQL leaves legacy registrations usable, while catalogue operations return explicit unavailability. A later catalogue list may rehydrate valid runtime entries without creating authority or making calls.

Desktop Settings → Project model setup registers/reconciles model metadata with a stable persisted intent and Web Locks coordination, then offers Review access for the exact runtime provider. Missing requested providers cause an error instead of defaulting to another model. Existing source/budget approval remains the authority boundary. Disabled/changed binding connections are projected as provider_unavailable and excluded from new task selection/admission. Metadata registration and disable remain usable with an offline runtime. Disabling blocks future use but does not revoke unrelated source resources or promise that an in-flight request stopped.

Each chat's explicitly chosen approved connection is a non-authoritative local preference keyed by project/chat. Its saved missing/expired/foreign credential connection produces an empty selection, not a silent model switch. Canonical accepted task/connection/proposal records remain in SQLite and record the actual requested model configuration; result details now display that recorded model when available. Device preference sync is not implemented, and no PostgreSQL conversation migration was performed.

## Encrypted credentials and discovered models — 2026-10-26

The provider slice was followed sequentially by migration 0002 (provider_credentials), verified with real PostgreSQL/Windows DPAPI tests before adding migration 0003 (provider_models). No SQLite session/task migration is performed. The first-table-only description below is historical.

`provider_credentials`: credential_id UUID PK; provider_id UUID FK; key_slot VARCHAR(64); key_ciphertext TEXT; protection_scheme VARCHAR(32), fixed windows_dpapi_v1; private key_sha256 CHAR(64); is_enabled BOOLEAN; revision BIGINT; created_at/updated_at TIMESTAMPTZ; unique(provider_id,key_slot). A DPAPI envelope binds the secret to authenticated owner, provider identity and slot. API responses exclude ciphertext, fingerprints and secret values. Importing the same slot/key is idempotent; a changed key increments revision. A revoked slot is not automatically enabled by importing it again. DPAPI decryption requires the same Windows user context; a future server deployment needs an appropriate server vault/KMS, not copied desktop ciphertext.

`tools/import_provider_credentials.py` reads only the existing canonical Jarvis .env key names, verifies official provider endpoint/adapter identity and imports their values privately. No renderer upload or plaintext-read route exists. Nine slots were imported (three Gemini, six Groq), with encrypted roundtrip verification. This is not proof that every slot has valid provider permissions. Original Jarvis configuration is preserved because other code still uses it. Existing approved runtime bindings continue using their prior credential resolution; model discovery uses the encrypted database vault. New keys/catalogue rows do not grant inference authority.

`provider_models`: model_id UUID PK; provider_id UUID FK; model_code VARCHAR(160), unique per provider; display_name VARCHAR(200); input_token_limit/output_token_limit nullable BIGINT; supports_reasoning nullable BOOLEAN; published_tokens_per_second nullable INTEGER; documentation_url VARCHAR(500); documentation_verified_at DATE; is_available BOOLEAN; discovered_at/created_at/updated_at TIMESTAMPTZ; metadata_source VARCHAR(64). Migration 0003 also adds an internal monotonic model_discovery_sequence to model_providers. Latest-started discovery wins, including empty responses; an older in-flight response cannot revive unavailable models. Provider revision changes also reject stale discovery.

`tools/refresh_provider_models.py` performs bounded official GET model-list calls only. URLs are fixed for Google and Groq, keys go only in authentication headers, redirects are rejected, body/page/time limits are enforced, and no prompts/project files are sent. It selects one enabled slot per provider; there is no key fallback/rotation to evade quota. An identified application User-Agent is required by the working Groq path; the initial default Python request failed, then the application-header request succeeded. Completed discovery replaces availability transactionally and preserves model UUIDs. Failures retain earlier catalogue data. Specialized image/audio/live/computer-use variants are filtered from coding choices. Groq candidates are currently limited to reviewed text-model profiles rather than guessing capabilities of every model ID.

Current live snapshot: 16 Gemini coding-filtered entries and two reviewed Groq text models (GPT-OSS 20B/120B). Being listed does not prove inference access, account free allowance, current quota or coding quality. Gemini token/reasoning metadata comes from its API. Groq output limits/reasoning/published throughput are supplemented only by dated official-documentation profiles. Throughput source: https://console.groq.com/docs/models, reviewed 2026-10-26; Gemini fields: https://ai.google.dev/api/models. Published speed is output tokens/second, not measured time to first token. Published-speed comparisons expire after seven days until documentation is re-reviewed. No billing rates or claimed free access are invented.

ModelClient provides validated reusable metadata and pure capability/context/published-throughput rankings. Settings offers model browsing/details; composer options keep existing approved project connections selectable, while other listed models are disabled and labelled access setup required. Browsing cannot change a provider grant, reserve calls or retarget an in-flight task. Dynamic execution binding is implemented in the current binding section above; live per-model inference benchmarks remain pending.

## PostgreSQL provider catalogue — 2026-10-26

The local PostgreSQL 17.4 instance registered as `skyra_tech` now contains database `skyra_code`. pgAdmin registration names are client labels, not database names. Database owner is `postgres`; dedicated schema `skyra_code` is owned by the existing authorized development login. Other databases and global role attributes are unchanged. The administrator password is not stored. Runtime connection configuration is DPAPI-encrypted in the private workbench state `postgres.json`, outside Git and renderer state.

First business table: `skyra_code.model_providers`. Technical ledger: `skyra_code.schema_migrations` (version, name, SHA-256, application timestamp). Explicit `tools/migrate_postgres.py` applies transactional checksummed SQL under an advisory lock; app startup does not create tables. Psycopg binary 3.3.6 uses bounded connection, statement and lock timeouts. Target database must be `skyra_code`. Migration SQL ships inside the coding-service wheel.

| Column | Type / rule |
| --- | --- |
| provider_id | UUID primary key, database generated |
| owner_actor | VARCHAR(128), authenticated controller identity; no body override |
| provider_code | VARCHAR(64), lower snake case; unique per owner |
| display_name | VARCHAR(120), trimmed, nonempty |
| adapter_key | VARCHAR(48), registered protocol metadata key |
| base_url | VARCHAR(2048), validated HTTPS or loopback HTTP; no credentials/query/fragment |
| is_enabled | BOOLEAN, default false; catalogue availability only |
| revision | BIGINT within JavaScript safe integer range; compare-and-swap updates |
| created_at / updated_at | TIMESTAMPTZ, database managed |
| created_request_id / last_request_id | UUID, owner-scoped unique receipt identities |
| created_request_sha256 / last_request_sha256 | CHAR(64), canonical operation/payload hashes |

Repository `ProviderCatalogue` owns SQL and returns only non-secret projections. API inherits canonical loopback/auth middleware, accepts strict validated bodies and requires controller role. Typed `ProviderClient` validates native responses; Settings owns presentation only. Per-owner transactional locks serialize the row limit and mutations; stale revision, reused identity with different content and duplicate code fail safely. Creation receipts remain replayable after later edits; update receipts cover the latest update only. Older superseded update retries conflict rather than silently reapply. No hard-delete route exists.

Native bridge exposes only catalogue list/create/update routes, with writes marked potentially uncertain on lost responses. The renderer persists the exact non-secret request before sending and uses Web Locks plus storage notifications to coordinate windows. Uncertain saves lock editing until same-request reconciliation. Credentials/keys never enter the catalogue. Catalogue entries do not retarget existing model grants, alter live budgets or issue model calls. Generic protocol execution, model catalogue, credential references and model selection are later vertical slices, not implemented by this metadata table.

Existing SQLite remains the canonical session, chat, task, policy and execution store at schema 20. No migration/drop/bulk rewrite of existing SQLite is included. Transitional actor ownership has no cross-database foreign key. Local development reuses the user-authorized LogHub login but targets only the new database/schema; production needs separate least-privilege application and migration credentials. No new logging transport or LogHub source changes.

## Implemented service boundary — 2026-10-22

The packaged delegation capability in services/coding is now implemented and mounted by the existing core host. Python CodingClient/JarvisCodingTool and TypeScript CodingTaskClient share its versioned task interface. An internal independent Windows workbench and explicit conversation command dispatcher are now implemented. Natural-language tool routing, local inference and full runtime extraction remain pending. Existing engine code and session databases have not been copied or deleted. This current section supersedes earlier foundation-only descriptions below.

Owner-approved connections pin workspace, protected test profile, selected files, provider/model binding, skill revisions, repair/feature mode, per-job limits, cumulative call reservations and expiry. Only controller credentials can create/revoke a connection. Background clients need a dedicated project-scoped coding_agent credential; broad agent/worker credentials cannot use this port. Direct clients use their controller credential with a connection bound to that identity. Submission accepts only goal, session_id and stable request_id. Origin comes from authenticated role.

The service queues work without opening a desktop or starting a runner. A separately configured owner-enabled background core/runner advances the existing tested engine. Ask mode preserves action approvals; proposal review is the default. Automatic proposal acceptance requires an explicitly selected connection setting and current full project policy. Policy changes invalidate the connection. Protected tests, execution profiles and separately reviewed source delivery remain enforced. No automatic Git staging, commits, pushes or deployments are introduced.

## High-level structure
Independent desktop -> coding service -> session orchestrator -> model provider/tool registry -> scoped workspace worker/test runner. Jarvis -> the same coding-service port. Neither desktop sends untrusted model output directly to a shell. Existing Jarvis core currently hosts the working implementation; extraction must preserve its permissions and state rather than reproduce the loop in another codebase.

## Technology direction
Windows Tauri shell; React/TypeScript workbench; Python runtime/worker extraction because the existing tested engine is Python; versioned JSON/HTTP API for language independence; SQLite for local durable state. Use hosted adapters first, local endpoint adapters later. Do not switch languages merely for marketing or increase context limits to hide selection defects. Hosted multi-user storage/authentication is a later design gate.

## Folder structure
apps/desktop (future independent UI/native shell); services/coding (implemented capability/client package; independent host pending); packages/protocol/src (typed task/skill/provider boundaries); packages/client/src (transport-neutral existing-core read adapter); packages/agent-runtime and workers/execution (reviewed extraction destinations); tests; docs. Empty/planned locations are not implemented services.

## Extraction sequence
Inventory dependencies on Jarvis core, authentication, DB schema, build jobs, proposals, task evidence and source delivery. Add contract/integration tests first. Extract one canonical engine package and make both hosts depend on it; no permanent copied engine. Version migration must preserve task IDs, conversation links, permissions and source hashes. Existing development SQLite databases remain distinct until an explicit bounded history import exists. Do not copy live database files or re-run completed tasks during migration. Remove old Jarvis authoring controls only after equivalent standalone paths are verified.

## Current client boundary
CodingClient accepts an injected transport rather than a token or arbitrary host. It reads registered projects, project dashboards, jobs and conversation messages/history from existing versioned core endpoints. Current adapter responses are unknown until product-specific decoding is added. The additional CodingTaskClient and Python CodingClient implement the v1 delegated submission/status/lookup/cancellation API described below. The original general task/capability interfaces remain target contracts and are not the implemented wire format.

## Session/database architecture
Canonical project -> sessions -> turns -> tasks -> tool attempts -> immutable evidence/checkpoints. Separate user messages, visible reasoning summaries, tool request/results, approval decisions and artifact references. Do not store credentials or hidden provider reasoning. A transactional outbox and attempt/idempotency identity must support streaming reconnect and interrupted-work reconciliation before production use. This target schema needs a migration review against the existing core schema before implementation.

## Model and skill architecture
Provider ports advertise context/output limits, structured responses, tool support, cancellation and local/remote identity. Never silently fail over to another provider or send files to a local endpoint assumed to be private. Skills are versioned guidance; tools/adapters implement document parsing, editing, browser actions and tests. Install/update requires dependency review, version pinning and resource permissions. MCP is one optional external tool transport, not the execution authority or a replacement for permissions.

## Verified extraction dependencies — 2026-10-21

| Existing source in skyra-jarvis | Observed coupling | Required extraction gate |
| --- | --- | --- |
| services/core/src/jarvis_core/build_jobs.py | BuildJobs receives runtime/worker/workflow, uses core.db directly, calls core._owned, imports dispatch/limits/store | Define job repository and authorization ports, preserve reservations/leases, then test service-host independence |
| packages/agent-runtime/src/jarvis_runtime/runtime.py | Imports jarvis_core errors/limits and skyra_coding.workflow; selected context and proposal hashes bind runtime to current authority | Extract canonical errors/limits and service-owned authorization/storage interfaces before moving modules |
| workers/coding/src/skyra_coding/workflow.py | Uses core ownership, registered workspaces/profiles, protected paths and durable task plans | Keep protection/approval semantics identical; do not expose a raw shell to compensate for missing ports |
| services/core/src/jarvis_core/coding_history.py | Joins conversation links, build jobs, proposals, delivery tasks and generation registrations in one SQLite savepoint | Versioned history projection/import and transaction boundary must preserve IDs and provenance |

Neither the current runtime nor worker directory has its own pyproject.toml at the inspected location. Proper package/build metadata and dependency pinning are part of extraction, not already completed. The three-module cycle is the reason not to move only workers/coding and call it an independent product. Introduce canonical packages and a service host with controlled migration; do not leave copied forks in both repositories. This phase changes no running database schema or execution path.

## Delegation identity
The intent's origin field is provenance metadata, never authentication. A future service must bind the caller to authenticated identity, project/resource scope and a replay-resistant request identity. Jarvis delegation may narrow an owner's grant but must not broaden it; selecting a skill cannot grant document/process/network access. The independent desktop must run with its own configured service credentials and lifecycle rather than requiring the Jarvis UI to stay open. The current injected read transport does not implement that host, secret store or delegation exchange.

## Reuse across Skyra products
Document skills should call verified capabilities from skyra-document-service or a shared adapter package; they must not duplicate format-specific editors inside each agent. Browser/E2E skills should consume skyra-e2e-suite's supported execution API/contracts once the integration is built. Integrate skyra-log-hub when its maintained logging package is ready. Each capability must expose its actual readiness and deployment needs; a project folder or declared manifest alone is not an available tool. The coding product owns developer sessions and execution orchestration; reusable document/browser/logging implementation remains owned by the corresponding service/package.

## Implemented v1 API and durable state

| Operation | Endpoint | Authorized caller |
| --- | --- | --- |
| Capability/readiness metadata | GET /v1/coding-service | controller or coding_agent |
| Approve connection | POST /v1/projects/{project}/coding-connections | controller only |
| List scoped connections | GET /v1/projects/{project}/coding-connections | controller or assigned coding_agent |
| Revoke connection | POST /v1/coding-connections/{id}/revoke | controller only |
| Submit goal | POST /v1/coding-connections/{id}/tasks | exact credential bound to the connection |
| Reconcile stable request | POST /v1/coding-connections/{id}/task-request | controller or assigned coding_agent |
| Read task status | GET /v1/coding-tasks/{id} | controller or assigned coding_agent |
| Request cancellation | POST /v1/coding-tasks/{id}/cancel | controller or assigned coding_agent |

The implemented task request contains goal, session_id and request_id only. Extra provider/file/budget/origin/permission fields are rejected. A service task ID is the existing build-job ID, not a low-level core task ID. Its projection exposes actual state, phase, calls, steps, control, deadline, proposal and run references. Pending cancellation remains pending; do not display it as confirmed completion. Reconciliation is a read operation carried by POST so arbitrary request IDs do not become query-string credentials/cache keys.

The proposed CodingIntent/CodingServicePort in packages/protocol remains the future general-agent contract. The implemented v1 delegation contract is packages/client/src/tasks.ts and the HTTP endpoints above; do not send the draft intent object to these endpoints.

### Database ownership during migration
Core SQLite schema 16 stores coding_connections (approved immutable configuration, exact credential digest, policy version, expiration, total/reserved call slots, state, approval identity) and coding_delegated_tasks (job, connection, stable request identity/digest, conversation, server-derived origin, creation time). Existing coding_job_links preserves the same conversation/job history projection. No chat databases were copied or merged. Jobs/proposals/low-level tasks/evidence continue using the existing tested schema and worker.

Core transactions now support nested savepoints. An outer BEGIN IMMEDIATE atomically reserves a connection's call slots, creates the existing engine job and records provenance. Identical concurrent requests resolve to the same job; changed payloads under the same request ID conflict. Any admission failure rolls back slots, job/session links and events. Reservations are conservative capacity approvals, not actual provider billing; cancellation, provider errors and unused cycles do not automatically refund them. Current bounds are 64 total slots per connection, 1–8 per job, 20 selected context files, five pinned skills and a maximum seven-day connection lifetime. There are at most 100 connection records per project in this initial local version.

### Enforcement and lifecycle
The new dedicated coding_agent role cannot access general projects, arbitrary file/process tasks, model-turn creation, worker dispatch, approvals or legacy build-job APIs. It can discover only assigned project connections, submit within immutable scope, inspect linked task status and request cancellation. General agent/worker roles cannot be delegated this capability. Direct controller clients use the same service with their own connection, and retain existing owner authority.

Creation binds workspace configuration, protected test profile, provider/model/settings and selected skill hashes. Submission rechecks bindings and project policy version. The scheduler and in-flight supervisor recheck connection revocation/expiry/policy drift. Connection revocation requests cancellation; already-running external work may require existing uncertainty/reconciliation handling. Job deadlines are capped at connection expiry. Removing a credential prevents client access; explicitly revoking its connection stops its delegated job authority. No claim of OS isolation is introduced by native trusted-project execution.

State events use the existing project-scoped event table with coding_connection.created, coding_connection.revoked and coding_task.submitted, plus existing build/proposal/test/delivery events. Correlate via job/connection/session/request IDs. The future Log Hub package remains a separate integration; this is not an ELK telemetry implementation.

### Current deployment and remaining work
The canonical delegation package is owned by this repository and imported as an optional adapter by the existing core API. It is locally installable with the pyproject in services/coding and has no non-standard-library runtime dependencies of its own. Core still supplies the FastAPI host, SQLite authority, tested agent runtime and worker. Missing service packages report unavailable and mutation fails closed. Loading the package does not activate credentials, grants, provider calls or runners.

The hidden owner-configured core/runner executes queued work with the desktop closed. Submission never launches the desktop or starts a runner. Full independent hosting/execution-package extraction is not complete. Natural-language dispatch must still bind the callable JarvisCodingTool to trusted conversation state and persist tool-intent IDs. A standalone coding desktop/native credential bridge remains next; opening a task there will be optional for inspection/review. No new coding UI was added to Jarvis.

## Explicit conversation dispatcher — implemented 2026-10-22

The canonical ConversationCodingDispatcher lives in services/coding/src/skyra_coding_service/conversation.py. It wraps the existing DelegationService and does not duplicate execution, providers, permissions or budgets. The host API offers:

| Method | Path | Purpose |
| --- | --- | --- |
| POST | /v1/conversations/{conversation}/coding-commands | Explicit goal/connection/request_id submission, returning task and request/receipt message IDs |
| POST | /v1/conversations/{conversation}/coding-command-request | Reconcile by connection_id and original request_id; command is null when absent |
| POST | /v1/conversations/{conversation}/coding-tasks/{task}/observe | Persist a deduplicated actual-state observation and return status message ID |
| POST | /v1/conversations/{conversation}/coding-tasks/{task}/cancel | Request cancellation and persist the actual resulting pending/terminal observation |

All four require controller or coding_agent authentication. Submission still requires the exact credential approved in the connection; controller access does not impersonate a delegate. Project/session ownership and connection scope apply. The only submission fields are goal, connection_id and request_id; no model/file/permission/budget overrides are accepted. The native gateway/router must bind the selected connection and conversation outside model input. The Python ConversationCodingTool and TypeScript ConversationCodingClient implement this contract. Capabilities report conversation_commands and natural_language_dispatch=false.

### Durable state and replay

No new tables or migration: schema 16's messages, coding_delegated_tasks and build_jobs are canonical. A SHA-256 of conversation/request_id namespaces the engine admission and deterministic message identities. The outer host transaction/savepoints commit request, immutable receipt, job, event provenance and call reservation together; any history/admission failure rolls back all. Changing a goal or connection under the same conversation intent conflicts. Concurrent duplicate requests create one job and two messages. Restart reconciliation returns the current task plus original message references without resubmitting or spending another reservation.

Owner requests have user role; delegated requests have structured coding.request tool role. The immutable coding.submitted acknowledgment explicitly does not claim completion or source delivery. Observation messages contain schema-versioned coding.observed engine projections. Their content digest excludes new timestamps, so unchanged polls reuse a message. Observing is explicit POST, not an unexpectedly mutating GET. Cancellation requests against already terminal tasks return their actual terminal state; pending cancellation remains running/control=cancel. Failed observation persistence rolls back associated cancellation changes.

This is an explicit conversational command backend, not natural-language tool inference. Ordinary Chat/Plan instructions and schemas remain unchanged and non-executing. Existing Jarvis chat composer/native bridge does not yet invoke these commands; independent UI and trusted-router integration remain next. The hidden runner still must be configured separately. No connection or provider grant is activated by installing the code.

## Standalone Windows workbench — implemented 2026-10-22

The internal preview now has a native application in apps/desktop. Tauri/Rust owns the window, protected credentials and loopback transport; React/TypeScript owns presentation. Jarvis receives no editor/workbench UI. Both clients reach the same canonical coding capability and existing execution engine:

```mermaid
flowchart LR
  J[Jarvis trusted host] -->|Bound Python tool / background HTTP| C[Coding capability in current core host]
  U[Skyra Code renderer] --> N[Native Rust credential / route boundary]
  N -->|Fixed authenticated loopback HTTP| C
  C --> E[Existing runtime and coding worker]
  C --> D[(Existing SQLite schema 19)]
```

### Current folders and ownership

- apps/desktop/src/App.tsx: workbench composition and presentation; useWorkbench.ts: session/request lifecycle; sessionJournal.ts: pending-intent persistence; workbenchService.ts: shared SDK instances.
- apps/desktop/src/Approval.tsx, Review.tsx and Transcript.tsx: independent exact-action review, bound proposal review and structured history presentation.
- packages/client/src/catalog.ts: bounded project/session/connection/history response decoders; conversation.ts and tasks.ts: canonical task/command contracts.
- packages/native-transport: reusable Tauri-independent Rust coding transport. Controller credentials stay here; it cannot create arbitrary tasks, change policy or grant a coding connection through renderer requests.
- apps/desktop/src-tauri: window/application identity, IPC capability declarations, embedded frontend and GUI subsystem entry point.
- services/coding: canonical Python capability, command dispatcher and headless clients. tools/link_native_connection.py links already protected owner metadata without decryption/server calls.
- Root Cargo.toml/Cargo.lock/rust-toolchain.toml: one Rust workspace, one lockfile, pinned 1.99.0 toolchain and release profile. The frontend has a pinned apps/desktop/pnpm-lock.yaml.

### Native boundary

The native client reads only port and controller_token_dpapi from its private profile, defaulting to %LOCALAPPDATA%/SkyraTech/CodingAgent/connection.json. The configuration is bounded to 16 KiB; DPAPI decrypts in the current Windows account; the renderer sees readiness only. Native host overrides used by isolated acceptance are environment values supplied by the test process, not renderer arguments.

Requests go only to literal 127.0.0.1 with the configured valid port. No ambient proxy, redirects or automatic retries; explicit fixed method/path allowlist; no generic URL, filesystem or process command surface. Bodies are bounded to 64 KiB and responses to 1 MiB. Errors expose safe codes and mutation uncertainty rather than arbitrary error bodies/credentials. The page CSP allows native IPC and local assets, with no remote model/network connection from the renderer.

Connections expose credential_matches as an exact identity/role match indicator, without exposing the credential digest. Desktop selection filters matching active connections with capacity and lifetime; server admission still rechecks all bindings/policy and remains authoritative. A controller can inspect/approve/cancel owned delegated work without impersonating its delegate for submission.

### Session lifecycle and uncertain requests

Project/session display preference is local and non-authoritative. The task request's connection, goal and stable ID are journaled before its first mutation, with no credentials in that journal. Reload can reconcile the same request, and malformed journal data blocks a new intent. Selected-task and project/session generation guards reject stale async responses. Status polling reads recorded engine state; explicit observation writes a deduplicated tool record. Snapshot completion remains separate from reviewed source promotion/deployment.

The additional POST /v1/conversations/{conversation}/coding-command-withdraw accepts connection_id/request_id under the same exact credential and session checks. Under the database write lock it either returns the already-admitted command unchanged or writes a coding.withdrawn tool-message tombstone. Delayed conversational submissions under that stable intent conflict. Withdrawal is idempotent, creates no job/reservation, grants no access, refunds nothing and does not silently cancel an existing job. The API/SDK/UI use this before clearing a pending draft. No schema change beyond 16 is needed.

### Packaging and verification boundary

Frontend type-check/build runs before Tauri packaging. Release builds must enable custom-protocol to embed assets; a compile-time guard rejects a release that would depend on the development server. The GUI PE subsystem suppresses an application console. Closing the workbench does not terminate the separately configured core/runner.

Browser preview is visibly fixture-only and cannot access credentials. A native window always uses IPC, even if a preview query is present. Native acceptance uses an isolated protected configuration, WebView profile and generated workspace/provider. Full-policy proposal review and ask-policy exact action approvals were exercised through the actual WebView2 application, including protected tests and history reload. Fixtures prove integration, not free-model quality or product completion.

Remaining: execution-source/test-runtime/policy onboarding, general editor/inspection tools, resumable streamed activity, natural-language Jarvis tool routing, local inference, richer skill/MCP adapters, complete engine-host extraction and commercial release/signing. Existing core state/engine code are preserved during migration.


## Workspace catalogue and database migration 17
The reusable service module skyra_coding_service/workspaces.py owns read-only folder registration; the shared TypeScript WorkspaceClient and native desktop use the same owner-authenticated API. Native Browse uses Windows IFileOpenDialog on an STA thread, not a shell/terminal or renderer file API. The renderer receives the selected path for review; the server independently validates local absolute directory ancestry and rejects symlinks, junctions, UNC/device roots, home/drive roots and parent traversal. Only directory metadata is inspected, never file contents or a recursive tree.

Canonical SQLite migration 16 -> 17 adds coding_workspaces(project primary key/FK, owner, unique normalized directory, directory identity JSON, created) and coding_workspace_requests(owner + request_id primary key, reviewed digest, project FK). Existing conversations, messages, jobs, approvals and grants are preserved. Directory identity uses filesystem device/inode. Exact replay recovers the original project even if the directory later disappears; new previews reject changed directory identity and metadata reports unavailable. The request ledger also records intents that reopen an existing folder. Project creation, bookmark, event and request are atomic in the existing write transaction/savepoints. No execution resources or model-call reservations are granted.

POST /v1/coding-workspaces/preview accepts directory/name and returns an immutable metadata plan, SHA-256 and optional existing_project. POST /v1/coding-workspaces/register accepts those reviewed values, expected_sha256 and stable request_id. GET /v1/projects/{project}/coding-workspace returns owner-scoped metadata/status or workspace=null for legacy registered projects. Only controller credentials may use this API; coding_agent/worker/agent credentials cannot onboard. Existing host-approved admission and protected execution profiles remain independent.

The UI journals the reviewed metadata and stable registration request before mutation. Reopening recovers that intent; corrupted journals block new onboarding. Retry cannot create a duplicate project, and catalogue refresh must succeed before clearing the journal. The onboarding dialog isolates background controls, traps keyboard focus, invalidates review when fields change and fits compact windows. This is folder bookmarking/session onboarding, not full arbitrary-project execution or source admission.

Legacy compatibility: when the selected directory has one unambiguous owner-owned existing-project source registration, onboarding reopens that project and adds its bookmark without changing its policy/resources or session history. Multiple project bindings require explicit selection of the existing project. A project already bookmarked elsewhere is not silently rebound. Existing configured projects are not forced back to read-only; only newly created projects start read-only.

The metadata review fingerprint includes existing_project as well as the path identity/name, binding the exact create-versus-reopen decision. A concurrent different registration changes that decision and requires re-review; replay of the original admitted request still recovers its durable receipt.


## Owner connection onboarding API
The reusable owner_setup module wraps the canonical DelegationService. GET /v1/projects/{project}/coding-setup returns only that owner's policy-authorized host scopes, their selected paths/protected profile names, and configured provider/model names. POST .../preview validates the same canonical template checks as connection creation and returns the exact test profile/command, provider settings, selected content hashes, policy version, immutable binding, expiry and total call budget. No source contents or credential digests are returned. Review SHA-256 additionally binds the hidden native credential identity/role. POST .../confirm accepts the original input, expected_sha256 and stable request_id, revalidates under the existing transaction and creates a normal coding_connections record bound only to the authenticated controller. A different token of the same owner cannot reuse the review. No policy/resource/delegate changes can be supplied by this interface. Source changes between review/confirmation require another review; subsequent tasks use the approved logical context and existing engine bindings, not a permanently frozen unprotected source hash.

POST .../request recovers a connection by owner-setup request identity, requiring exact credential/project scope. POST .../withdraw serializes with confirmation and either returns an already admitted connection unchanged or writes an immutable coding_setup.withdrawn event whose subject hashes credential, role, project and request identity. A delayed confirm conflicts after withdrawal. Withdrawal does not revoke admitted access, cancel work, refund reservations or create a connection. The canonical event is an authority tombstone, not an external diagnostic log; future event retention must preserve these tombstones or migrate them to an equivalent durable intent table. No schema beyond 17 is introduced.

Native IPC permits these dedicated owner endpoints while generic policy mutation, arbitrary connection/delegate creation, arbitrary process requests and provider chat remain blocked. Renderer state has no credential value. The UI stores reviewed metadata/input/request identity before confirmation, looks up the original request on recovery, refreshes the canonical project catalogue before clearing local intent and offers server-backed withdrawal. Corrupt journals block replacement. Host-configured source admission and project permissions remain separate requirements.

Confirmation rechecks the created canonical connection template and current selected hashes before committing. A changed binding or source during creation raises a conflict and rolls the grant/event back within the same outer transaction. The injected provider-change race is covered by the owner setup suite. Missing usable test profiles/providers produce a host-setup-required catalogue rather than an unusable scope.


## Reviewed source preparation and schema 18
SourceSetup reuses the existing skyra_coding.admission.ProjectAdmission and Workspace snapshot/baseline engine. The source directory comes only from the owner-owned coding_workspaces bookmark; folder identity and ancestry are revalidated on each operation. The renderer supplies only 1..20 relative existing file paths, a nonempty protected subset and bounded stable request identity. Existing engine boundaries reject traversal, symlinks/reparse points, linked files, generated/internal paths, private key/database types, oversized/non-UTF-8 inputs and .env paths. Preparation additionally rejects common private application credential directories/files. No contents are returned to the renderer or a provider; review carries hashes and metadata. Protected paths here are owner selection metadata, not proof that a test command ran.

Canonical SQLite migration 17 -> 18 adds coding_source_preparations(project FK, request_id, reviewed digest, immutable plan/config JSON, state, created; composite primary key project/request_id). Existing folder, session, chat, job and grant data remain in place. States are preparing, prepared and withdrawn. A durable preparing record/event commits before filesystem materialization. Snapshots live under the host database parent's coding-source-preparations directory, outside the selected source; deterministic generated names bind project/request identity. Host-state ancestry and source separation are checked before creation. Preview may initialize that empty private state directory, but copies no source until confirmation.

POST /v1/projects/{project}/source-setup/preview returns versioned selected hashes/identity/flags and a SHA-256 review. POST .../prepare rechecks the review, reserves durable identity and invokes canonical materialize. POST .../request returns actual preparation state and validates manifest/baseline plus current source freshness. GET .../source-setup lists at most 20 saved metadata records. POST .../withdraw seals an unstarted identity as withdrawn; delayed preparation conflicts. Already started/prepared work is recovered without deletion. All endpoints require the owner controller; coding_agent/worker credentials cannot prepare arbitrary folders.

A completed on-disk admission can finalize after a crash. A durable request with no output can safely retry the identical reviewed selection. Partial existing output is retained and marked reconciliation-required; there is no blind overwrite, automatic cleanup or reuse. Canonical snapshot integrity and current-source freshness are reported separately. Later source edits do not destroy the prepared baseline. Confirmation/preparation never changes project resources/mode, approves a runtime command, creates model-call grants or starts tasks. No fake LLM specification/model turn is created to bypass existing execution-registration requirements.

The shared SourceSetupClient and standalone desktop use native IPC with an explicit path allowlist. The UI journals the original reviewed selection before preparation, supports lookup/retry/withdrawal and retains saved history. Editing a selection invalidates review. Corrupt local journals fail closed. Newly selected folders still need reviewed executable/profile/test-command binding, project policy and a coding connection before they can execute.


## Runtime activation, schema 19 and scoped runner discovery
ActivationRegistry consumes a fresh prepared-source receipt and reuses ScaffoldRegistry's canonical candidate validation/publication, NativeExecutor, FileWorker, protected profiles, executable identity checks, toolchain binding and delivery-boundary machinery. Existing registries and prepared-source activation share the FileWorker registration lock; no models/tests execute under that publication lock. No second coding engine or alternate task database is introduced. Restore allows legitimate unprotected working edits while preserving immutable baseline/protected-test checks. Preparation status now distinguishes activated working changes from protected/baseline corruption.

Runtime catalogue entries derive from configured, owner-enabled native profile executables named python.exe/python3.exe/node.exe. Executable hashes and preset IDs are reviewed; the renderer cannot send an arbitrary path/argv. Python uses an isolated host-owned bootstrap that imports stdlib unittest before adding the snapshot root; selected .py paths must be importable names. Node uses --test --test-reporter=spec -- followed by selected JS/TS test paths, preventing option injection. These presets do not provision third-party dependencies or run Playwright/npm build scripts automatically.

Canonical migration 18 -> 19 adds coding_source_activations(project FK, request identity, preparation identity, owner, exact worker credential digest, review digest, immutable config/checksum, state, created; unique project/preparation) and a worker/owner/state index. Existing preparations, folders, chats, jobs and grants remain intact. Config records point to the original prepared snapshot, selected files, protected paths, exact preset argv, timeout, primary executable hash and source/delivery boundary. No fake model turn/specification is manufactured.

GET /v1/projects/{project}/source-activation returns scoped trusted runtimes, opaque worker choices and saved activation metadata. POST .../preview binds current source/preparation/manifest, executable, test preset, timeout, current policy version/resources, requested ask/full mode and exact worker selection to the hidden owner credential. POST .../confirm requires explicit native-execution consent and the exact review hash, then atomically records registration and updates policy with the new workspace resource only, preserving existing resources. The original source/delivery resource is not granted. Runtime publication follows commit and status distinguishes active from reconciliation-required. Identical request recovery does not regrant permissions or bump the policy version. POST .../request recovers actual status. POST .../withdraw blocks late unconfirmed approval with an immutable credential-bound coding_activation.withdrawn event, or returns already admitted access unchanged; it does not revoke existing grants. Authority tombstones must survive future event retention.

The owner-approved record also binds one configured worker credential of the same actor. GET /v1/runner/projects (worker only) returns its owned static scopes plus only projects approved for that exact token. Worker project_scope checks the same records before runner/tick; other same-owner workers gain no access. Renderer IPC cannot invoke worker discovery/tick or mutate generic credentials/policy. The hidden runner refreshes this read-only catalogue, validates IDs/count <=100, retains its last explicit set on transport/parse failure and preserves round-robin position when unchanged. Existing in-flight dispatch stays bounded to four. No auth file or runner configuration is silently broadened; API approval state is canonical. Preview rejects grants exceeding the worker's 100-project bound.

Host native enablement, configured executable/worker credentials and background service remain prerequisites. Activation is trusted Windows-account execution without an OS sandbox. Source remains untouched by coding in the snapshot; delivery/deployment/commits are separate actions. Full independent host packaging, general shell/dependency tools, broader test/build adapters and model-quality evaluation remain incomplete.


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


## Real E2E supervision host -2026-10-24
`tools/local_workbench.py` uses the canonical Core/API, delegation service, existing build_e2e adapter, FileWorker, NativeExecutor and hidden runner. It does not introduce another agent loop. Persistent state uses Windows user AppData; credential hashes are registered locally and the native connection/worker secrets remain DPAPI protected. The visible native session receives actual prompts, proposals and review/status messages. Default startup is read-only. Provider mode requires the separately reviewed private session and bounded grant and starts no task by itself.

The verified E2E task used installed pinned Node/TypeScript/Vite and the existing reviewed frontend dependency junction driver, not arbitrary dependency installation. Operational events use the existing shared Jarvis LogHub boundary; SQLite remains the canonical conversation/task record. Model responses and sent-context digest/byte evidence are retained in private state. Source excerpts now accept a stricter reviewed byte cap (default24KB, this task12KB); this is a byte guard, not a guarantee about a provider's token quotas. An oversized request remains a spent reservation and never silently retries.

Independent Playwright acceptance is supervisor-owned. The browser contract was initially admitted read-only, then removed from model selection when candidate growth reached the96KB source-context limit; it stayed unchanged outside the agent edit scope. All other source/configuration inputs remained protected. This narrowly scoped workflow does not complete the planned general separation of execution inputs, model context and frozen dependency artifacts. New delivery generations still need continuation/source review.


## Multiple supervised task generations and bounded diagnostics -2026-10-24
The persistent workbench can register distinct reviewed workspace/profile/provider/target scopes while retaining older snapshots and task history. All scopes use the same canonical RepairRuntime/FileWorker/NativeExecutor; there is no copied agent loop. The fixed visual acceptance adapter pins its separately protected manifest and installed dependency hashes. Scope names/paths are host-owned; duplicate bindings and out-of-state directories reject. Provider grants and reservations are carried forward when old connections are revoked; cancellation never refunds them.

Source projection optionally emits bounded diagnostic excerpts while retaining full local evidence, evidence/task IDs and full-output SHA/byte count. Excerpts are explicitly marked and never imply passing omitted output. Default behavior stays unchanged. Local byte-cap rejection now has the safe context_budget_exceeded code instead of a misleading generic provider failure. Rate-limit audit retains only allowlisted limit scope and bounded delay, never raw exception bodies or automatic retries.

Known native onboarding limitation: it currently creates1-call/1-cycle feature tasks with no selected skill bindings, although the backend supports larger bounded repairs and pinned skills. A future native settings/review update must expose these choices explicitly; registered skills are not automatically active. Source continuation/general frozen dependency provisioning and standalone packaging remain unfinished.

Explicit source views also support an all marker for an individually admitted file. This safely follows an absent creation target into its current repair contents while preserving canonical hashes, protected flags and the original total byte cap. Other files remain metadata-only; unadmitted paths still reject. It fixes a supervisor setup defect where corrective tasks omitted the very file needing repair. No model obtains ambient project-file access. Eleven source-view/supervisor tests pass. Gemini reasoning level can be explicitly configured per reviewed scope; changing it requires a new matching connection approval, without refunding spent reservations. Offline scope creation starts no inference.

The owner/delegation API CodingTemplate and native owner selection/connection decoder now share the engine's32-file selected-context limit. The actual32-file preview/confirm boundary, mandatory protected test retention,33-file denial and zero-inference setup are tested. Source preparation has its own existing preset limits; this does not grant arbitrary project access. Offline supervisor preflight checks both the canonical96KB local selected-context limit and the separate reviewed provider-view byte cap before admission.

For a bounded supervised pilot, host scope execution_files may include immutable compiler/runtime dependencies outside model context. They remain in the registered snapshot and their relative file hashes are embedded in the protected fixed-driver manifest, verified before and after tests. Model edits still must target its canonical selected-context records; execution-only paths are not selectable patch targets. No file/count/egress limits were increased. This is host-configured execution provisioning, not automatic general dependency installation or OS isolation. The actual native review selects only the stated model inputs while its test command uses the larger pinned snapshot.

Proposal review observes task state/phase changes as well as proposal identity, so an open panel can move from a generating null response to a reviewable proposal without reopening. A null failed attempt has no approval control. Durable expired tasks/connections are cancelled/revoked and readmitted with fresh receipts; counters/history are retained. The canonical SDK also proved submission, review and tested source delivery in the same chat while the desktop was closed for a native rebuild.


## Conversation-first desktop presentation - 2026-10-25
The existing useWorkbench state/transport remains the canonical UI integration. New Settings uses native HTML dialog focus trapping with explicit launcher-focus recovery after unmount. Moving source/runtime/owner setup launchers changes navigation, not their API contracts or policy. Settings does not initiate inference; closing it grants no capability. Appearance is still local non-authoritative preference.

Activity is a presentation component over CodingTask state/diagnostics, not a new runner. It shows review entry points, preserves cancellation precedence and suppresses animation for stale/unobserved worker contact. The inspector is closed by default and uses a compact-window overlay; its internal close control is required when it covers the topbar. The transcript retains every original message and raw tool record; this update does not migrate history or add server search.

Review groups proposal replacement excerpts by exact path for file navigation. Each hunk retains its original old/new content. The complete original proposal and context remain inspectable and acceptance remains bound to original context/response hashes; no selective file acceptance or full-file reconstruction is implied. Branding tokens remain in branding.css; workspace.css owns the new layout, imported after legacy styling. Both files are local bundled resources; no new package or remote script was introduced.


### Next history contract work (planned, not implemented)
The existing messages endpoint uses after/limit ascending pagination; the desktop currently reads the first20 and appends later pages. A latest-first experience requires a compatible bounded before-cursor contract, chronological rendering and a stable scroll anchor when prepending older pages. Do not fetch the entire conversation just to find its last message. Preserve the existing endpoint for SDK callers, enforce conversation ownership and response-size bounds, and test concurrent inserts, wrong-project cursors, empty histories and reload.

Session titles, rename/archive/pin and search need canonical persisted metadata with migration and authorization tests; localStorage is not the source of truth. Search must identify the matching message and scope without causing model calls. Viewing/resuming a session must not replay tasks or reserve inference. Independent host extraction remains a separate gate; presentation changes do not remove the shared Core dependency.


### Implemented latest-first history slice - 2026-10-25
Supersedes the planned cursor work above: skyra_coding_service.history owns a bounded read-only projection over the existing canonical messages table. The shared Core API adds a narrow authenticated route; no new store, schema migration, copied database or agent loop. A SQLite savepoint keeps cursor validation and projection coherent. Initial newest-page selection filters the canonical conversation and orders by message ID; older exclusive cursors stay stable across new insertions. Large-history query-plan/index optimization remains a measured follow-up, not a verified performance claim. ConversationHistory owns scroll restoration and prepend anchors, while useWorkbench retains canonical state/recovery. Metadata titles/rename/archive/pin and message search are still planned.


## Chat organisation and schema20 - 2026-10-25
Canonical Core migration19->20 adds coding_chat_metadata (conversation FK/PK,title,pinned,archived,revision,updated), coding_chat_requests (conversation/request identity PK,digest,immutable result), and messages_conversation_page index(conversation,id). Migration is atomic and preserves existing messages/tasks/policies; no transcript copy or external search service. Older binaries cannot open schema20; use the upgraded host and retain the private pre-upgrade backup for recovery. Tests that simulate older schemas remove only their fixture-only new tables/index before downgrading the fixture version; production migration drops no table.

skyra_coding_service.chats owns projection and transactional metadata changes. Read projection uses a SQLite savepoint; edits use the canonical transaction, ownership and exact-revision check with durable request receipts. Default titles are derived without inference from bounded first-user content, normalize whitespace and remove control/format characters. Custom titles are separate metadata. Catalogue title matching is a bounded-result, project-scoped scan; large-catalogue/FTS performance is not yet benchmarked. No full-text message-search claim.

ChatSidebar has request-generation guards, project remount isolation and explicit active/archive views. ChatEditor stores stable edit intents before mutation, validates receipt identity/revision and refreshes authoritative metadata afterwards. Shared Modal provides focus containment/Escape/restoration for Settings and chat editing. Existing task submission, history paging, source delivery and native authority boundaries remain canonical. Each newly created chat clears list filters so it is visible; selecting an existing result preserves its search context.


## Project chooser and local draft boundary - 2026-10-25
ProjectSwitcher replaces the permanent project list with a searchable, keyboard-accessible Modal. Ctrl+K opens it; an explicit initial-focus marker focuses search after showModal. Existing reviewed folder registration is unchanged. Chat list owns its remaining sidebar scroll space; Settings remains reachable in compact native windows.

Unsent drafts are a bounded local WebView preference/cache, NOT canonical chat history or execution authority. draftStore uses key skyra-code.draft.v1:{project}:{session}, version1 JSON with bound project/session, text(max8000) and actual local updated time. Invalid/oversized/mismatched data is retained and blocks new submission until explicit discard/recovery. Writes compare the loaded raw snapshot; storage events expose detected external changes rather than silently replacing visible text. This is best-effort local conflict detection, not a cross-window transactional database or cloud synchronization guarantee. Draft text/keys are never sent to logging or a provider by restoration.

A pending request may carry optional draft_sha256, a local SHA256 of its exact raw draft snapshot. This field never enters task API payloads. Admission reconciliation retains stable request identity; only the matching submitted snapshot is cleared, and hashing rechecks storage before removal. A newer/different or legacy-unbound draft remains intact. Draft cleanup failure cannot invalidate admitted work. Pending goals take precedence in the locked composer; withdrawal preserves the goal without silently replacing a different saved draft. Drafts are stored unencrypted in the private WebView profile, like other local UI state; no server draft synchronization, encryption or complete multi-window locking is claimed.

The typed dashboard decoder consumes existing runtime.providers name/model metadata. Composer model labels resolve approved connection bindings to actual configured model IDs, with a provider-binding fallback for older hosts; no arbitrary model or scope is authorized by display selection. Work mode, project execution policy, proposal acceptance and per-task budget are separate read-only details. Managing access uses existing reviewed setup. Ask/Plan authoring and BYOK provider onboarding still require explicit backend integration.

## Message-content search and anchored history — 2026-10-25

An authenticated read-only POST searches the selected owned project's canonical SQLite messages with literal Unicode casefold matching. Bound parameters, owner checks, safe integer cursors and a fixed snapshot prevent SQL wildcard interpretation, cross-project cursor reuse and newer inserts shifting subsequent result pages. Archived chats and tool records are excluded unless requested. Results contain bounded plain-text snippets, not HTML. This is a literal scan with bounded results, not indexed full-text or semantic search; large-history throughput has not been established. No schema migration, model request or task admission is involved.

The selected hit loads a contiguous context window containing the exact message. The UI marks and centers it, keeps older-page navigation, and offers Back to latest instead of silently mixing disconnected history ranges. Generation/project/session guards reject stale responses. Validated scoped chat-info reads support sessions outside the recent catalogue. Search terms remain in memory and are carried in the request body, not URL query strings or application search logs. Per-session drafts and pending task identities remain independent; explicit task submission returns to current history. Unicode title contracts count code points consistently across Python and TypeScript.

## Read-only full-file proposal review — 2026-10-25
`packages/client/src/proposal.ts` validates proposal/project/hash receipts, selected context files and host-normalized patches. It rejects protected/unselected/duplicate targets, mismatched expected hashes, unsafe paths, missing/ambiguous anchors and unchanged patches. A new file requires an explicit absent context record. Full proposed text is derived locally from the exact captured input and normalized replacement; no disk read/write, provider call, host schema or API change is needed. The host remains authoritative for input freshness, execution approval and protected tests; the client does not claim to independently recompute the context/response cryptographic digests.

`FileDiff` presents immutable full files and numbered unified/paired split line diffs. Alignment trims equal edges and bounds the dynamic-programming table to250,000 cells; larger changed regions use a disclosed coarse replacement. Above200,000 combined characters or6,000 newline characters per file, the UI skips line alignment and shows complete full-file text. Diff rendering is capped at1,200 rows with an explicit Full files fallback. These are review display budgets, not file-writing authority. Final-newline and exact line-ending strings remain in the source projection; line rendering removes newline terminators only for display.

The expanded modal shares focus trapping/Escape restoration. Review state is keyed by task/proposal/state/phase so stale review consent does not carry into a replacement proposal. Acceptance still posts the exact context and response receipts to the existing host. A whole-file empty replacement is Modified, never Deleted. Tested snapshot status and separately reviewed source delivery remain separate workflows.

## Readable conversation projection — 2026-10-25
The transcript now separates user/assistant message bodies, immutable saved tool updates and the latest fetched task status. `conversationPresentation` maps only supported event kinds/states to fixed human-readable descriptions; it ignores arbitrary interpretation/summary claims in tool payloads. Unknown/legacy records retain their original text in expandable technical details. This is a display projection, not new inferred reasoning or an additional canonical message store. Cancellation requests remain pending until acknowledged; successful snapshot tests do not imply source delivery.

`MessageBody` renders a limited safe block subset (paragraphs, headings, bullet lists and fenced code) using React text nodes. It does not execute code, HTML or embedded images, and it is not a complete Markdown engine. No provider request or dependency is added. `ConversationHistory` renders current task status only for the selected session, separately labelled from saved messages, and hides it while viewing a search window. The one scroll surface retains older-page anchors and offers Jump to latest without opening a modal. Existing canonical messages, IDs, search cursors and task/source approvals are unchanged.

Saved/current deduplication uses the latest observed task's exact project/session/task identity, state, phase and control. When it matches, retain one saved summary and a task-details action; otherwise keep the separately labelled current status. History reads preserve existing feedback so clearing notices cannot move the viewport during pagination. Prepending records captures a visible message ID and viewport-relative offset, with height-delta fallback, rather than relying only on total scroll height after details expansion.

## Scoped historical task review — 2026-10-26
`packages/client/src/taskReview.ts` extracts navigation references only from known saved coding receipt kinds. A reference is never execution authority: fetched tasks must match task/project/session before any proposal/run/delivery request is made. `HistoricalTask` is separate from `useWorkbench` current task selection, so inspecting older work cannot replace the actively polled task or alter its connection/draft. Session task-list actions use this same historical review. Scoped component keys and effect cleanup reject late responses after project/chat switches.

History uses existing authenticated task/proposal/run/delivery GET routes. Native transport adds only GET `/v1/coding-runs/{run}`; query variants and workflow advance/cancel POST routes remain denied. The host already checks ownership and project scope. Run decoding binds exact project/run identity, bounds steps/results and preserves recorded result versus expectation-met. An expected baseline failure is not relabelled as a failed workflow. Missing steps stay Not recorded. Delivery catalogue/run bindings are checked independently; unavailable data is not interpreted as zero deliveries or successful source application.

`Review` has an explicit read-only presentation mode used in history, including for a task that is still waiting for review. Acceptance stays available only through the existing current workspace workflow. Historical source delivery renders receipts, with no preview/confirm/withdraw controls. The task view fetches records when opened, not an immutable snapshot of the original chat observation and not an automatically polled stream. It preserves the saved message verbatim. Exact instruction text depends on the currently bounded session task catalogue; older tasks may lack it in the view. Raw test logs/artifact retrieval, per-case coverage and immutable proposal-iteration timelines remain future work. No server/schema/dependency changes or model calls are introduced.

## Shared task-evidence reader and result projection — 2026-10-26
`TaskEvidenceClient` accepts a GET-only transport. It verifies task/project/chat scope, reads independent proposal/run/delivery facets concurrently, then rechecks task identity, connection, state, phase, proposal/run IDs, control and counters. Changed snapshots are discarded. Expected-current-task bindings reject stale current-result loads. Proposal content must decode successfully and link to the exact task run when a run exists; run/project and delivery/task/run identities are independently checked, including unique delivery IDs. Missing, pending, unavailable and available facets remain distinct. This checks consistency across bounded reads; it does not claim one database-transaction-wide snapshot. Receipts can progress after the read and are refreshed explicitly.

`outcomeFacts` confirms protected execution only when the workflow is ready_for_review, every recorded step expectation is met, no step is missing and the final test execution succeeded with a success expectation. A valid failed baseline is retained, not treated as overall failure. Delivery success is counted only from succeeded receipts; other receipt states are kept separate. No case counts, coverage, vulnerabilities, private reasoning or source-application status are inferred from model text or the completed task enum alone.

`useTaskEvidence` provides request-generation and scope-key guards, manual refresh and stale-response cleanup. `TaskResult` attaches fetched results to the selected terminal task in the conversation; `HistoricalTask` shares the same reader and `OutcomeSummary`, avoiding parallel implementations of the evidence rules. Historical refresh handles pending generation without pretending it has content. Result navigation selects the proper historical section without changing current work. Asynchronous result layout follows the latest view only when the reader was already at the bottom; older reading positions and search windows remain separate. No API/schema, provider capability, canonical history write or dependency is added.

## Persisted model diagnostics

PostgreSQL migration 0005 adds model_probe_observations with observation_id, owner_actor, model_id, plan_sha256, probe_index, probe_kind, state, elapsed_client_ms, provider_request_attempted, error_code, token_usage and started_at/observed_at/imported_at. model_id references provider_models. Owner/plan/index is unique and imports are immutable and idempotent. Migration 0006 widens the storage index bound to 0–63 without changing any approved execution budget or previously applied checksum.

Host-only tools/import_model_probes.py validates a completed bounded plan/report and writes atomically; it makes no provider call and resolves no provider key. Raw responses, source, secrets and screenshots are not stored. The model catalogue reads the latest observation per owner/model through a lateral query and exposes only a safe summary. Successful samples up to seven days old may be sorted by client elapsed; failed/stale samples are excluded from that ranking. Canonical SQLite chat, task and policy storage remains unchanged.

## Automatic conversation paging and local navigation — 2026-10-26

ConversationHistory continues to consume the canonical bounded message-page endpoint and existing cursor/generation validation. Older requests return a Promise so a component-owned lock spans the request. The first visible record identity and relative offset anchor prepends; overflow-anchor is disabled to avoid applying both browser and application compensation. Project/session keys reset ephemeral loading, preview and reading state; useWorkbench rejects stale cross-project responses. No history database migration or new authority/API route is introduced.

ConversationRail uses bounded plain-text excerpts from currently loaded user messages. It performs no inference, remote fetch or persistence. Search remains the way to locate unloaded history directly. Transcript groups adjacent tool records for display while retaining every canonical message ID, original content and scoped historical-task reader. Grouping changes no stored facts, task state, source approval or execution budget. Full-history turn indexing and virtualized rendering are not yet implemented.

## Model preference and execution setup separation — 2026-10-27

ModelPicker stores a project/chat-local non-authoritative model preference independently of useWorkbench's canonical connection choice. New approvals explicitly update the preference; ordinary transient connection props cannot overwrite a saved preference during chat switching. App only invokes send for the exact selected eligible connection. Without one, it prepares model metadata and opens OwnerSetup, preserving the draft and requiring the existing reviewed source/test/budget confirmation. A second explicit submit starts the authorized task.

modelPreparation reuses ModelBindingClient, OwnerSetupClient, protected-key status and the existing shared binding-intent journal/Web Lock. Reuse only a current registered runtime alias. Otherwise select the primary protected slot, persist the exact request before registration and verify returned provider/model identity before clearing it. Interrupted requests retain identity; a different pending model requires reconciliation. No new endpoint, schema, secret projection or execution loop. Replaced the unused ModelOptions renderer rather than retaining parallel picker implementations.

## Compact chat evidence projection — 2026-10-27

chatOutcome reuses outcomeFacts and validated TaskEvidence to produce a bounded 360-character summary excerpt, file count and separate check/application display labels. It performs no inference or mutation. Tests-passed styling requires the existing coherent final protected-test proof. Application success requires an available succeeded receipt bound to the same run; unavailable evidence remains explicitly unavailable. Full original summaries and records remain in OutcomeSummary / HistoricalTask.

TaskResult now consumes this compact projection. Terminal result visibility suppresses the duplicate current-status block. Transcript collapses every adjacent tool group while preserving message IDs, focused search expansion and scoped task links. Conversation scrollbar chrome is hidden; all existing scroll/cursor/anchor logic remains active. No API, schema, canonical record, execution approval, provider grant or source-delivery path changes.

## Review layout architecture — 2026-10-27

InspectorPane owns bounded local width and pointer/keyboard resize interaction. Review owns validated local diff preferences and file filtering. HistoricalTask reuses the already verified proposal in its scoped TaskEvidence bundle rather than making a second independent proposal request. Live Review retains its existing proposal decoder and explicit acceptance flow. No source, model budget or execution authority comes from these local preferences.

ConversationHistory observes viewport resizing and retains the first visible canonical message offset, or follows latest when already near the bottom. Existing prepend/search/session-generation protections remain in place. No route, schema, canonical history, report or task-state changes.

## Local code highlighting and review navigation — 2026-10-27

Review offers previous/next filtered-file controls with Alt+Up/Down shortcuts, preserves focus while replacing a file view, and always displays the full relative path. File filtering remains presentation-only; approval still covers the exact entire proposal. FileDiff offers previous/next rendered change-region controls and Alt+Left/Right within the focused code region. Region counts describe displayed edit regions, not tasks, test cases or all off-budget changes. Split navigation targets real grid cells rather than display-contents wrappers.

useCodeHighlight creates a module worker for the selected file, leaving the initial plain-text review immediately usable. syntaxEngine uses Lowlight 3.3.0 and the matching Highlight.js 11.11.2 core/grammars. Register 15 explicit grammars; choose by extension rather than language guessing. Tokenize before and after independently so multiline comment/string state stays correct. Limit each source to100,000 characters, fewer than4,000 newline separators,40,000 visited/emitted token segments and64 nesting levels. Terminate after1,500ms, on scope changes or unmount. Unknown/over-budget/failed/timed-out inputs remain plain text. No HTML serialization, innerHTML, remote code service, execution or source mutation. SyntaxText verifies reconstructed token text equals the displayed source before rendering React spans. Full-file token rendering retains original CRLF, Unicode and final newline; line views remove only their existing display newline.

Only the separate bundled worker contains grammar code (about85KB uncompressed). Existing native CSP is unchanged; workers must load from the application origin. New code dependency notices are bundled and readable in Settings. No API, schema, history or execution-approval changes.

## NVIDIA provider setup — 2026-10-27

Reuse the existing provider/credential/model/binding tables; no migration or new table. NVIDIA uses the OpenAI-compatible adapter identity at the fixed official `https://integrate.api.nvidia.com/v1` endpoint. Host-only import supports `nvidia_key` from the ignored Skyra Code `.env`, maps it to `NVIDIA_API_KEY_1`, encrypts the owner/provider/slot-bound envelope with Windows DPAPI and verifies a round trip. No plaintext read/upload renderer route. Import and model-discovery CLI commands accept an explicit provider filter. Public projections expose status only.

Model discovery makes one bounded no-redirect authenticated GET and retains only six live-listed coding candidates. Do not turn embedding, moderation or arbitrary model IDs into coding options. No guessed token limits, free tier, latency or reasoning metadata. NVIDIA permits unknown advertised output limit during exact binding, while preserving the application maximum of8192; other providers retain their existing required-limit guard. Unknown values remain Unknown in the catalogue. Model bindings remain immutable owner/project/credential-revision pins; setup is not execution/source/spending permission.

The local `create_online_provider` factory delegates existing Gemini/Groq to their shared implementation and NVIDIA to a single-attempt fixed-endpoint text adapter. It disables redirects/proxies, bounds response bytes, validates final completion status, supplies the host schema in the prompt and returns final content/allowed usage only. Private reasoning fields are excluded. Existing runtime JSON and patch validation still applies. No automatic fallback/retry/key rotation or native provider tool execution.

## Model dropdown visibility — 2026-10-27

ModelVisibility renders every saved coding model with a provider-grouped checkbox, search and explicit full-list Show all / Hide all actions. Existing runtime models that cannot be uniquely mapped to catalogue entries get separate legacy entries. Default visibility is checked; the local override record `skyra.code.model-visibility.v1` is bounded/versioned and keyed by immutable model UUID, with legacy code keys only for non-catalogue connections. It stores booleans only, no credentials. Same-window custom events and cross-window storage events update open pickers immediately. Storage read/validation failures preserve the original record, hide choices and offer explicit recovery. Read the latest storage snapshot before merging changes; this is a device preference, not account-synced configuration.

ModelPicker resolves catalogue runtime aliases through exact project ModelBinding metadata before applying visibility, preventing cross-provider identity confusion. Catalogue entries now include untested/failed candidates at the owner's choice; fresh successful observations still rank first. Unmeasured models never become an automatic initial default: prefer the existing approved connection or a response-checked choice. Once initialized, preserve the displayed choice as a local preference. If hidden, selected projection becomes null and send is disabled; never silently switch providers. Rechecking can restore that saved choice. Duplicate provider model codes are deduplicated by model identity rather than shared code. Visibility changes issue no API write, inference, permission or revocation command and affect no running task.

## Settings navigation layout — 2026-10-27

Settings accepts explicit appearance/models/providers/project slots and supplies the About page. Five stable keyed tab panels remain mounted, with native hidden semantics for inactive panels, so category switching preserves form state and request reconciliation. A fixed header and sidebar surround a single bounded content scroller. Navigation has roving tab focus and Up/Down/Home/End behavior; existing Modal remains responsible for focus trapping, Escape and launcher restoration. settings.css is scoped to preferences-dialog; approval, file-review and other dialogs retain their existing geometry. Provider metadata form uses a disclosure, with edit/pending state keeping it open. No API/schema/credential or permission changes.

### Native evaluation context / failure presentation — 2026-10-27

The NVIDIA adapter currently serializes two messages per request (system instructions/schema, then a single JSON selected-source/goal/diagnostic context). It is a bounded proposal interface, not an automatically replayed conversational message history. Canonical SQLite chat records, proposal summaries/responses, execution evidence and delivery receipts remain separate. The latest result is projected from those records; a follow-up does not automatically include previous chat or proposal findings. This must be addressed through reviewed context assembly and durable per-turn assistant summaries rather than unbounded transcript export. Model responses are non-streaming; event intervals cannot measure TTFT.

Client failure presentation allowlists known host failure codes after proposal/project/hash validation. Raw provider exceptions and unknown error strings are never displayed. A proposal summary is explicitly labelled as recorded model output, separate from verified checks and source-delivery evidence. Native execution still runs with the current Windows account, not an OS sandbox. The real legacy workbench used Node tests for this evaluation; strict TypeScript was checked independently because its newer selected-TypeScript preset is not currently configured there.

### Earlier task result projection and bounded history reads — 2026-10-27

`Transcript` associates tool activity references with their last loaded occurrence, excludes the selected current task, and mounts `SavedTaskResult` below the associated activity turn. It shares the result view with the current-task component rather than creating a second interpretation of checks/application. Source-of-truth records remain canonical task/proposal/run/delivery stores; rendering never appends assistant messages, admits tasks or calls model providers.

Saved results read only when near the scroll viewport. `EvidenceReadQueue` limits historical evidence bundles to two active and64 queued, with FIFO dispatch and explicit cancellation of unstarted work. Foreground task details/current task controls do not queue behind historical reads. Generation guards discard obsolete active replies after project/session changes. Queue cancellation does not assert that an already-started HTTP/IPC request stopped. Evidence remains subject to the existing project/session and proposal/run/delivery coherence checks.

Read-only historical projections display terminal status and retain existing exact file/check/application inspection. Message anchoring handles their asynchronous height changes. Full DOM virtualization, canonical assistant-turn records, automatic context assembly and a direct feedback/revision workflow are not implied by this presentation layer.

### Proposal correction contract — 2026-10-27

GET `/v1/coding-tasks/{id}/revision` returns controller-scoped eligibility, a non-secret reason, remaining original task calls/cycles and immutable attempt references. POST accepts only project/session/proposal IDs, context/response SHA-256, bounded feedback and explicit model-call consent. It delegates to canonical revision handling inside one transaction with idempotent feedback/receipt records. A prior accepted feedback identity may be recovered without creating a new cycle; any different payload for the same rejected proposal conflicts. New corrections require the original connection/policy to remain active and original runtime/skill/source bindings to remain fresh.

The client freezes uncertain intent by exact payload and preserves it across review-panel changes. It never auto-retries inference. The desktop's earlier-proposal viewer reads exact stored proposals and exposes no acceptance/delivery authority. Model calls remain in the existing background engine and its originally reserved task budget; this API queues work rather than making an HTTP provider call itself. Owner setup's explicit per-task allowance controls both max_calls and max_cycles. No schema migration or new provider/key storage was added.

### Optional historical scope startup failures

The local workbench validates every optional scope before registration. Dependency/key/grant/snapshot validation failures register neither provider nor worker and produce fixed, sanitized startup diagnostics; valid base/prepared scopes and read-only history may still start. Outer registry path/project/alias validation remains strict. This does not refresh dependency approvals or permit execution through failed scopes. Global host execution disablement also makes new proposal revisions ineligible, independently of an existing connection's budget.

### Folder-to-chat setup — 2026-10-28

The desktop native command opens an owner-bound Windows IFileOpenDialog on a dedicated STA thread. Its capability is restricted to the main window. Folder selection returns a local directory only; it does not grant source, shell or machine control. Manual absolute-path entry remains available.

An explicit `open_chat` registration request creates the folder bookmark and conversation atomically. A request-scoped durable event binds retries to the same conversation; separate reviewed open requests create separate chats. Existing project policies are preserved in previews and registration. No schema migration or additional table is required.

After registration, the desktop selects the returned conversation directly. Folder validation and fingerprint binding run internally on the Open action. The discarded setup guide and its status requests are removed; existing source/runtime/model APIs remain available under advanced Settings. Automatic project discovery and task-aware execution provisioning are still pending, so opening a folder is not advertised as a complete execution setup.

### Normal project chat — 2026-10-28

Skyra Code now uses the existing ConversationRuntime/model_turns/messages path for normal chat. ProjectConversation supplies a scoped context loader, Skyra Code instructions and a24KB encoded context ceiling. The desktop uses existing create/get/generate model-turn endpoints; no new API or database table was introduced. Model binding uses the existing PostgreSQL catalogue and protected key vault and no longer queries coding-setup options. Chat providers can register without a repair runtime. BoundProvider rechecks owner/project, enabled binding and credential revision before dispatch. Legacy runner aliases are not admitted as chat providers.

The context loader verifies the registered folder identity and enumerates at most150 regular file names across at most100 directories. It skips hidden/private/generated directories, sensitive file types and credential-like names, rejects links/reparse points, and reads at most six32KB package.json files. Only allowlisted dependency names and script names are retained; script bodies, arbitrary manifest values, source bodies and absolute folder paths are not added to model context. Metadata is pruned to an8.5KB budget before history assembly. It is NOT a complete source-file audit.

ConversationRuntime retains bounded recent history, atomic user/assistant messages, immutable context, instruction/schema identity checks and one dispatch per saved turn. The desktop saves the exact request and returned turn identity, uses Web Locks for same-chat sends, recovers terminal responses through GET after reload and clears only a matching draft fingerprint. It never automatically reruns an uncertain model call. Advanced runner setup is still required for the legacy Build path; automatic planning-to-file-writing/execution tools remain pending.


## File ingestion and multimodal evidence - target design, 2026-10-28

Use one typed FileReader interface for scoped project paths and owned chat attachment IDs. A resolver verifies ownership/path identity and safe bytes; a dispatcher detects actual type and chooses an implemented reader. Readers produce bounded text/evidence/artifact references with original content hash, extractor version and page/line/sheet/slide/timestamp locations. OCR, document extraction and vision inference are distinct capabilities. An attachable skill guides when/how to use a reader; it cannot implement parsing, grant permissions or make a text-only model multimodal.

Proposed local storage root: %LOCALAPPDATA%/SkyraTech/CodingAgent/Workbench/attachments/<project-id>/<conversation-id>/<attachment-id>/, with separately managed derived/cache artifacts. This layout is planned, not an existing feature. Use opaque internal filenames; sanitize original display names; verify bytes/hash on access. Keep originals out of project Git trees and operational logs. Canonical metadata references bytes; no duplicate conversation store, no binary/base64 chat-row bodies and no premature new PostgreSQL session tables. Review encryption-at-rest and private Windows ACLs explicitly; current DPAPI key protection does not imply database/file encryption.

Long paste is handled before input maxLength truncation, persisted as full UTF-8 text and attached to the exact submission intent. A short user instruction remains in the composer; visible pending attachment distinguishes local capture from canonical admission. Reconcile by stable identity without duplicate uploads/messages, preserve newer drafts, and use explicit byte quotas. File storage avoids a textarea limit but does not remove context-window or provider-upload limits; extract/chunk/retrieve with truthful coverage.

Untrusted parsers use restricted background workers, bounded resources and no macros/scripts/embedded commands/remote resource loading. Video/frame/audio processing is incremental and cancellable, with explicit sampling and provider-disclosure limits. Independent read tools are reusable by the coding engine and Jarvis through existing authenticated contracts; a separate network service per file format is unnecessary.


## Reused integrations and concurrent execution - planned 2026-10-28

Evaluate MarkItDown/Docling for parsing and the official MCP Python SDK for protocol handling; see researched source/eligibility table in 05_PROJECT_TASKS.md. Skyra supplies policy, canonical state, evidence and UI integration. No automatic installation of remote skill scripts or server packages. Any third-party content and tool output is untrusted.

A durable background scheduler owns each run by owner/project/conversation/run ID, independently of visible chat. Global and per-provider limits use fair queues; credentials refresh once per connection. Workspace writes need conflict protection/serialization or isolated snapshots. UI projections subscribe by event cursor; disconnect does not own cancellation.

Stop persists intent against the exact run, prevents subsequent work and propagates best-effort interruption to owned local processes and remote requests. Distinguish cancel requested, cancelled and unknown external outcome. Policy is rechecked at each tool boundary; late output cannot resurrect cancelled work. Never terminate a shared MCP process merely to stop one chat's request.

Network status is per dependency, not one global online flag. Host health, DNS/TLS/proxy, authentication, quota and remote service failures remain distinct. Safe read retries are bounded with jitter; uncertain paid inference or external mutations require reconciliation or explicit recovery. Persist waiting state, original identity and event progress without logging payloads. OS sleep/PC shutdown stops local execution unless a separately deployed worker exists; resume must follow durable recovery rules.


## Shared file-skill foundation - implemented 2026-10-28

Source: packages/file-skills, installable skyra-file-skills 0.1.0. This stdlib-only package has no Jarvis, UI, database or provider dependency. Bundled file-understanding and text-code-reading SKILL.md resources carry versioned instructions and instruction hashes. LocalFiles provides bounded read-only bytes/text and literal search; FileTools dispatches files.read_text/files.search_text with strict argument keys and mandatory host authorization before and after I/O. Host identity/ownership/disclosure authority remains external.

Skyra Code project inspection now reuses the package's reader, supported text extensions, redaction and safe-name rules; it no longer maintains a second copy of those policies. Normal Chat includes the same packaged guidance. Jarvis runtime load_skills supports explicit builtin names file-understanding/text-code-reading via optional lazy import, preserving existing builtins and no implicit activation. Loading guidance does not register executable tools or grant folder access. Both applications can bind FileTools to an authorized root and independent revocable policy callbacks. Jarvis does not yet invoke these tools through its ordinary chat loop.

Current implemented operations: UTF-8/BOM UTF-16 text/code reads with real line ranges, content hashes, bounded output and literal searches. JSON/YAML/XML/CSV remain text, not semantic parsers. Files are capped at 1 MiB; public line reads are at most 200 lines with per-line truncation and explicit flags. Known-sensitive lines are withheld; this is defense in depth, not a guarantee that every possible secret is detectable. Reject invalid/protected paths, unsupported/binary text, oversized files, linked/reparse paths, hardlinks and changed identities. Path/handle checks detect common races but do not isolate a hostile concurrent OS-level actor; native account permissions still apply.

Install shared package before the coding service:
..\skyra-jarvis\venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps --no-index -e packages/file-skills
For distribution, build/install its wheel rather than copy source into Jarvis. Verified artifact: .runtime/file-skills-artifacts/skyra_file_skills-0.1.0-py3-none-any.whl. Final SHA256:233ded1b46caefcbb7397c22f47953e6755afe6dec6dc00324062664ee63dc33. Isolated Python -I -S imports tools and packaged resources directly from the wheel; no host/source imports required.

Not included: file attachments/long paste, PDF/Office/OCR/media adapters, model-directed iterative dispatch, new storage tables or external services. These remain active milestone work, not implied by skill availability.


## Bounded read-only investigation loop - implemented 2026-10-28

ProjectConversation now overrides the canonical ConversationRuntime.complete_turn hook. The default Jarvis conversation path remains one dispatch; Skyra Code normal Chat freezes a versioned four-call investigation configuration and protocol checksum inside its existing model_turns.context. No new table, API or competing turn coordinator was added. Old contexts without investigation configuration retain their original single-dispatch path, subject to existing instruction/provider freshness checks.

Each decision is a validated structured JSON action (answer/list/search/read/history), translated into host-governed tools. This uses existing text-completion adapters rather than assuming provider-native function calls. Only project-local supported text/code and read-only local Git are available; no shell command, source mutation, remote fetch or binary-document parser. Caller ownership, provider scope/revision, selected folder identity and generating state are checked between rounds and at tool boundaries.

Initial source prefetch remains discovery/progress evidence. Its excerpts are withheld from iterative model payloads so the model obtains current source through governed reads. Dialogue/objective, discovery metadata, local Git evidence and bounded tool results form the context. A round prepares no more than 24 KB of encoded user context. Each read selects at most 16 lines; larger evidence needs another range. Shared tree search bounds directories/files/bytes/time and returns partial-coverage flags. File hashes invalidate stale read/search results before reuse; changed files during final generation suppress the stale conclusion.

Before each external completion attempt, a coding.investigation_call tool-role record stores round, context bytes and SHA256. This is a reservation/preparation record, not proof of remote receipt. Successful tool results are durably appended as coding.investigation_result with operation, relative path and bounded redacted evidence before another model round. Actual reported usage is aggregated when consistently available; unknown counts are not invented. Cancellation, revocation, malformed decisions, timeout or changed identity cannot trigger a retry. Generating turns are not resumed with another provider call after uncertain dispatch.

Four is the initial per-turn call ceiling, not a claim that complex tasks finish in four calls. Repeated identical actions stop early. Budget/no-progress termination explicitly says the conclusion is unverified. Plain final replies remain adapter-compatible. Provider quality and reliable citation correctness still require live evaluation; deterministic scripted decisions verify execution boundaries only.

Desktop polls canonical messages while a response is running and presents actual model rounds, directory/search/read/history evidence as expandable conversation activity. No configuration dialogs are needed for ordinary investigation. Streaming tokens, Stop UI, independent concurrent-chat scheduling, attachment storage and PDF/Office/media readers remain separate pending work.

Updated shared wheel SHA256:19af96f86dabee9c44cd4e28bca3eb37aac4888f973ab4544ac1e4e82646fe84. This supersedes the earlier checkpoint artifact hash for the same unpublished development version.


## Conversation-owned text attachments - implemented 2026-10-28

SQLite schema 21 adds exactly one table, chat_attachments, alongside canonical conversations/model_turns. Columns: attachment_id TEXT primary key; conversation_id TEXT foreign key; original_name TEXT; size_bytes INTEGER 1..1048576; sha256 TEXT length 64; received_bytes INTEGER bounded by size; state uploading/ready/failed/removed; request_id TEXT; created_at REAL. Unique conversation/request key and conversation/created index. Ownership/project identity are derived from conversations rather than duplicated. Existing chat IDs, message contents, provider PostgreSQL tables and earlier migration history remain unchanged.

Original bytes live outside source repositories under <core database directory>/attachments/<project-id>/<conversation-id>/<attachment-id>.txt. Internal filenames are opaque, never original user path input. Uploads are local only; metadata/byte storage does not perform inference. Up to five new attachments per submission, 1 MiB each and 64 MiB retained allocation per conversation. Formats are current text/code types only, UTF-8 or BOM UTF-16; unsupported extensions, known binary/document signatures and invalid/binary encodings fail verification. PDF/Office/media support is not implied.

Begin and 32 KiB chunk operations use controller authentication, conversation ownership and stable request IDs. The existing native 64 KiB JSON limit is preserved by bounded base64 chunks. Offset/data replay is idempotent; mismatched chunks fail. Files are flushed before updating received metadata; uncommitted tails are reconciled at the last committed offset. Full size/SHA256/type checks gate ready state. Read tools revalidate ready state, actual bytes and the hash frozen in the model turn.

ModelTurnInput now accepts up to five attachment_ids. ProjectConversation validates ownership/readiness and binds their ordered IDs into its immutable request digest. Metadata is frozen into context; bytes are retrieved only through model-selected read/search actions using attachment:<id>. Recent five already-referenced chat attachments remain available on follow-up; unsubmitted uploads are excluded. This is a bounded recent attachment catalogue, not full attachment search. Historical files are protected against draft removal. The default Jarvis conversation runtime rejects nonempty attachment IDs until a compatible reader runtime is explicitly supplied.

One canonical coding.attachments tool message records newly submitted file metadata, not their body. Existing investigation records identify actual attachment reads with display names. attachment.created/ready/failed/removed lifecycle events carry only opaque IDs. Local body contents, names and hashes are not added to operational logging.

Desktop capture uses IndexedDB for unsent bytes, scoped localStorage for metadata and resumable server upload. Oversized paste is intercepted before textarea truncation (8,000 code units or 12,000 UTF-8 bytes), combines selection replacement with the current draft, and becomes a full UTF-8 .txt attachment. Input clears only after durable local capture; failed capture retains the prior draft. File selection checks size before reading. Inline preview shows at most 4,000 characters with an explicit truncation label. Removal affects only unreferenced draft files; accepted-message cleanup removes only matching local payloads, preserving newer attachments/drafts.

Original files and bytes are not encrypted by this feature; protection currently relies on per-user application storage and OS access controls. DPAPI model-key protection does not imply attachment encryption. Database-only backups are insufficient once attachments exist: backup/export must include verified attachment originals. Automatic abandoned-upload garbage collection, aggregate disk-management UI, comprehensive chat export/deletion and broader format readers remain pending. Explicit draft removal is implemented; no silent age-based purge.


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


## XLSX worksheet navigation - 2026-10-28

The shared file-skills spreadsheet adapter uses the existing isolated openpyxl reader. Read/search accept an exact worksheet name and bounded A1 rectangle (500 visited cells, 200 rows and 50 columns maximum). Selecting a worksheet without a range defaults to A1:T25. A first read exposes a bounded worksheet catalogue; later calls select evidence explicitly. Missing worksheets produce no fallback evidence. Formula text is preserved without evaluation; hidden worksheet state remains explicit. No workbook writes, refreshes or external link resolution occur.

Both project FileTools and owned attachments use the same selector and parent metadata validation. Durable investigation tool requests include canonical worksheet/range scope, so separate ranges are distinct requests and equivalent defaults cannot bypass repeated-request detection. The existing four-call/context limits remain. Whole-workbook partial coverage and selected-range completeness are separate fields. No database migration or additional dependency was introduced.


## Structured JSON evidence - 2026-10-28

The shared `skyra_file_skills.structured` adapter adds opt-in JSON Pointer selection to read/search. Existing text reads remain unchanged when no selector is supplied. FileTools uses identity-checked source bytes and its existing pre/post authorization; AttachmentStore uses the owned, hash-checked original bytes. Both paths call the same parser and evidence formatter. No expressions, shell, external references, file writes or dependency/table additions.

Limits: 1 MiB input, depth 64, 20,000 parsed nodes, 500 emitted leaf/empty-container units, pointer length 256, 16 read units. Duplicate object keys, non-finite numbers and malformed JSON fail safely. Exact object names and canonical array indexes use JSON Pointer escapes (~0/~1). Missing selection produces no fallback. Sensitive keys redact their full subtrees, including direct descendant requests; the existing value/URL redaction also applies. These are bounded redaction rules, not a guarantee that all customer data is detected.

Citations use pointer locators and extraction-local offsets rather than source lines. Global partial status, selected-subtree completeness and found/protected state are separate. JSON selection is included in durable tool events and repeated-request identity; it cannot be combined with worksheet/PDF scope. YAML/XML/CSV remain bounded text evidence pending individual structured readers.


## Structured CSV record evidence - 2026-10-28

Shared `skyra_file_skills.csv_reader` uses the standard CSV parser for opt-in record/column selections. FileTools and AttachmentStore both invoke it on authorized identity/hash-checked original bytes. Default text behavior is preserved without csv_selection. No shell, network, formula calculation, new dependency or database migration.

Selection is normalized before tool dispatch and durable persistence: start_record=1, max_records=10, columns=null (first at most 25 columns using header/first-row width), delimiter=comma, has_header=true. Columns are unique numeric indexes sorted canonically, retaining identity when headers duplicate. Headerless input and other supported delimiters must be explicit. Quoted multiline cells remain one data record, with original source line spans. Missing cells and empty values differ. Sensitive headers redact corresponding values before search or disclosure; existing value redaction also applies. Headerless/unknown sensitive data is not automatically classified.

Input is bounded to 1 MiB; selected windows to 20 records and 25 columns (500 cells); indexes to 100 columns and 10,000 records; parsing to 100,000 visited data cells; cells/header fields to 32,768 characters. Malformed/oversized fields fail safely. Record scanning may inspect one lookahead record to establish next_record, but it returns no lookahead values. Global coverage stays partial, with separate selected-window completeness. The bounded policy does not claim the complete file was validated. YAML/XML and named Excel-table navigation remain pending.


## Structured XML subtree evidence - 2026-10-28

Shared `xml_reader.py` uses the existing pinned defusedxml dependency. An opt-in xml_path is a list of 1-based element-child positions (empty list selects root), never an executable XPath expression. Names retain namespace-qualified tags; direct-child discovery returns at most 20 exact paths. Mixed text/children/tails remain in document order; child-only selection excludes its tail because that belongs to its parent. Comments and processing instructions are omitted.

Input is limited to 1 MiB, depth 64, 20,000 elements, 100 attributes per element, 32 path segments and 500 emitted units; values/locators are redacted and bounded. DTDs, entities and external entities are explicitly forbidden. XInclude/schema references are inert data, never resolved. Exact missing paths do not fall back. Sensitive local tag/attribute names and name/key/id attributes identifying sensitive fields protect entire descendant subtrees, including direct child selection. Existing content redaction also applies; it is not a classifier for all customer data.

Project and attachment paths use the same reader behind existing authority/hash checks. Normalized xml_path participates in persisted tool evidence and repeated-request identity. Whole-file partial coverage, missing/protected selection and subtree completeness remain separate. No new dependency or database table. YAML structured reading remains pending.


## YAML and named-table navigation - 2026-10-28

The shared YAML adapter uses pinned PyYAML 6.0.3, already present in the host and development scanners; the package now declares it as a runtime dependency and the isolated reader receives its local wheel. It parses events before composing nodes, rejects aliases/anchors/merge keys/custom or binary tags, bounds depth to 64, nodes to 20,000, documents to 20 and original bytes to 1 MiB. It never invokes YAML object constructors. Mapping keys must be unique strings; scalar spelling and resolved tags are retained without constructing dates/numbers/objects. This intentionally excludes some valid YAML features.

yaml_selection defaults to document 1 and empty path. Document indexes are 1-based; path segments are exact string keys or zero-based integer sequence indexes, with at most 32 segments. Missing documents/paths never fall back; sensitive keys protect descendant values. Source line marks supplement extraction-local offsets; synthesized redacted units may have no source line.

Structured source/attachment dispatch is consolidated in selection_tools.py, with a fixed adapter registry and mutually exclusive format selectors. Storage and authority remain in their original layers. Existing unselected text reads are unchanged.

XLSX table_catalogue.py resolves actual workbook/worksheet/table relationships using defusedxml within validated ZIP bounds. Workbook metadata adds tables (at most 20 name/sheet_name/range records) and tables_truncated. Parent-side metadata validation checks shape, identity and Excel reference bounds. Orphan definitions are not treated as worksheet tables. Discovery identifies declared ranges; the existing cell reader obtains actual values in bounded slices. A full-table reference may exceed 500 cells as metadata, but extraction limits are never relaxed. No table execution, totals calculation or independent proof of cell values from metadata.


## Attachment and submission reliability - 2026-10-28

chatJournal.ts validates and compare-and-saves the existing request journal before admission. It binds provider/content/attachments/request ID, rejects malformed or oversized saved requests without dispatch, and preserves concurrent-window edits. The matching submitted draft is cleared only after the local journal is saved. A pending user message appears in history until canonical admission is observed. Recovery uses the original request ID; explicit retry preserves a newer draft and cannot silently substitute model/content/attachments. Existing canonical SQLite messages/model turns remain the authority; the pending display is not a second server history.

AttachmentInput shares capture/upload across file selection, multi-file batches, composer drop and clipboard files. Batch limits are checked first; originals persist in IndexedDB before upload. Failed batches retain the attempted file and explicitly report remaining files were not added. Image previews verify stored-byte hashes and PNG/JPEG signature/dimensions before Blob creation; maximum 1 MiB, four megapixels and 8192 per dimension. Animated PNG is rejected. Blob URLs are revoked on close/replacement/removal/unmount, and stale async preview results are discarded. CSP adds only blob: to img-src; scripts/network/frame permissions are not widened.

The inline ChatFiles catalogue fetches bounded conversation-owned metadata on explicit opening. Filename filtering applies only to loaded pages and is labelled accordingly. Download reads at most 32 KiB per authenticated request, verifies identity/offset/progress/hash and emits a local octet-stream download only after full-byte SHA-256 verification. No arbitrary export filesystem path or model context is created. Unused files can be removed after inline confirmation; the existing store blocks removal of referenced originals.

Retention/protection design: referenced originals remain while canonical history depends on them; no automatic purge or deletion of historical evidence. Unused-file removal clears matching local selection/cache after server acknowledgement. Existing removed rows permit idempotent retry if physical unlink fails. A complete orphan scanner and explicit historical-retention/export/delete policy remain pending. Originals, IndexedDB payloads, journals and drafts are not encrypted by this change; Windows profile/ACL boundaries and hashes provide access/integrity boundaries, not encryption. Provider keys remain separately DPAPI-protected. At-rest encryption requires versioned format/migration, backup/recovery and portability decisions before changing existing originals; do not silently rewrite live files.

## Concurrent ordinary chat - 2026-10-29

The coding service now owns accepted-turn execution in chat_dispatch.py. A fixed two-worker ThreadPoolExecutor and bounded global/per-actor outstanding counts schedule canonical planned turns; duplicate starts are idempotent. Each worker opens its own Core connection, checks the turn is still planned, and calls the existing ProjectConversation.generate path. The worker never creates a second history store. Unexpected dispatch failures leave a safe failed canonical state. Shutdown marks queued items interrupted, but cannot revoke an already issued remote provider request.

The native desktop bridge exposes only fixed start/status/stop routes for ordinary chat, with owner scoping in the controller. useWorkbench keeps independent per-project/chat work entries. Switching views or reloading does not own the worker lifetime; status reconciliation observes the canonical turn. A selected Stop marks only that turn interrupted and late provider output cannot append an assistant reply. A generating row from a previous host is explicitly unobserved and never automatically replayed. ConnectionStatus checks protected local health and device offline state independently; neither is a provider connectivity probe. Local browser journals remain a recovery aid rather than execution authority.

## Safe response failures and offscreen recovery - 2026-10-29

Dispatch status optionally includes failure only for a failed turn. The server exposes a fixed allowlist of canonical failure codes and replaces unknown stored errors with generation_failed; raw provider messages never enter this projection. The desktop validates the same finite codes and presents actionable connection, timeout, access, rate/quota, context-budget and unusable-output messages. HTTP 429 does not prove whether a provider rejected rate or billing quota. No automatic retry or provider fallback is added.

When a chat fails or is interrupted while offscreen, its saved request journal remains until that chat is opened and reconciled. The worker is terminal and releases its UI work entry; the retained journal preserves the explanation without sending again. Completed offscreen chats can finish cleanup immediately. Canonical messages/turns remain authoritative. A generating turn not observed by the current host is still never automatically replayed.

## Reviewed stale-upload cleanup - 2026-10-29

attachment_cleanup.py is the owned cleanup boundary over AttachmentStore. It offers a bounded preview and exact-review application; no timer or automatic purge runs. Only uploading/failed/removed metadata older than seven days is eligible, and existing payload modification time must also be older than the cutoff. Ready uploads and all canonical model-turn attachment references are excluded. Preview scans at most 200 rows and exposes at most 20 candidates per cursor page; it returns filenames, states, byte counts and a SHA-256 review fingerprint, never filesystem paths or file contents.

Confirmation rechecks ownership, age, state, history references and regular unlinked file identity/content under the database transaction. A changed review fails before tombstones are written. The tombstones commit before physical unlink, preventing resumed uploads from accepting chunks during deletion. Payload identity/hash is rechecked before unlink. Locked or changed files are reported as pending and can be explicitly reviewed again. Canonical metadata remains for idempotent removal/audit; no rows or saved history are deleted. Untracked filesystem orphans, complete historical retention/deletion and encrypted originals remain separate work.

The inline Chat files panel adds Review old uploads, a filename review, Keep uploads and exact confirmation. The application uses two fixed authenticated POST routes through native transport. Local selected-file cache cleanup follows the confirmed server receipt. A failed/uncertain response is never automatically retried as a new cleanup.

## Durable response outcomes and uncertain host recovery - 2026-10-29

chat_dispatch.responses provides a bounded read projection over existing model_turns for selected owned user-message IDs. No new records or duplicate assistant/tool messages are created. Failed/interrupted outcomes render as flat transcript text after the request's recorded activity and survive journal cleanup, chat switching and reload. responseHistory.ts validates project/chat/message/turn identity, state and allowlisted failure codes. useResponseHistory.ts batches at most 60 IDs, retains immutable terminal results only within the mounted transcript, and refetches nonterminal observations when messages refresh. Scope changes discard stale responses.

A generating turn with no job known to the current dispatcher is unobserved. Even without a local browser journal, the transcript shows Response needs attention and a scoped Stop this response action. It never dispatches/replays the request. Stop uses the same authenticated exact-turn endpoint; the returned state is reread and remains visible after reload. A remote provider call may still be in flight, and late output remains subject to canonical interrupted-state protection. Planned turns without a journal and automatic resume/leases are still separate unfinished recovery work. The canonical create guard rejects another turn while a prior planned/generating turn remains unresolved.

## Document Agent architecture - 2026-10-29

Keep the shared wheel importable independently of Jarvis/Skyra Code. New document_agent/ owns validated operations/capability routing and an isolated worker; formats/word/ owns OOXML-specific inspect/create/edit/Markdown behavior. Add future formats only when implemented; no empty microservice scaffolds. Existing read-only file tools retain their public behavior. Host adapters supply authorized input bytes and enforce output publication; the engine never accepts an arbitrary model-selected local path.

The first structured inspection schema records schema/engine versions, source SHA-256 and type, declared paragraph/run/style properties, section geometry and table structure, plus explicit coverage/warnings. Raw theme/font references and unresolved inheritance/rendering are distinct from verified appearance. A bounded specification controls new documents; edits require an expected original hash and target text hash. Original bytes are never replaced by this engine. Markdown and JSON are derived representations with source provenance, not lossless document replacements.

The isolated worker applies existing CPU/memory limits and host deadlines; no cloud client, model key, shell, executable plugin or arbitrary import is supplied in a request. MCP is a thin optional adapter to registered operations after authority/artifact contracts are verified. Plan tool names documents.capabilities/inspect/read/create/edit/convert/render/verify and jobs.status/cancel, advertising only implemented capabilities. Local stdio is the initial target; authenticated remote transport is a later deployment decision. Reuse official MCP SDKs; do not hand-roll protocol/security.

MarkItDown remains an optional evaluated Markdown conversion backend. It does not replace ownership, exact format editing, style evidence or render verification. A conversion route must name its engine and quality limits; unsupported routes return an explicit unavailable result. At DA1, no LibreOffice executable was detected; the later DA2 checkpoint below records verified private renderer provisioning.

### Required format coverage matrix

| Engine | Inspection/reference requirements | Authoring/conversion requirements | Current state |
| --- | --- | --- | --- |
| Word | Body/runs/styles, effective inheritance/theme resolution, lists/numbering, table merges/borders/shading, sections, headers/footers, images/placement, links, fields, notes, comments/revisions and rendered pages | Versioned brand/templates; safe scoped edits; preserve unrelated constructs; DOCX/Markdown/JSON/PDF routes with explicit loss reports | DA1 implements bounded declared metadata/basic content and supported plain-paragraph edits; full cascade/complex constructs and visual output pending |
| Spreadsheet | Values and native data types, formulas vs calculated values, number/date formats, fonts/fills/borders/alignment, conditional formats, merged cells, named tables/ranges, charts/images, sheets/print settings and external-reference disclosure | Scoped cell/range/style changes; branded workbook generation; controlled calculation engine; CSV/PDF/Markdown/JSON exports with type/fidelity warnings | Existing bounded read tools available; authoring agent pending |
| PDF | Physical pages, text spans/coordinates/fonts/colors, vector/raster content, OCR uncertainty, tables, bookmarks/annotations/metadata, encryption/active-content handling and page previews | Styled generation, annotation and approved merge/split/redaction workflows; verify actual visual redaction; editable reconstruction explicitly lossy | Existing bounded text/OCR readers available; full PDF agent pending |
| Presentation | Slide/master/layout/theme hierarchy, text/runs, tables/charts, shapes/groups, notes, images/media and animation/timing disclosure | Template-driven creation, exact slide/shape edits, PPTX/PDF/image exports and rendered slide QA | Existing basic text reader available; authoring agent pending |
| Image | Dimensions/pixels, safe metadata, OCR and separately authorized visual understanding | Provider-specific generation/edit, mask/size options, provenance, stored assets and image verification | Existing local OCR available; semantic/generation agent pending |
| Audio/video | Container/stream metadata, bounded transcription, timecodes/frame sampling, scene/audio analysis and coverage | Provider-specific generation/edit jobs, captions/audio/format exports, progress/cancel/cost records and verification | Agent pending; no implicit provider/media support |

MCP clients will pass scoped artifact handles and validated operations, not unrestricted local paths or API keys. Resources will expose permitted reference/preview handles; tools will create explicit jobs only for supported operations. Paid/media calls need request idempotency, provider job identity, scoped consent and truthful cancellation/usage records. A skill guides selection and verification; the shared engine executes the deterministic operations; MCP is the transport adapter. Unsupported format/operation pairs remain unavailable rather than routed through an unverified fallback.


### DA2 native Word renderer - 2026-10-29

The shared document engine now has an opt-in Windows LibreOfficeRenderer adapter. Trusted host configuration supplies an absolute approved executable and isolated Python interpreter; document requests cannot select commands or paths. document_agent/rendering.py owns admission, stable request identity, a parent-owned temporary job, fixed worker invocation and strict result decoding. render_worker.py owns package preflight, a fresh Office profile, fixed PDF export, independent PDF checks and PDFium PNG previews. Existing Word parsing/authoring and read-only chat tools retain their separate responsibilities. No always-running format service or new database table was added.

Native rendering uses a separate 1 GiB job/process memory profile, 30 CPU seconds per process and a 60-second parent wall deadline; ordinary document extraction retains 512 MiB/10 CPU seconds and 20-second wall deadline. PDF export is limited to 40 pages and 8 MB. PNG previews cover the first ten pages at 110 DPI, at most 4 million pixels and 3 MB per page, with 20 MB aggregate artifact bytes. Coverage explicitly reports total pages, exact preview pages, completeness and visual_verified=false. PDF font evidence is bounded to page resource dictionaries; nested form fonts and substitution remain unresolved.

The internal test renderer is a private administrative extraction of the official signed LibreOffice 26.8.1 Windows x64 MSI under ignored .runtime, not a system-wide installation. Verified MSI SHA-256: c6298b10cfa1748bcbedad94c62ce771e240e5021bfd6d7a967cd571b04b5312. Authenticode was Valid, signed by The Document Foundation. Actual version: LibreOffice 26.8.1.1 bf6ef2662401c7d6dce671ab4deb26ee0af3a7c1; soffice.com SHA-256: df5ddd2d93b29160e2ef6eee089d996db4312541d835f9b1a85d022855fb166c. This verifies the tested artifact identity, not the entire native dependency tree or release redistribution readiness. MCP, persistent artifact storage, ordinary-chat authoring and expanded templates/edits remain pending.


### DA3 scoped document artifacts - 2026-10-29

The reusable document_agent/artifacts.py now owns immutable artifact bundles under a host-configured existing private root. Hosts provide authenticated actor/project identities and an authorization callback returning the current permission revision (64 hex characters), or denial. A revision is a non-reused permission generation: change/revoke/regrant must issue a new value. The SDK does not implement login, trust client-supplied grants or own the application database. No new table or duplicate chat history was created.

Storage layout is root/project-id/actor-id/random-bundle-id, with fixed filenames: original.docx, document.json, content.md/content.json, output.docx/output.pdf and preview-001.png through preview-010.png. manifest.json is written last and the caller retains a handle containing bundle ID plus the manifest SHA-256. Manifest-only metadata reads do not assert that every payload has been read. Payload reads validate regular-file identity, single hard-link count, size and SHA-256; linked/reparse ancestors are rejected. Bundle size is capped at 24 MB/14 payloads; manifests at 32768 bytes. Failed writes can leave incomplete bundles, which are unavailable through normal handles and await a separately reviewed cleanup policy.

Read/publication authority is checked repeatedly; another owner/project cannot resolve the same handle, even when otherwise granted its own project access. Changed permission generations invalidate previous handles. validate_reuse requires exact current source/request hashes and supported engine/schema/policy, then reads and verifies every payload. It is an explicit handle validation primitive, not an automatic/global cache lookup. Existing engine request hashes bind input/options/runtime; host integration must compute current expectations rather than blindly trusting stale stored identities.

Original bytes and generated DOCX/PDF/PNG are classified separately from reference Markdown/JSON. Manifest projections omit document bodies; original-content artifacts are never implicitly model context or log payloads. Files remain plaintext under the host's private directory: OS ACL provisioning, encryption-at-rest, quotas/retention, canonical job records, bounded job scheduling/cancellation, MCP and normal-chat integrations remain pending. This SDK is not a multi-tenant storage server or hostile-local-user sandbox.


### DA3 bounded document jobs - 2026-10-29

DocumentJobs in document_agent/jobs.py now coordinates the existing DocumentAgent and DocumentArtifactStore. It owns a bounded in-process executor, actor-scoped admission, exact request idempotency, status/Stop, permission checks and late-result withholding. DocumentJobRequest validates the supported byte/spec operation and takes a detached JSON copy of mutable specifications before queuing. No model or arbitrary command is accepted. Shared format engines still own parse/create/edit/convert/render; artifact storage still owns output integrity and publication.

job_journal.py stores only versioned job metadata in a separate existing private root. It owns one OS-locked writer, bounded record discovery, strict records, atomic file replacement and file fsync. The journal and artifact roots cannot overlap. Each record has scoped identities, source/job-request hashes, actual state/execution/timestamps, a safe failure code and a completed artifact handle. Inputs, document names/text/specifications, raw exceptions and credentials are not persisted in the journal or emitted log events. This is a standalone library job ledger, not a second chat-history store or an application PostgreSQL table. Product integration must select its canonical repository/handle references; no existing database was changed.

Defaults: two worker threads, eight physically outstanding tasks, four per actor, 1000 retained journal entries. Configurable hard caps: four workers, 32 outstanding tasks and 10000 retained entries. Stopped queued items still count until the executor drains them; no Future.cancel shortcut can grow the physical queue. Request input <=1 MiB and serialized spec <=1.7 MB; underlying engine deadlines/resource limits remain unchanged. FIFO admission does not promise round-robin fairness or account billing enforcement.

Stop marks the exact job cancelled immediately and prevents late artifact-handle delivery; execution can remain queued/running until it drains. It does not claim to kill an active parser/native process. Cancellation during artifact publication can leave a private unreferenced bundle for future reviewed retention. close(wait=False) rejects admission and requests cancellation while keeping the journal lock until all work drains. A second host cannot take ownership while the old host still runs. On startup, queued/running records become interrupted/unobserved with host_interrupted; cancelled records retain cancellation and become unobserved. Inputs are not durable and no job is automatically replayed.

If a journal write fails, new work/status fails closed rather than claiming unsaved completion. A later host reconciles the last persisted nonterminal state as interrupted. Unknown/corrupt records are retained and recovery fails instead of resetting history. Optional host logging accepts only job/scope/operation/state/execution/failure metadata; callback exceptions increment diagnostics and do not change job outcomes. Local OS ACL/encryption, retention/quotas, native hardening, host repository/authentication adapters, MCP and normal-chat invocation remain release/integration work. File fsync plus atomic replacement does not claim complete power-loss directory durability.


Windows acceptance found that nested owner/project/bundle IDs can exceed the legacy 260-character path limit when the private store is inside a deep workspace. document_agent/storage_paths.py now applies extended Windows drive/UNC syntax to trusted absolute storage roots; parent traversal is rejected. Artifact and journal roots use the same normalization so non-overlap and identity checks remain valid. No IDs or filenames are truncated, no OS registry setting is changed and no ordinary project-file permission rule is weakened. Local Windows deep-path publication is regression-tested; remote UNC storage semantics are not certified by this test.


### DA3 local MCP adapter - 2026-10-29

The optional document_agent/mcp_binding.py facade binds one authenticated host-selected actor/project, current permission generation, approved immutable DOCX snapshots and operation policy to existing DocumentJobs/DocumentArtifactStore. Model arguments never supply principals, paths, roots, runtimes, API keys or binary uploads. Inputs are limited to twenty <=1 MiB byte snapshots; another owned completed DOCX job may supply the next operation's source. Bindings reject revocation/generation changes before and after result retrieval. Read-only defaults permit inspect/read; create/edit/convert/render and Stop require explicit host policy, with actual renderer availability checked.

Optional mcp_server.py uses the official mcp/mcp-types 2.3.0 low-level Server and Client protocols, not a new JSON-RPC implementation. Strict Pydantic models generate input schemas and validate the complete argument object with extra fields forbidden. Responses contain structured safe status/metadata or bounded reference text; errors are flagged tool failures with stable allowlisted codes, never raw exception values. The server supports local stdio/in-process usage only: a pre-bound principal must never be mounted on HTTP. OAuth, remote multi-user authentication and application connection UI are not implemented. The trusted host owns authentication and the job runner lifetime; disconnecting an in-memory client does not stop shared jobs. A dedicated stdio process still needs host lifecycle management to survive UI closure.

Transport dispatch retains four physical slots until thread work drains, even when an RPC waiter is cancelled. Tool argument/result JSON is capped at 65536 UTF-8 bytes; authoring spec at 32768 bytes; reference windows at 8192 Unicode characters. Original DOCX, PDF and PNG bytes are never returned by the model-facing tools. SDK stdio framing occurs before application argument caps and does not provide a reviewed hard frame-length limit; this is trusted local IPC, not a public network hardening guarantee. No new port/listener, database, chat history store or always-running service was launched.

The official SDK's documented tracing middleware was removed for this server using its pinned API; no telemetry SDK/exporter or global tracer was configured. No SDK logging convenience constructor is used. Core parsers do not import the optional MCP module. Extra mcp==2.3.0 and packages/file-skills/mcp-requirements.txt describe the separately tested Windows x64/CPython 3.13 runtime. All forty downloaded wheels were hash-matched to exact official PyPI metadata and installed with --no-index --require-hashes in .runtime/mcp-env. SDK metadata/license file identifies MIT; complete product dependency/license/native release review remains separate. Main application environments were not upgraded.

Primary references: https://py.sdk.modelcontextprotocol.io/advanced/low-level-server/ ; https://py.sdk.modelcontextprotocol.io/client/transports/ ; https://py.sdk.modelcontextprotocol.io/run/opentelemetry/ ; https://pypi.org/pypi/mcp/2.3.0/json . SDK source and actual artifact APIs were independently inspected; current main-branch docs are not a substitute for the pinned installed API.


## Document database and storage boundary - 2026-10-29

No new tables were introduced in this phase. Existing canonical Core SQLite records remain authoritative for projects (owner/mode/monotonic version), conversations (project membership), coding_workspaces (directory identity), messages (idempotent document references/status) and chat_attachments (conversation-owned source hashes/state). PostgreSQL provider/model/credential tables were not changed. Authoring specifications and binary output are not copied into chat database rows. The shared SDK keeps its bounded metadata-only private job journal and immutable artifact bundles; those are not a second chat history.

Policy revision derives from canonical owner/conversation/project/version/mode/folder identity. Persistent callback records are idempotent across restart; old policy generations do not revive after revoke/regrant. Download caching is process-local only, owner/project/job/manifest/file scoped, age/count/byte bounded and never caches authorization. Source project documents are not replaced when editing or converting.


## Turn-owned document workflow storage - 2026-10-30

No tables/migrations were added. Canonical document request messages now include the originating model turn_id when admitted by the chat tool. Dependency observations use deterministic message request IDs and waiting/ready/source_terminal/deadline phases. Dispatcher Stop locates only exact turn-linked requests; invalid/legacy non-JSON tool content is ignored safely. Existing model_turns.usage retains validated provider observations while generating or interrupted, without storing private reasoning or inventing missing token counts.

Admission rejects caller-owned open SQLite transactions so a rollback cannot leave an executed job without its canonical reference. Dependency waits also reject open transactions. Restart reconciliation compares exact existing status content through one connection, preserving full authenticated handling for missing/changed events. Interrupted decisions are not replayed and unfinished dependency plans are not silently resumed.


## Authoritative shared agent architecture - 2026-11-04 (target, not all implemented)

This target supersedes stale implementation-status statements above. Current verified functionality and remaining gates are recorded in docs/05_PROJECT_TASKS.md and docs/06_PROJECT_MEMORY.md.

Windows desktop and Jarvis client -> authenticated application API -> durable goal/task coordinator -> role-scoped agent step -> context/evidence assembler -> provider adapter -> validated tool proposal -> host policy/approval gate -> tool executor -> persisted result/checkpoint -> acceptance evaluator -> continue, repair, wait, stop or finish. Notifications and UI progress are projections of persisted state. No UI automation is needed for Jarvis delegation.

One reusable runtime owns state transitions, step/call identity, budgets, cancellation, evidence and recovery. Provider calls are replaceable adapters; online models first, local inference later behind the same capability contract. Role definitions describe responsibility and permitted tools. Review/test assignments cannot broaden the originating goal's scope. A reviewer may use another model when configured, but model diversity is not proof of independence. Protected tests, separate review evidence and reproducible commands are stronger checks.

Keep the existing Python coordinator/service and reusable file-skills package, TypeScript desktop/client and Rust native boundary. No language/framework rewrite is required for this plan. First introduce explicit ports around existing implementations; later extract remaining Jarvis runtime dependencies without copying two orchestrators. Use process/service boundaries for external integrations, native workers and independently deployable products where justified; avoid a service per prompt or skill.

Incremental feature ownership (target names, create only when the slice needs them):
- services/coding/src/skyra_coding_service/agent/: goal lifecycle, step coordinator and acceptance policy.
- role definitions: versioned declarative configurations and behaviour instructions; no duplicate execution loops.
- existing tool modules/file-skills: validated read/write/document/process/browser ports.
- existing storage/provider/policy adapters: canonical persistence, credentials, permissions and model transport.
- packages/client/: shared API clients and validated projections.
- apps/desktop/src/: conversation, project navigation, approvals, changes, execution and settings features.
- tests/: protected acceptance fixtures, recovery/failure/boundary cases and supervised evaluation harness.

Reuse canonical SQLite conversations/messages/model_turns/tasks and existing PostgreSQL provider/configuration ownership. Inventory their exact schemas before introducing any goal/step persistence. Do not add parallel session stores, bulk-migrate to PostgreSQL or invent all future tables. For an actual persistence gap: document the entity/columns/ownership/indexes/migration first, then deliver one necessary table and its complete API/UI/test slice. Use consistent existing naming and explicit cross-store reference validation; never imply a cross-database transaction.

Runtime target states: queued, inspecting, planning, awaiting_input, awaiting_approval, executing, reviewing, testing, repairing, paused, completed, failed and cancelled. These are conceptual target states, not a claim that current APIs support every value. Persist legal transitions and stable step/attempt IDs. Persist dispatch intent before side effects. Unknown remote generation or command outcomes enter reconciliation; never blindly replay writes or provider calls. Checkpointed recovery must revalidate permissions, workspace/file identities and acceptance evidence.

A lightweight host scheduler manages bounded concurrency and fair admission. Resource locks serialize conflicting writes and project commands; separate chats may execute independent work. Read-only inspection can remain concurrent. Heartbeats observe leases/liveness and stalled state without recurring inference by default. The Windows host is required for native execution; future remote worker hosting uses the same contracts with separately granted machine scope.


## Proposed goal-plan foundation - 2026-11-04 (implemented slice)

Normal project chat now accepts one bounded action=plan decision per turn. The host binds goal_id to the canonical turn and user_message_id to its original user message; the model supplies only objective, steps, acceptance checks, assumptions and questions. The canonical investigation-result record persists the proposal in existing messages; no new table/session store or execution engine. Within that turn, agent_goal preserves the structured plan across subsequent tool-result/context trimming, without duplicating its full body in the tool-result projection. Existing 24 KB context and four-call limits remain.

All steps are proposed, all criteria unverified and starts_work is false. A second plan stops rather than silently replacing the first or resetting budgets. Tool/host ownership, Stop and fresh workspace checks still apply. Final replies with plans include an explicit proposed/unverified notice. This is not cross-turn goal continuation, user approval, semantic acceptance evaluation, goal resumption or a file-change capability.


## Goal continuation and normal-chat change proposals - 2026-11-05

Admission captures up to three validated proposals from the latest 120 same-chat tool records. Only plans whose originating turn completed and whose original user-message identity matches are listed. Bounded discovery limits are explicit. Metadata binds canonical plan text and original request hashes. action=goal recalls only an exact captured reference under current actor/chat ownership, rejecting missing/changed/provenance-invalid records. It returns the proposed steps/criteria plus an original request excerpt (at most 1000 characters, explicitly truncated and bounded within 9500 encoded bytes). Persisted records are parsed only within a 16000-character limit.

Same-turn agent_goal retains recalled criteria across context trimming. A later action=plan is a NEW proposal with a host-authored continued_from link to the exact prior goal/message/hash; the old proposal is immutable. This is explicit model-selected continuation, not automatic attachment of all new prompts to the latest goal, approval, execution resumption or criterion completion. Incomplete/failed originating turns are excluded. Discovery is intentionally bounded, not full-history indexing.

code_proposal.py adds action=change for read-only exact-text replacement previews. It reuses LocalFiles path, protected-file, link, size and identity checks. A successful same-turn read with matching full-file hash must contain the proposed before text. Current source must still match and contain one unique occurrence. Supported UTF-8 LF/CRLF/BOM files retain surrounding bytes/newline style in the proposed hash; mixed endings/UTF-16, sensitive/unobserved/ambiguous content and oversized results are rejected. The result is a canonical proposal with applied=false and tests_run=false. No write, approval endpoint, process execution, new table or alternative source-delivery engine is introduced. Existing tested-snapshot delivery requirements remain intact.


## 2026-11-05 — Owner-reviewed snapshot verification

Owner-reviewed snapshot verification now reuses CodingWorkflow, Assignments and the registered FileWorker. No parallel execution engine or database table was introduced. A canonical chat proposal can be reviewed and queued as four fixed steps: baseline test, exact snapshot patch, post-change test and diff. The controller approval binds proposal, project/chat, profile/executable, policy and snapshot hashes. Run creation, assignment and approval history commit together. ReviewedFileWorker checks the durable approval, exact graph and input hashes again before each dispatch; altered inputs block before execution. Existing unrelated workflows retain their execution path.


## 2026-11-05 — Bounded failure feedback and correction proposals

Verification evidence now includes a lossy diagnostic projection built at the service boundary. Only recognized categories, selected-file-relative locations, bounded line numbers and TS/CS compiler codes are returned. Raw output stays in the existing private execution evidence; no diagnostic message, assertion value, test name or execution-copy directory is forwarded. The projection is optional for older receipts and does not change canonical run/assignment records. Subsequent turns can observe a failed run, read current original source and prepare a separate correction proposal; no automatic execution or promotion is introduced.


## 2026-11-05 — Independently verified revision snapshots

Private revision snapshots are host-derived under the existing evidence directory, keyed by project/proposal digests. The logical resource, selected files, baseline hashes and protected profile stay unchanged. Confirmation creates or validates a clean copy and reuses canonical CodingWorkflow/Assignments with a scoped FileWorker view. Dispatch reconstructs that view from durable approval metadata; it does not replace shared registrations. Old plans without snapshot_kind continue to use the registered snapshot. No new database table or execution engine was introduced.


## 2026-11-05 — Reviewed project-file delivery

ProposalDelivery wraps the existing canonical Delivery.preview/prepare/apply writer and SourceDelivery.tick queue. It does not implement another file writer or worker loop. The guarded worker reconstructs the exact run-scoped workspace for registered and private revision snapshots. A durable coding.source_delivery_approved chat receipt, canonical source task, policy grant and queue events are admitted together. The existing journal retains originals and the before/next/written progression. Filesystem effects cannot roll back with SQLite; interrupted effects require reconciliation, not automatic replay.


### Confirmed source-baseline continuation

After a successful chat-scoped source delivery, the next owner-approved task may derive a private baseline from that canonical delivery task's tested input hashes. The registered resource, file selection, protected tests and original snapshots remain unchanged. All selected project files must match the confirmed delivery; unrelated edits and uncertain/pending delivery receipts are rejected. The new approval records baseline_delivery_task_id and the baseline digest. Private manifest/baseline checks, native test approval and separate delivery approval still apply. This enables repeated supervised tasks without silently rebinding registrations or overwriting old snapshots.


## 2026-11-05 — Verified source-effect recovery

DeliveryRecovery is an observation/evidence layer over the existing source journal and canonical tested delivery plan. It reads selected source hashes, validates journal/task/manifest identity and original backup bytes, and saves a separate hashed delivery_reconciliation artifact plus coding.source_delivery_reconciled chat receipt. Original task state/evidence are unchanged. No new execution engine, source writer or database table is introduced. Recovery status includes independent recovery identity/classification/current_matches; tested_version can support confirmed-baseline continuation, baseline_version yields not_applied.


### Goal manager foundation (2026-11-05)
`goal_runs.py` derives bounded phases from canonical messages and model turns; `goal_api.py` exposes controller-only review, confirmation, intent lookup/withdrawal, status and pause/resume/stop. `local_workbench.py` installs it on the existing host. ChatDispatcher reuses its bounded executor and calls the manager after a terminal turn; no separate scheduler, database table, polling executor or source writer was added. Original request, plan record/hash, folder identity, model/generation settings and protocol are bound to approval. Queue observations use the already-authorized turn and in-memory scheduler state without opening a second SQLite writer inside approval transactions. Duplicate dispatch paths release the scheduler lock before opening Core. Goal controls remain independent of desktop view lifetime. Unobserved generation is never replayed on restart.


### Desktop goal integration (2026-11-05)
`packages/client/src/goals.ts` validates goal catalogues, review budgets, receipts and durable intents. Lazy `GoalWorkspace.tsx` composes that client with the existing authenticated transport and selected-model preparation. App keys it by project/chat, and its activity state blocks Send only for the current chat. Canonical host execution continues independently of view lifetime. Read-only listing polls active goals; response tickets discard stale reads after a control acknowledgment. Goal and chat-file code are separately loaded; the main production JS chunk is about 492.14 KB. No new database table, executor, model-provider implementation or execution permission was added.


### Read-only goal verification bridge (2026-11-05)
`goal_verification.py` projects the existing trusted `ProposalReview.observe` receipt into a bounded per-proposal summary. GoalRuns derives proposal links from its completed canonical model turn before applying pause/stop/deadline presentation, so historical evidence remains available. The observer independently validates same-chat proposal ownership and canonical workflow integrity. Summary fields exclude raw logs, diagnostics and execution controls. No new worker, database table, API mutation or source writer was added. GoalWorkspace follows pending verification/delivery through the existing read-only goal list; it never starts either workflow.


### Failure continuation architecture (2026-11-05)
`goal_followup.py` binds an owner-reviewed failure snapshot to a durable intent and the next canonical goal round. It reuses GoalRuns, ProjectConversation, the existing chat dispatcher, registered verification observer and private revision workflow. No new database table, executor, provider implementation or source writer was added. The captured record links the goal, proposal, verification run/assignment, original source hash, failed replacement and allowlisted checks. Goal guards revalidate canonical admission, source and failure proof before calls/tools. Pause/resume carries that context and consumes remaining rounds; it never refunds reservations. Existing failed snapshots stay intact when separately approved corrected revisions are tested.


### Owner outcome acceptance (2026-11-05)
GoalOutcome observes canonical same-chat completed turns and full verification/delivery receipts. A hash-bound controller review creates one canonical coding.goal_outcome message with no model calls, commands, source writes or new database table. GoalRuns enforces terminal owner_accepted state in status, controls and dispatch guard. Later evidence drift is reported without reopening work.


### Native document rendering recovery (2026-11-05)
The renderer worker retains isolated version/conversion profiles, resource ceilings and fixed commands. Its environment now additionally allowlists USERPROFILE, APPDATA and LOCALAPPDATA, which the native Office runtime needs. Provider keys, database configuration and unrelated environment variables remain excluded. Version output uses a private temporary file with a 201-byte bounded read instead of an inherited stdout pipe.


### Approved investigation recovery (2026-11-05)
GoalSupervisor is a single host-lifecycle background thread with a two-second interruptible wait and non-overlapping ticks. It scans at most 16 goal-start candidates per cycle (hard maximum 32), using a rotating message-ID cursor and excluding expired starts. Only startup-configured controller actors participate. Discovery uses service-owned SQLite partial index skyra_goal_supervision_candidates on messages(id), restricted to bounded canonical coding.goal_started tool records; no new state table/Core schema-version migration. Canonical GoalRuns status/validation remains authoritative.


### Owner-approved automatic failure investigation (2026-11-05)
GoalFailurePolicy binds owner consent to the canonical goal start, model, remaining rounds and original deadline. Policy messages/events reuse existing canonical storage; no new table or executor. GoalFollowup._reserve is shared by manual and policy-authorized continuations, with one reservation per failed proposal. Automatic follow-up records carry an immutable policy reference, revalidated by existing goal/tool guards before and after model calls. GoalSupervisor triggers only confirmed failed checks with active policy and remaining rounds.


### Scoped correction verification (2026-11-06)
GoalVerificationPolicy freezes the goal start, failed-parent proof hash/round, registered workspace/baseline, profile/executable hashes, project permission version and original deadline. A VerificationAuthority capability has its own fixed role and fingerprint; it never impersonates a controller or stores a credential token. ProposalReview opts into this capability only for verification review/confirmation/status. Source delivery, recovery and controls keep controller-only loading. Policy-authorized workflow steps carry policy_guard=goal-verification-v1; policy-aware ReviewedFileWorker validates both the capability and exact graph before execution and during native polling. Existing registered workers advance canonical assignments; no second worker lane is created.
