# Skyra Coding Agent

## Local PostgreSQL provider settings

Settings now contains a non-secret provider catalogue backed by the local `skyra_code` PostgreSQL database. Private `postgres.json` in the workbench state contains only a Windows-DPAPI protected connection. Never put DSNs/passwords in repository configuration. The default host mounts the API but returns unavailable if PostgreSQL is not configured. Apply reviewed migrations explicitly using the configured Python environment:

```powershell
..\skyra-jarvis\venv\Scripts\python.exe tools/migrate_postgres.py
```

The first business table is `skyra_code.model_providers`. Existing SQLite conversation/task history is preserved. Adding/enabling a provider catalogue record does not add model credentials, grant execution or retarget existing coding connections. Detailed schema and next steps are in the maintained architecture/tasks documents.

Separate coding-product project with an internal Windows workbench. Jarvis delegates through the shared coding service without opening an IDE panel to type a prompt.

## Implemented now

- Separate Tauri/React Windows workbench with project/session navigation, scoped task submission, proposal changes, exact-action approvals, cancellation and durable history.
- Packaged Python delegation capability and headless client/tool adapter in `services/coding`.
- Versioned authenticated connection/task API mounted in the existing core host.
- Dedicated `coding_agent` role, approved workspace/profile/provider/files, pinned skills, cumulative call reservations, expiry and revocation.
- Shared submission/status/reconciliation/cancellation contract for background Jarvis callers and direct desktop callers.
- Real native fail -> proposal -> review -> repair -> passing-test integration, including owner-enabled full-policy unattended operation.
- TypeScript task/conversation clients for the future independent desktop, with response/session validation.
- Explicit conversation dispatcher with atomic request/receipt history, replay reconciliation, status observations and idempotent cancellation. Ordinary chat/model replies remain non-executing.

**Not delivered yet:** general edit/build/test execution through ordinary chat, independent concurrent-chat/Stop UX, local-model/MCP integrations and complete canonical engine extraction. Project admission, saved chats and bounded model-directed file investigation are implemented. The existing canonical worker/runtime still depend on skyra-jarvis during migration.

## Install the local capability

From the Coding Agent repository, build through the separate patched builder:

```powershell
..\skyra-jarvis\venv\Scripts\python.exe tools/build_python_packages.py --bootstrap
```

Bootstrap installs only hash-pinned pip/setuptools into .runtime/python-builder/env.
Subsequent builds omit --bootstrap and use --no-index/--no-deps with no build isolation.
Both pyproject files require setuptools 84.1.0. The build writes inspected wheels and
SHA-256 identities to .runtime/python-builder/build-result.json; it does not upgrade
the application environment. The implementation security patch separately updated
the shared Jarvis setuptools to 84.1.0 and added defusedxml 0.7.1.

Provision approved host dependencies before installing wheels: defusedxml==0.7.1 and
psycopg[binary]==3.3.6, plus the canonical core/provider dependencies. Then install the
two built wheels using the chosen host's Python and --no-index --no-deps. Parser workers
need the pinned document requirements in their own environment. Clean wheel imports,
skill resources and packaged SQL were tested; this is not independent runtime extraction.
Restart the configured idle host to load changes. Installation grants no new authority.

## Local security checks

Create .runtime/security-tools-env and install tools/security-requirements.txt there.
Run `python tools/check_security.py` from this repository. It runs Bandit on production
Python and detect-secrets on tracked/non-ignored untracked source with --no-verify.
There is no secret-verification network call. Reports under .runtime/security omit
source snippets and secret values. Exit 1 means candidates need review; exit 2 means
incomplete scanning. Test canaries and lockfile hashes are not silently suppressed.
Dependency advisories, Rust/JS SAST, native libraries, ignored private state and Git
history need separate checks. A clean partial scan cannot certify product security.

