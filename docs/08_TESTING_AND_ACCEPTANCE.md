

## Document workflow acceptance - 2026-10-29

Verified scripted normal-chat tool decisions, actual isolated DOCX read/create/paragraph-edit/Markdown conversion, selected attachment/path boundaries, owned source jobs, bounded text references, permissions/revocation, journal/host lifecycle, callback history, verified downloads and output cache authorization. The final combined application run passed 68 tests including native PDF conversion. Client suite passed 100 tests; native transport passed 12; Windows save helper passed two (exact bytes/existing-file preservation and safe names). Rust check, Clippy with warnings denied and frontend production build passed. Browser output/download/Stop and history checks passed; inline preview checks were added using synthetic raster evidence.

Native PDF initially failed inside the bounded worker, then the unmodified worker and full suite passed. This does not establish cold-start reliability across machines or visual equivalence to Microsoft Word. Native Save As COM code compiles, but an interactive Windows dialog selection was not automated. No live model requests were made. Public API/provider compatibility, code signing, native dependency review and broad product acceptance remain separate gates.

Final browser run: all eight document output/inline preview/Stop/history tests passed. Final optimized Windows executable built successfully; PE subsystem 2 verified (GUI, no console subsystem).


## Orchestration regression results - 2026-10-30

Final application group: 123 passed, zero failures/errors/skips. Covers delayed source chaining, deadline handling, source failure, admission/Stop races, two chats sharing workers, older source preservation, token retention on Stop, transaction rollback guards, restart reconciliation, actual document/PDF workers and real-owner abrupt-exit recovery. Client group: 102 passed. Browser group: 24 passed, including concurrent chats, draft/history continuity, unconfirmed cancellation, document downloads/inline previews/Stop and history anchors. Shared SDK group: 113 run, 111 passed, two OS privilege-dependent skips; no failures/errors.

Two separate-profile PDF jobs passed in 30.789 and 27.642 seconds; further final application runs also passed native PDF acceptance. Earlier failures occurred before profile separation. This sample supports the change but is not universal cold-start or visual-fidelity certification. All provider responses in these tests were scripted; live model compatibility remains unverified for the new orchestration.

The final native release build completed with bundled frontend and GUI subsystem 2 (no console subsystem). Package payloads were compared byte-for-byte with source and isolated worker packages. Real Windows Save As interaction/codesigning, remote MCP, full coding edit/test/repair and commercial release remain separate gates.

## Live model acceptance checkpoint - 2026-10-30

A durable synthetic-only NVIDIA ledger records 12/12 calls, context hashes/bytes, numeric usage and latency before/after dispatch. No automatic retries or fallback. Inspection with schema output passed; end-to-end Word-to-Markdown chaining failed due repeated create decisions. Two DOCX outputs passed independent ZIP/XML text and manifest size/SHA checks; this is not visual layout or factual accuracy acceptance. A failed job and invented draft facts are retained as failures. Latest PDF acceptance reports renderer_conversion_timeout; keep release gate open. Status-refresh correction requires new live acceptance when separately authorized.

Final targeted verification: 33 tests run, 32 passed and one PostgreSQL opt-in test skipped. The separately executed native PDF test failed repeatedly with renderer_conversion_timeout; it was not counted as passed or hidden by the targeted suite. Modified Python files parse successfully. All nine initial documents remain. Git remains an untracked baseline; nothing staged, committed or pushed. The exhausted ledger rerun made zero provider calls. An OS byte lock now prevents simultaneous acceptance processes sharing a ledger.

Final document-contract verification (2026-10-30): application suite ran 137 tests, 136 passed with one PostgreSQL opt-in skip; no failures/errors in this suite. Installed SDK/MCP suite ran 79 tests, 77 passed with two OS privilege-dependent skips. Native PDF was separately diagnosed as failing and is not included as a pass. No UI/native frontend source changed, so no new frontend or executable acceptance is claimed. Final SDK wheel payload (36 files) and service wheel payload (39 files) match source byte-for-byte; isolated document/MCP SDK installs also match. Offline build reports remain in .runtime. All nine initial documents remain, modified-file whitespace check is clean, and Git remains an untracked baseline with no staging/commits/pushes. No additional provider calls were made.

Renderer failure verification checkpoint (2026-10-30): application group 141 run, 140 passed with one PostgreSQL opt-in skip; includes a real native PDF conversion through canonical document jobs. Installed SDK/MCP group 79 run, 77 passed with two OS privilege-dependent skips. Client group 104 passed. Browser group 25 passed, covering history, independent chats, Stop, downloads, previews and new renderer failure copy. All groups completed without test failures. These are separate overlapping scopes, not a single product certification.

Earlier native timeouts remain documented. The latest PDF pass and two environment-comparison passes do not prove reliable cold starts or visual fidelity. No production environment/deadline/resource changes or provider calls were introduced. Final Python scan: 15 LOW findings, 206 secret candidates, zero scan errors. JavaScript scan: zero errors/parse errors and 51 warnings; fixed-map lookup reviewed with a source hash, no suppression. Dependency/native-DLL/penetration testing remain outside these scans.

Final local SDK/service wheel payloads were compared with source; isolated document/MCP installs match the SDK payload. The Jarvis application interpreter and other repositories were not modified. Windows GUI release build is being completed separately; compilation is not interactive native acceptance.

Final Windows release build completed successfully in 5m 28s. The rebuilt GUI executable has PE subsystem 2 and a hash-bound ignored release record at .runtime/document-failure-release-20261030.json, including bundled frontend/package hashes and test scopes. No interactive native acceptance or release-security certification is claimed. All nine initial documents are retained; nothing staged, committed, pushed, published or deployed.

