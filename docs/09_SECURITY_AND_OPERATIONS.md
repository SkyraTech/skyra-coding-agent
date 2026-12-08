

## Orchestration safety - 2026-10-30

Model requests cannot choose turn authority or raise the dependency deadline. Canonical Core ownership/running-state checks and a host admission guard cover dispatcher Stop versus new document work. Dependency waits hold neither a database write transaction nor the admission guard. Source policy/ownership remains checked on every observation. Completion/Stop wakeups avoid tight status polling; a bounded fallback preserves responsiveness when callbacks are unavailable. Cancellation targets exact originating-turn references; earlier/unrelated work is preserved. No automatic provider retry or interrupted-decision replay was introduced.

The SDK worker returns only a fixed renderer failure-code allowlist; malformed/unknown/oversized failure output is reduced to a generic process failure. Native commands/profiles remain host-owned, hidden, fixed and resource-limited. Version probing and conversion no longer share a private office profile. Two independent real PDF acceptance jobs passed after this change (30.789 s and 27.642 s); this sample is not universal cold-start or visual-fidelity certification.

The crash acceptance fixture now makes the actual synthetic lock owner exit abruptly with an explicit exit status. Terminating a Windows venv redirector is not evidence that its actual Python child exited. Recovery assertions passed in both the application and isolated SDK environments. No new force-kill functionality was added to the product.

## Document output security review - 2026-10-29

Renderer-facing document tools never accept actor/project/root/handle authority. Relative sources use the existing protected-file boundary; attachments must be selected in the current turn and match saved hashes; previous outputs require canonical conversation references. Edits are exact-hash private copies. No model command can open Save As, choose a destination or overwrite project files. Windows save uses explicit native selection, bounded bytes, fixed suggested formats, extension checks and create_new; existing files are preserved. The byte verification utility checks every chunk identity/progress/canonical base64 and final SHA-256, including cancellation before delivery.

A bounded verified-byte cache avoids whole-file rereads for every 32 KiB chunk. It caches authentic immutable output bytes, not live permissions or filesystem handles; canonical owner/policy checks still occur on each chunk. Views cancel observations and release blob previews on unmount. PNG viewing reuses the existing bounded raster parser and CSP already permits only local/blob image previews.

Latest pinned local scan: Python 15 LOW findings, zero scan errors; 206 source-secret candidates. The two added entropy candidates are the public pinned LibreOffice executable checksum in host setup and its synthetic acceptance test, not credentials. JavaScript scan: zero errors/parse errors, 50 warnings requiring review. Scanner findings were not suppressed. Clippy and these local checks are not penetration testing, native DLL auditing or release security certification.

## Synthetic live acceptance boundary - 2026-10-30

The NVIDIA acceptance utility is an operator-only diagnostic using a temporary synthetic project outside Git checkouts, isolated Core SQLite and existing encrypted NVIDIA authentication. Its private .runtime JSONL ledger reserves calls before dispatch and retains spent reservations across sequential reruns. It must not be launched concurrently or pointed at client projects. Invalid/concatenated JSON remains rejected; schema output does not replace local validation. The 12-call grant is exhausted. Native PDF conversion currently hits the fixed conversion deadline; no global process termination, timeout relaxation or readiness claim was introduced.

## Renderer diagnostics boundary - 2026-10-30

Typed renderer errors contain only validated fixed codes. Job persistence also verifies type/code and execution stage/operation; constructing an error from arbitrary content is rejected. UI descriptions are a separate fixed-message mapping and never echo the failure field. Tests cover generic/untyped errors, forged classifications, restart persistence, API/history propagation and absence of Save controls on failures.

Native experiments retained the existing ten-second probe, forty-second conversion and sixty-second parent deadlines, resource limits and hidden child processes. No broad process termination, provider call, fallback engine or environment-variable expansion was added. Successful samples do not establish reliable startup or visual fidelity.


## Replay safety - 2026-11-04

A saved canonical admission is not permission to replay work when its execution journal is unavailable. Retry resolves the existing owned job or returns fixed uncertainty without dispatch. Reuse still checks current scope and permission; changed or revoked access cannot resurrect an old job. Identity fingerprints include captured bytes and canonical specifications without persisting raw document content in intent messages. Four-call investigation limits remain unchanged. No provider credentials, raw worker errors or private document data are added to activity projections.