No live connection, credential, provider budget or project grant is enabled by installation. A controller must register a separate project-scoped `coding_agent` credential in the private host registry and approve its connection. Do not reuse the broader general `agent` credential. Keep tokens in the trusted host/secret store; never in renderer state, code, logs or prompts.

## Background operation

The existing owner-enabled hidden core/runner must be configured and running; the desktop can stay closed. Submission queues durable work and does not start a runner. The existing launcher supports `--background` with explicit unattended configuration. The new API reports this distinction in `/v1/coding-service`.

The host binds `JarvisCodingTool` to a chosen connection and conversation. It supplies a persisted request ID, not a newly generated ID on every retry:

```python
from skyra_coding_client import CodingClient, JarvisCodingTool

client = CodingClient(port=host_port, token=host_secret)
tool = JarvisCodingTool(client, approved_connection_id, conversation_id)
receipt = tool.submit(goal, request_id=stored_intent_id)
status = tool.status(receipt['task_id'])
# After an uncertain response, reconcile before deciding on another request:
existing = client.lookup(approved_connection_id, stored_intent_id)
```

Variables above come from trusted host configuration/session state. The tool cannot choose a new provider, file scope, budget or permission mode. The direct desktop uses controller authentication and the same task endpoint; `origin` is derived by the service, never accepted from task text. Job completion means verified snapshot execution, not source promotion, Git commit or deployment.

## Tests

From this repository on the current Windows workspace:

```powershell
node --test tests/*.test.mjs
..\skyra-jarvis\venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v
```

Python integration tests require the sibling Jarvis checkout and its configured dependencies/native fixture. They use temporary projects and deterministic local providers, with zero external model calls. Initial documents in `docs/` remain the maintained specification.


## Explicit conversation commands

Use `ConversationCodingTool` instead of the raw task adapter when the trusted caller wants a durable chat transcript. Both use the same canonical coding engine and owner-approved connections; the conversation dispatcher does not create a second execution loop.

```python
from skyra_coding_client import CodingClient, ConversationCodingTool

client = CodingClient(port=host_port, token=host_secret)
tool = ConversationCodingTool(client, approved_connection_id, conversation_id)
receipt = tool.submit(goal, request_id=stored_intent_id)
observation = tool.status(receipt['task']['task_id'])
# Reconcile an uncertain submission with the same persisted identity:
existing = tool.lookup(stored_intent_id)
# Cancellation records the actual state; running work can still be stopping:
result = tool.cancel(receipt['task']['task_id'])
```

The dispatcher records a request and an immutable submission acknowledgment in the existing conversation, atomically with job admission and call reservation. A delegate records a tool request rather than impersonating the owner. Unchanged status polls reuse one observation message. Repeated cancellation reports the actual pending/terminal state. Failed writes roll back the associated admission/control changes. No new SQLite migration is required beyond schema 16.

These are explicit trusted-host operations. The existing Jarvis chat composer and free-form model replies do not yet select or invoke them automatically. Native UI integration and a permission-aware natural-language router remain pending. Do not place the credential or connection-creation authority in model tool arguments.


## Run the Windows workbench

This is an internal preview for **already registered projects and approved direct-owner connections**. It does not yet admit an arbitrary folder or create a provider/execution grant from the renderer. The background core/runner must be configured; Jarvis's desktop can stay closed.

The verified Windows executable is placed at `target/release/skyra-code.exe`. Open it directly; it is a GUI executable and does not create a terminal. Its native host reads `%LOCALAPPDATA%/SkyraTech/CodingAgent/connection.json`. Without that file it displays setup instructions and performs no task.

To link an existing private, Windows-DPAPI-protected owner connection, run this explicitly from this repository:

```powershell
& ..\skyra-jarvis\venv\Scripts\python.exe tools\link_native_connection.py --source "$env:LOCALAPPDATA\Skyra\Jarvis\desktop.json"
```