Final response-correction verification (2026-10-30): 151 application tests run, 150 passed with one PostgreSQL opt-in skip; 105 client tests passed; 26 browser tests passed with zero failures/flaky cases. Native PDF/SDK engine source was unchanged and was not re-tested live in this phase; prior SDK regression and PDF pass/timeout evidence remain historical gates. Source/wheel/isolated SDK payload comparisons passed without dependency or interpreter changes.

Python security scan: 15 LOW findings, 206 secret candidates, zero scan errors. JavaScript scan: zero errors/parse errors, 51 warnings. Findings were retained; compact protocol projection review is source-hash bound. No release-security certification claimed. All nine initial numbered documents remain and modified-file whitespace check is clean.

Windows release executable rebuilt successfully in 4m 36s and verified as PE GUI subsystem 2. Native/frontend/package hashes and test scopes are recorded in ignored .runtime/chat-correction-release-20261030.json. No interactive native acceptance or additional provider calls were performed. No staging, commits, pushes, publishing, deployments or other-repository edits.


## Document reuse acceptance - 2026-11-04

Regression cases cover identical creation/conversion reuse, changed source bytes, changed specifications, new turns, failed/cancelled preservation, permission revocation, missing-journal admission across restart, bounded repeated status polling and invalid-repeat no-progress. Browser fixtures verify one output region, no Save for failed work and fixed unconfirmed-admission text. No real client files or live model calls are used. Native PDF conversion is excluded from this service/UI-only regression batch because its engine is unchanged and its intermittent timeout remains tracked.


Fixture maintenance (2026-11-04): synthetic model probes use relative observation timestamps. A separate staleModelProbe case verifies that expired positive evidence cannot choose a default, remains manually selectable, and starts no binding operation. Parallel usage assertions wait for invocation finalization; the underlying shared-runtime failure/usage restoration remains non-atomic.


Verified 2026-11-04: service regression 160 run, 159 passed, one opt-in PostgreSQL skip; client tests 106 passed; browser acceptance 31 passed, zero unexpected/flaky results; TypeScript/Vite build passed. Offline wheels match all 37 SDK and 39 service payload files, and the installed document-worker SDK matches the SDK wheel. Zero live provider calls. Python/JavaScript scanner findings remain for review. Native PDF was not rerun (engine unchanged).


Windows release verified 2026-11-04: offline optimized build passed; PE GUI subsystem 2; current frontend asset references embedded. Executable SHA-256 2a440ddb992f8b4c4ecc632eb0f9625ee21036ddfc9565c582847a72f7e2102c. No native application was opened against client projects.


## Final-answer document status regression - 2026-11-04

Tests cover status changes after model context capture; cancellation during the final call; running/failed/stopped/unknown states; artifact presence; deduplicated job checks; current actor/chat scope; unavailable host/access; pending source dependencies; uncertain admission; repaired validation errors; and ordinary file answers. Tests assert private errors are not copied and no additional model call or document job is dispatched. Native renderer execution is unchanged and its intermittent PDF timeout is not claimed resolved.


Final verification 2026-11-04: 169 service tests run, 168 passed and one PostgreSQL opt-in skip; strengthened canonical-history and late-cancellation tests also passed separately. Backend wheel payload matches all 40 service source files; unchanged SDK matches all 37 payload files. Offline security scan retains 15 LOW findings/206 secret candidates, zero scan errors. Zero live provider calls. No frontend/native change; existing Windows release remains unchanged.


## Goal-driven agent acceptance strategy - 2026-11-04 (planned)

Test layers: pure contract/state validation; real persistence/tool integration; provider protocol fixtures; process/build/test/browser execution; normal-chat UI journeys; restart/Stop/network/resource chaos; supervised live-model evaluation; independent release security. Protect acceptance fixtures from the coding role. Test the output and filesystem/process effects, not just a model's explanatory prose.

Required scenarios:
1. Inspect an unfamiliar synthetic repository, cite evidence and retain the goal across follow-ups without client-specific rules.
2. Create/modify files through chat; verify exact diffs and expected hashes; preserve unrelated edits; reject traversal/symlink/stale/out-of-scope writes; handle partial application honestly.
3. Run a real failing build/test, review the diagnostic, repair it and rerun the correct check. A skipped/unavailable check is not pass. Review independently seeded logic/security defects.
4. Cancel or revoke access during inference, approval, write and command execution; withhold late changes/results and preserve unrelated work. Test two chats with conflicting and independent project operations.
5. Crash/restart around dispatch and checkpoint boundaries; retain history/drafts/evidence, prevent duplicate side effects and reconcile unknown provider/process outcomes without blind replay.
6. Exercise offline/flapping network, rate limits, provider timeout/malformed output, disk-full/locked files and exhausted budgets. Fail boundedly without leaking secrets or inventing recovery.
7. Enforce role/parent scope, prompt-injection resistance, protected tests, secret redaction, tool schema validation, denied credential use and malicious external skill/MCP data.
8. Verify light/dark/small-screen/keyboard/reduced-motion flows; honest progress, one canonical user admission, readable per-file changes and current completion evidence.
9. Validate standalone install and Jarvis headless delegation after extraction, including duplicate/lost responses, actor spoofing and revocation.

Live evaluation record: task/acceptance revision, provider/model configuration, authorization ledger, selected context bytes/messages, observed calls/tokens, tool counts, first-response/end-to-end timing, repair rounds, independent acceptance and regressions. Do not expose private reasoning, secrets or client content. Unknown billing stays unknown. Agree thresholds from measured baselines before claiming faster/better than competitors.

Security scanners are complementary evidence. Retained findings require applicability/disposition and remediation tests; successful local scans do not replace dependency/native review, penetration testing or tenant isolation. Each phase documents exact executed checks, skips and limitations in existing memory/testing docs.