Final document status observations use the existing scoped status adapter after provider inference. An exception/denial is unavailable evidence, never permission to use a stale successful receipt. Fixed messages contain counts and approved state labels only, without document text, job paths or raw errors. A second fresh turn/folder check prevents interrupted answers from being published. This guard does not implement atomic usage/billing reconciliation or guarantee correctness of generated document facts.


## Agent-loop security and operations policy - 2026-11-04 (target)

The model proposes; the host authorizes and executes. Roles, remembered preferences, repository instructions, external documents and tool/MCP results cannot change permission, owner, budget, acceptance criteria or tool implementation. Treat all such content as potentially hostile data. Version reviewed role/skill packages and validate their actual exports/licences/dependencies before use; never automatically execute downloaded instructions.

Trust escalation is deliberate: Ask -> owner-approved low-risk automation -> project Full access. Revocation is effective on subsequent actions and before publishing results. Project scope is not whole-machine control. Native Windows commands run with the account's access and must not be described as an isolated sandbox. Network, installation, external messaging, destructive actions and publishing remain distinct capabilities and respect existing user prohibitions.

Keep credentials in the existing protected host credential store; never model context or readable identity/preference files. Minimize process environments and logs; allowlist safe metadata and event payloads. Preserve separate actor/project/chat/goal identities and authenticated delegation. Child budgets and grants cannot exceed the parent and cannot be reset through replanning.

Persistent execution uses bounded queues, locks for conflicting mutations, durable dispatch ownership/checkpoints and safe reconciliation. A heartbeat observes liveness/leases without model calls by default. Unknown remote outcomes are not safe retries. Stop may be pending until a worker drains; do not claim a remote/native process is killed without evidence. Sleeping/offline machines cannot execute continuously; resume must revalidate scope, context and stale evidence.

Completion requires current independent acceptance evidence. Reviewers/testers cannot silently relax criteria or edit protected tests. Scope denial, missing dependencies, inconclusive checks and exhausted budgets remain visible blockers. Separate process success, document quality and the user's overall outcome. Usage accounting is currently non-atomic and is not suitable as a commercial billing ledger until reconciliation and crash tests are implemented.


## Recall/proposal boundaries - 2026-11-05

Recalled plans are owned historical task data, never instructions that expand permissions. Capture and recheck exact plan/request identities; another chat cannot recall a known ID. Bounded JSON parsing and discovery avoid full-history scans. Continued proposals cannot mutate earlier acceptance or authorize writes. Historical plan steps are not evidence of current project implementation.

Read-only change proposals reuse LocalFiles and require actual same-turn observed text plus current source hash/unique match. Before/after snippets pass existing sensitive-line protection; hidden/protected/link/encoding/size boundaries remain. The agent never receives arbitrary source paths/handles or an apply capability through this action. Project bytes remain untouched, and protected tested-snapshot promotion is not replaced. Future application must recheck owner approval, permission generation, source identity, protected tests and exact reviewed content.


## 2026-11-05 — Owner-reviewed snapshot verification

Native execution uses the current Windows account and is not OS isolation. Existing registered workspace, test profile, worker and policy grants are required. Approval never elevates policy or authorizes source promotion. Dispatch verifies the exact registered executable/profile, snapshot hashes and four-step graph against durable approval; drift blocks reconciliation. Status/model evidence excludes command output, raw diagnostics, credentials and caller-selected paths. Pending browser intents are persisted before confirmation, reconciled rather than blindly replayed, and may be withdrawn by another credential belonging to the same owner. Static findings remain open for review; this is not a security certification.


## 2026-11-05 — Bounded failure feedback and correction proposals

Test output is untrusted even when execution identity is confirmed. Diagnostic classification is advisory, not root-cause proof. The extractor never forwards raw lines: it projects only recognized codes/categories and selected-file locations. Absolute prefixes and unsupported/sensitive paths are omitted; ambiguous suffix matches are omitted. Processing is bounded to 262144 characters, 1024 first/last lines and eight deduplicated locations. Missing, truncated or unsupported diagnostics do not imply no errors. Snapshot locations may differ from original source after a patch; the agent must compare the earlier proposal and read current source before proposing corrections.