The helper copies only port and the still-encrypted controller credential to the coding client's separate profile. It does not decrypt, print or transmit the token, copy the worker credential, change the source file, enable a provider, approve a coding connection or start a runner. Existing destination files are refused unless `--replace` is explicitly supplied. Use it on the same Windows account/machine that owns the protected credential. No production profile was linked during development.

A controller-bound connection approved through the existing CodingClient/API must match the desktop credential exactly. The UI shows only matching active connections with reservation capacity. Creating that scope is now available through Configure coding access for host-configured projects; headless Jarvis credentials cannot be impersonated by the desktop. No further model-call grant is implied by opening the workbench.

### Build from source

Use Node 24+, the pinned Rust 1.99.0 toolchain, Microsoft C++ build tools and WebView2. Dependencies are pinned by the desktop pnpm lockfile and root Cargo lockfile. One Rust workspace owns the native executable and reusable transport crate.

```powershell
pnpm --dir apps/desktop install --frozen-lockfile
pnpm native:build
```

The build helper type-checks and rebuilds assets before native packaging. Release builds require the `custom-protocol` feature so the executable embeds the frontend; the Rust entry point rejects a release accidentally built against the development URL. A direct Cargo build must first build frontend assets and include `--features custom-protocol`. The executable is an unsigned internal preview, not a commercial installer.

For development use `pnpm dev:desktop`. For browser-only design review, build the frontend then run its Vite preview with `?preview=1`; this visibly uses generated fixture data. A normal browser cannot access the native credential or service. Native execution never uses the browser preview fixture.

### Verification

- `node --test tests/*.test.mjs` checks shared SDK/decoders.
- `pnpm test:desktop` rebuilds and runs Edge visual/interaction acceptance.
- `cargo test --offline --locked -p skyra-native-transport --lib` checks native route/config boundaries.
- `..\skyra-jarvis\venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v` checks current core integration.
- From `apps/desktop`, `node tests/native-smoke.mjs` exercises the actual executable using a temporary protected credential, isolated WebView profile and deterministic local provider. Set `SKYRA_CODE_TEST_POLICY=ask` to exercise exact-action approvals. With full policy, `SKYRA_CODE_TEST_BACKGROUND_CLOSE=1` additionally closes the native process during work and reopens it after the background job advances. `SKYRA_CODE_TEST_EXE` can point to an alternative build artifact.

Native acceptance verifies proposal review, protected test execution, unchanged protected tests/original source, and history after renderer reload. Generated evidence stays in ignored `.runtime/`. These fixture runs validate integration and permission behavior; they do not establish model reasoning quality or E2E product completion.

## Interrupted submissions

Pending intent identity, bound connection and unsent goal are persisted before submission. No credentials enter this journal. A restart can reconcile the exact original request. A malformed journal blocks a new submission for that session.

“Withdraw unsent request / recover existing task” seals a not-yet-admitted conversational intent under the same database write lock used by submission. Delayed conversational retries cannot admit that sealed intent. If the job already exists, withdrawal returns its original receipt for recovery and neither cancels it nor refunds its reservation. Cancellation remains a separate explicit action. This avoids clearing an uncertain local draft while an old HTTP request could still arrive.


## Open a local project folder
With the configured background service running, choose **Open project folder** in Skyra Code. Use **Browse** (Windows native folder dialog) or paste an absolute local project path, enter its name, then **Review folder**. Inspect the normalized folder and fingerprint, check the review box, and add the read-only project. Create sessions using **+** beside Sessions. Reopening an already registered folder selects its existing project.

This phase bookmarks folders and creates durable sessions. It does not scan source, install dependencies or grant coding/execution access. A new folder has no approved connection; configure host-reviewed source admission, protected tests and a scoped owner connection separately before running coding tasks. Existing configured projects continue working. Folder registration never grants more model calls.

