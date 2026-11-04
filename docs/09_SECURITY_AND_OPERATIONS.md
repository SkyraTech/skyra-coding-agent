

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