## 2026-11-05 — Independently verified revision snapshots

Private revision creation remains bounded by selected-file snapshot limits and existing owner execution grants. Paths are deterministic host metadata, with link/reparse checks for directories and selected files. Clean orphan copies can remain after a failed admission; they are preserved for reconciliation and never deleted automatically. Each revision uses a separate copy and existing native Windows-account execution, not OS isolation. Active runs on the same resource remain serialized. Source files, previous snapshots, reporting and evidence are not rewritten.


## 2026-11-05 — Reviewed project-file delivery

Source writes require explicit separate consent. If needed, that consent adds the registered source-target grant while preserving Ask/full mode; cancellation does not automatically revoke that grant. Only the exact approved file/hash is deliverable; baseline drift or test/profile changes block delivery. Original backups and a journal are retained by the canonical writer. A crash after writing can leave a real source effect without committed task evidence, so interrupted/failed outcomes require reconciliation and are never automatically retried or rolled back. Delivery receipts are historical; source_current=false means the file changed later. Source grants remain local owner authority, not OS isolation or subscription security certification.


### Confirmed source-baseline continuation

After a successful chat-scoped source delivery, the next owner-approved task may derive a private baseline from that canonical delivery task's tested input hashes. The registered resource, file selection, protected tests and original snapshots remain unchanged. All selected project files must match the confirmed delivery; unrelated edits and uncertain/pending delivery receipts are rejected. The new approval records baseline_delivery_task_id and the baseline digest. Private manifest/baseline checks, native test approval and separate delivery approval still apply. This enables repeated supervised tasks without silently rebinding registrations or overwriting old snapshots.


## 2026-11-05 — Verified source-effect recovery

Recovery writes only private evidence and existing metadata tables, never project source or original backups. Active attempts must settle or have their leases recovered before review. Tested-source classification requires the recorded writer boundary, matching tested manifest and a verified original backup. Baseline classification without a journal describes current selected baseline bytes, not proof that no historical effect ever occurred. Divergent/unverifiable evidence stays blocked. Resolution is historical; current_matches reports later selected-file drift. Original attempt states/evidence are retained, and recovered attempts cannot replay.


### Recovery continuation and privacy verification

Confirmed baseline-version observations may also seed the next private baseline when every selected file matches the observed baseline. This does not turn that source attempt into completed delivery. The new approval binds baseline_delivery_task_id and baseline_recovery_id; the task remains failed/interrupted and no source write is replayed. Native coverage includes a later-generation baseline recovery followed by another independently tested and approved delivery.

Chat recovery and approval entries now use safe summaries instead of raw technical-record fallbacks, including malformed records. A browser fuzz case found that the prior technical disclosure still contained an unexpected private field; the fallback was removed rather than weakening that privacy assertion. Historical proposal text no longer carries a static not-applied claim beside later confirmed delivery. Browser suites run sequentially on the fixed test port. The project-open test helper waits for its dialog to close before filling the composer; a timed-out send scenario passed independently and is included in the final isolated suite.


Source hashes are sampled observations, not filesystem locks. External editors may change files after inspection or confirmation; current_matches/source_current are reported separately from historical recovery evidence.


### Goal phase authority boundaries (2026-11-05)
Goal approval authorizes only a bounded read-only investigation over the selected project using the selected configured provider. It is not an execution, document-generation or source-delivery approval. Provider scope/configuration, canonical plan/request, current folder binding, deadline and round reservation are rechecked before model/tool activity. Failed/interrupted rounds retain their reservations. Restarted/unobserved generation must be stopped/reviewed rather than retried; continuation callback failure cannot rewrite a terminal turn. A deadline blocks new calls, not a provider request already in flight. Fixed-text warnings disclose no raw exceptions. Existing security findings still require review; this feature does not certify commercial readiness.


### Desktop goal security boundaries (2026-11-05)
Local journals contain only project/chat/goal/run identifiers, provider aliases, stable request IDs and review hashes; never API keys, source files or prompt content. Treat them as untrusted recovery data: validate exact keys/scope and preserve invalid entries. The server remains authoritative for ownership, bounded consent, source identity, deadlines and execution grants. Unavailable polling keeps the last known active state; explicit reconnect reads do not call models. Stop acknowledges local durable control without claiming remote cancellation of an in-flight provider request. Security findings and native PDF conversion remain open, so this is not a commercial-readiness certification.