Schema 17 migrates existing local state in place. Pending registration metadata/request identity is kept in the native profile until reconciliation succeeds. On restart the review dialog recovers it; retry uses the same request. A corrupt journal blocks onboarding instead of silently losing intent. Missing or replaced directories are marked unavailable. UNC/network roots and linked/reparse directories require a separate host review and are rejected by this onboarding flow.

Existing host-admitted source folders reopen their original project when the saved binding is unambiguous, preserving permissions and history. This is reopening, not a policy reset or new execution grant. Ambiguous bindings require choosing the existing project explicitly.


## Configure coding access
Select a configured project and choose **Configure coding access**. Select its host-approved workspace/test profile, provider and source paths. Protected files cannot be removed. Set a total call budget, choose **Review connection**, inspect the exact profile/command, file hashes, provider settings, expiry and permissions, then explicitly consent to source disclosure and approve. The resulting connection is bound to this desktop credential and selected automatically. No model call/task starts until you submit a goal. The UI currently uses one call reservation per task, a one-hour lifetime and explicit proposal review.

A newly bookmarked read-only folder shows **Host setup required**. This interface does not admit arbitrary source paths, install dependencies or change project permissions. Existing host-approved admission/test/runtime/policy configuration remains necessary.

An interrupted approval keeps its original identity under the project's local owner-setup journal. Reopen setup to recover/confirm it, or choose **Withdraw unconfirmed approval / recover connection**. Withdrawal blocks delayed admission if no connection exists; otherwise it recovers the existing connection without revoking it. No extra provider grant is implied by app startup or recovery.


## Prepare source and protected tests
For a registered folder choose **Prepare source and tests**. Enter 1..20 existing relative UTF-8 paths (one per line, using `/`), including test files; list the protected test subset separately. Choose **Review selected files**, inspect the hashes and approve copying to private snapshot storage. The original folder stays unchanged. Saved preparations show snapshot integrity and source freshness independently.

This phase copies selected files only. It does not run tests/scripts, install dependencies, contact providers or change permissions. A test filename in the protected list is not test execution evidence. Runtime/toolchain/test-command registration and policy/connection approval are still required before a newly selected project can code.

Interrupted preparation keeps its original local/server identity. Reconcile the saved request, or withdraw an unstarted one. Completed filesystem work can be finalized after restart. A partial existing snapshot is retained for review and is never silently overwritten/deleted. Preparation state is stored in canonical schema 18, with file snapshots in the host database's sibling coding-source-preparations directory.


## Activate a prepared project
After preparing source/tests, choose **Activate runtime and tests**. Select its fresh preparation, an already configured trusted Python/Node runtime, the background worker, ask/full permissions and a timeout. Review the exact command, executable hash, protected files and resource scope. Explicitly approve trusted native execution with your Windows account. Then use **Configure coding access** to approve the provider/context/call budget and submit a task.

Activation itself runs no tests/models. Only the snapshot resource is added; original-source promotion remains separate. Python unittest and Node built-in test presets are supported; npm/dependency installation and arbitrary build/test commands are not automatically provisioned. Host native execution and worker credentials must already be configured. If unavailable, the UI reports host setup required.

The runner discovers new project grants from the authenticated Core catalogue for its exact worker token, rather than requiring a global/broadened credential or edited auth file. Static scopes continue working. Saved activation approval is recoverable; withdrawal seals an unconfirmed intent or recovers an existing activation. Canonical state now uses schema 19. This remains an internal preview, not a completed general-purpose coding IDE or a commercial installer.


## Persistent real-project supervision
`tools/local_workbench.py --project <absolute-E2E-folder>` starts a real authenticated loopback host on127.0.0.1:8127. Default mode is read-only, with no provider or execution. Windows state, history, encrypted controller connection and operational logs live under `%LOCALAPPDATA%/SkyraTech/CodingAgent/Workbench`, outside Git. It preserves the folder bookmark and supervision chat across restarts and refuses port changes against existing state. It does not start with Windows automatically.

The optional `--reviewed-e2e` mode loads the already prepared private session, pinned frontend driver/dependency identities and explicitly recorded four-call Groq grant. It submits no work itself. This is the existing E2E supervisor adapter, not general framework provisioning. Never use this flag to renew an exhausted grant or reuse an old snapshot for new source changes. The existing hidden runner uses the same state directory. The normal native connection was linked using the existing encrypted-credential helper; starting `target/release/skyra-code.exe` selects the real registered project and durable history while this host is running.

The2026-10-24 real session delivered the E2E Duplicate case feature through native prompt submission, exact proposal review, protected build, independent Playwright acceptance and separately reviewed source delivery. Four reservations were consumed: one HTTP413 rejection, an accepted feature proposal, a rejected incomplete layout proposal and the accepted final correction. Fixture evidence remains distinct. The budget is exhausted; no further online work is authorized by reopening the UI. No Git operations were performed. Source continuation, general dependency provisioning and full standalone engine packaging remain unfinished.

## Existing provider key import and model discovery

With the private PostgreSQL connection configured, use the existing Python environment:

```powershell
..\skyra-jarvis\venv\Scripts\python.exe tools/migrate_postgres.py
..\skyra-jarvis\venv\Scripts\python.exe tools/import_provider_credentials.py
..\skyra-jarvis\venv\Scripts\python.exe tools/refresh_provider_models.py
```

Import reads the existing authorized Jarvis key slots privately and stores Windows-DPAPI ciphertext, never plaintext. Discovery sends only credential authentication headers to fixed official model-list endpoints; it does not perform inference or send project source. Restart the owned workbench host after updating its code. Settings shows protected slot status and model comparison; Reload saved models only reads the saved database catalogue. Published throughput is not measured generation latency; account free allowance remains unverified. Existing approved execution connections retain their prior model/key bindings. New model execution uses the explicit binding and source/budget review flow below.

## Use a listed model for coding

Apply reviewed migrations, then restart the local workbench host. In Settings → Project model setup, select a listed model, matching protected key slot and output limit. Register the immutable binding, then choose Review access to inspect the exact source, protected test command and call budget before approving a connection. Registration alone starts no work. The composer selects only approved connections and remembers an explicit selection per chat on this device. Changed keys/provider configuration require new setup; disabling a binding rejects future use. Context is capped at 24 KB and output at 8,192 tokens. Per-model live compatibility, account quota/cost and latency benchmarks are not implied by the deterministic local acceptance suite.

## Saved model response observations

Open Settings → Coding model catalogue → Compare models by → Observed small JSON response. Only fresh successful samples participate. These are single small-JSON client requests, not coding-quality benchmarks or verified free-tier access. Project model setup still requires separate approved source and execution access.

A completed approved host report can be imported without making provider calls:

```powershell
../skyra-jarvis/venv/Scripts/python.exe tools/import_model_probes.py --plan .runtime/supervision/model-probe-plan.json --report .runtime/supervision/model-probe-8923456a6c1fc6bacf0f0b232ac0e320da43f96b7e85d1e0a319ef82f86035b3.json
```

The local report is ignored private diagnostic state, not a distributable fixture. The four-call pilot is exhausted; importing it again is idempotent and grants no new calls.

## Conversation navigation

Open a saved chat to see its latest page. Scroll upward to load earlier messages automatically. The right-hand markers preview loaded user requests on hover or focus; click or press Enter to jump. On touch, tap once to preview and again to jump. Escape dismisses a preview. Search messages still reaches older unloaded history. New response / Jump to latest returns to current content without discarding the draft. Consecutive saved agent updates expand from one compact activity heading; technical evidence and file review remain available.

## Selecting a model

The composer now defaults to GPT-OSS 120B when no saved choice or approved connection exists. Click its name beside the circular send arrow to select another response-checked model. Model selection is independent of execution permission. The first submit without approved access connects the protected key and opens project source/test/call-limit review; the draft stays saved. After approval, submit explicitly to start the task. Settings retains advanced provider and model configuration.