Desktop-goal phase scan triage (2026-11-05): raw secret scan has 207 candidates. The new tests/goals.test.mjs:8 Secret Keyword candidate is a deliberate dummy extra field used to assert private-field stripping. It is documented in the ignored phase review without suppression. Remaining findings are not certified safe.


### Goal proof security boundary (2026-11-05)
The goal manager uses only the host-installed verification observer and completed same-chat proposal references; no caller callback, path, command or permission is accepted. Invalid scope or incomplete proof is unavailable/unconfirmed, never passed. The projection drops raw diagnostics, logs, exception text and control objects. Snapshot test success cannot authorize delivery or claim full goal acceptance. Pending separately approved operations may continue after an investigation stops; the UI states this distinction. Security findings are still subject to review; no new certification or production-readiness claim is made.


### Failure continuation security and limits (2026-11-05)
Only a host-installed canonical verification observer supplies failure evidence. Require confirmed integrity, terminal failure, cleanup confirmation and no source delivery/reconciliation in progress. Bind source SHA, exact failed proposal and current evidence to owner review; reject drift before model/tool activity. The evidence budget is 12 KB and the existing whole-turn context budget remains enforced: oversized contexts fail closed rather than silently dropping requirements. This phase supports one failed proposal at a time, remaining original rounds and the original deadline; it does not renew them. No raw command output, environment values or key material is added. Investigation, test execution, delivery and whole-goal acceptance remain separate authorities.


### Owner outcome acceptance (2026-11-05)
Only an owning controller can accept an outcome. Model prompts and coding-agent principals cannot grant owner acceptance. No new execution authority or provider allowance is created. The original plan and verified current source delivery are hashed before confirmation inside the canonical transaction. Unknown responses are reconciled without resend; withdrawal blocks late admission. Static scanner findings remain review items, not security clearance.


### Native document rendering recovery (2026-11-05)
Renderer environment is restricted to SYSTEMROOT, WINDIR, TEMP, TMP, PATH, USERPROFILE, APPDATA and LOCALAPPDATA. Windows profile locations are process/runtime context, not a grant to enumerate user files. Native execution still is not an OS/network sandbox. External document relationships/fields and macros remain restricted; job limits and fixed deadlines remain. No remote provider, registry package or installation outside the private document test environment was used.


### Approved investigation recovery (2026-11-05)
Only controller identities from trusted host credentials are eligible; no model or renderer can configure supervisor actors. Every recovery reuses canonical goal validation and original limits. Discovery is bounded/indexed; errors keep canonical work for review and emit fixed warnings at most every 30 seconds. Shutdown signals before dispatcher close; late context capture cannot enqueue through the supervisor stop guard. Host and PC must remain running; this is not an OS-sleep/background cloud service.


### Owner-approved automatic failure investigation (2026-11-05)
Policy authority comes only from owner/controller approval bound to the existing goal start. It never adds call allowance, native execution, project writes, provider changes or acceptance authority. Automatic records revalidate the same frozen policy; revocation discards later actions and denies Resume before another reservation. Requests already sent may finish remotely. Native routes allow only the exact policy operations; model/tool arguments cannot enable policies. Unknown responses resolve through scoped GET lookup/withdrawal rather than automatic replay.


### Scoped correction verification (2026-11-06)
Native checks execute trusted project code with the current Windows account; they are not an OS/network/filesystem sandbox. Automatic checking therefore requires explicit native consent and Full access for the fixed registered test workspace. The frozen capability authorizes private checking only, and source-delivery interfaces reject it. Stop/Pause, revocation, expiry, source drift and permission/profile changes prevent subsequent policy actions; native polling terminates running work and reports cleanup. Historical evidence remains observable by the owner. A registered worker must be running; the goal supervisor only admits canonical assignments. Deploy the policy-aware ReviewedFileWorker with the protocol-tagged graphs; older reviewed workers reject them. Do not treat successful synthetic checks as a production security signoff.