## Reading results

Chat results now show a short change summary, verified checks and application status without a technical results card. View changes opens file review; Task details opens complete records. Agent activity expands on demand. The compact right-hand turn rail replaces the visible native chat scrollbar; wheel, keyboard and touch scrolling continue to work normally.

## Reviewing code

Open View changes or Task details → Changes. Filter by path or use the previous/next file buttons; Alt+Up/Down works inside review. The full relative path remains visible. In unified or split code, use previous/next change buttons or focus the code region and press Alt+Left/Right. Counts cover shown edit regions, not test results. Expand file review for a larger window; diff preferences persist.

Syntax colours run locally in a separate bounded worker. Unknown languages, large inputs or worker failures stay readable as plain text. The initial plain-text view remains available while colours load. No code is sent to a provider for highlighting. Dependency license notices are available in Settings → Code highlighting licenses.

## NVIDIA local setup

Keep the API key in this repository's ignored `.env` using `nvidia_key=YOUR_LOCAL_KEY` (equals sign, no colon). A blank safe template is provided in `.env.example`. Do not paste keys into chat, commit them or enter them into model prompts.

```powershell
../skyra-jarvis/venv/Scripts/python.exe tools/import_provider_credentials.py --provider nvidia --env-file .env
../skyra-jarvis/venv/Scripts/python.exe tools/refresh_provider_models.py --provider nvidia
```

The first command stores a Windows-user-encrypted key in PostgreSQL `skyra_code.provider_credentials`, canonical slot `NVIDIA_API_KEY_1`, and verifies decryption without printing the value. Repeating the same import does not rotate its revision. The second command makes official metadata requests only and saves a focused coding shortlist; it does not call models. Do not silently replace the key or an existing reviewed endpoint.

In Skyra Code, open Settings → Protected provider keys and Coding model catalogue. For a NVIDIA model, use Project model setup, select the model and `NVIDIA_API_KEY_1`, register its exact binding, then review project access/call limits. Binding registration starts no work. The ordinary composer continues to prefer response-checked suggestions; untested NVIDIA entries remain in the advanced catalogue. Unknown API-reported context/output limits remain Unknown. The existing app output cap (8,192) is an application policy, not an advertised NVIDIA model limit. Model-list membership does not prove inference authorization, remaining credits, speed or coding quality. Compare candidates with separately approved bounded tests before making a default choice.

After successful import, the database retains its encrypted copy independently of `.env`; remove the local plaintext entry manually if it is no longer needed. Windows-user DPAPI protection is local to this account and is not a multi-user cloud secret-management solution.

## Choosing which models appear in chat

Open Settings → Coding model catalogue → Models in chat dropdown. Every saved coding model is initially checked. Uncheck a model to hide it immediately; check it to restore it. Search by model/provider, or use Show all models / Hide all models. These actions apply to the full list, including rows outside the current search. The saved catalogue contains supported coding candidates, not every image/embedding/safety endpoint exposed by providers.

Visibility preferences are saved on this Windows device and shared by open Skyra Code windows. They are keyed by model identity, so the same model served by different providers can be controlled separately. Existing non-catalogue project models also have checkbox entries. Hiding the selected model leaves chat without a selected model until you explicitly choose another; unsent drafts remain intact. Rechecking it restores the saved selection. Hiding models does not revoke access, cancel existing tasks, change keys, make model calls or grant execution. New bindings still require the usual source/budget approval. Corrupt saved visibility is preserved and can be explicitly reset in Settings. Preferences are not account-synced.

## Organized Settings — 2026-10-27

Settings now uses a bounded wider dialog with a fixed title/close header, left-side categories and one visible content panel. Appearance contains the theme control; Models contains dropdown visibility, comparison and exact model setup; Providers & keys contains provider metadata and protected key status; Project access contains folder/source/runtime/permission controls; About contains branding and bundled license notices. Use Up/Down/Home/End within the category list. Forms remain mounted while hidden so unsaved values and uncertain request journals survive category changes. Provider creation is collapsed until requested; editing/pending reconciliation opens its form. Closing Settings still restores focus to its launcher.

### Normal project chat

Open a folder, choose a catalogue model using an already configured protected provider key, and send a message in Chat mode. Ordinary chat does not require a test profile or coding connection. It currently receives a bounded file inventory and allowlisted package metadata, not complete source contents. The advanced Build mode retains the existing reviewed runner; general autonomous file/command tools are not yet part of normal chat.


## Optional local document and image-text readers

From the Coding Agent repository, create a separate parser environment:

```powershell
..\skyra-jarvis\venv\Scripts\python.exe -m venv .runtime\document-reader-env
.runtime\document-reader-env\Scripts\python.exe -m pip install -r packages\file-skills\documents-requirements.txt
.runtime\document-reader-env\Scripts\python.exe -m pip install --no-deps packages\file-skills
```

The local workbench launcher detects that environment. Other hosts must explicitly
set `SKYRA_FILE_READER_PYTHON` to its absolute interpreter path. The shared package
must be installed in both the host and worker environment. Do not put parser
dependencies in the model-provider environment.

PNG/JPEG English OCR additionally requires a trusted local Tesseract installation
and English language data. This PC already has it; nothing new was installed.
The development launcher detects `C:/Program Files/Tesseract-OCR/tesseract.exe`.
For another installation, set `SKYRA_OCR_EXECUTABLE` in the host process environment.
These executable settings are owner configuration, never model or project content.

Open a project, attach a supported file or name an authorized relative project file,
and ask about its contents in ordinary Chat mode. PDF/DOCX/XLSX/PPTX return local
text evidence; PNG/JPEG return OCR text with pixel locators and uncertainty.
The current limit is 1 MiB per file. Images are not sent to a vision model.
OCR of image-only PDF pages, semantic image interpretation, legacy Office and media
are still pending. Resource limits are not a full OS sandbox. See architecture and
project memory for validation, pinned dependencies and security limits.


Document search now supports an exact authorized file/attachment path. Image-only PDFs can use local English OCR on the first two eligible pages per extraction; later pages are explicitly skipped. Re-run the isolated requirements installation to add pinned pypdfium2 5.14.0. Large scans, non-English OCR and semantic visual understanding remain limited/pending.


## Windows/JavaScript security gates

Prepare the isolated JS scanner (PowerShell, repository root):

```powershell
New-Item -ItemType Directory -Force .runtime/js-security-tools
Copy-Item tools/js-security/package.json,tools/js-security/pnpm-lock.yaml .runtime/js-security-tools/
pnpm --dir .runtime/js-security-tools install --frozen-lockfile --ignore-scripts
node tools/check_js_security.mjs
```

Scanner exit 1 means findings need review; exit 2 means incomplete/parsing failure.
It does not auto-fix or upload source and includes detector self-tests. The current
47 dynamic-index warnings remain visible. Tool dependency audit reported zero advisories
for 94 dependencies; that is not a product security certification.

`pnpm check:rust` checks formatting and Clippy with warnings denied. Native transport
behavior is checked with `cargo test --locked -p skyra-native-transport --lib`.
Run `python tools/inventory_native.py` to inventory the local release/parser/OCR files.
The inventory reports hashes, not vulnerability or signature verdicts. Reports are
ignored .runtime/security artifacts. Do not confuse command-specific exclusions with
checks performed by the other tools; independent release review remains necessary.


PDF navigation now supports physical page selection: ask about page 3 (or another page) in normal Chat. The agent can supply paired start_page/max_pages to read/search, at most two pages per request. It must preserve that window when reading a search hit. Earlier first-two-page scan limitations remain historical; later pages are now accessible through explicit windows. This is still bounded text/OCR, not full visual interpretation.
