# Design system — Skyra Coding Agent

## Project model setup interaction — 2026-10-26

Keep setup in Settings: model dropdown, matching protected key-slot labels and output limit. Never render a key value. Register model binding is a metadata action; Review access opens the existing source/budget dialog with that exact provider preselected. A missing selected binding produces an actionable unavailable message. Show disabled bindings as history, with no re-enable shortcut. Interrupted registration retains its original identity and offers reconciliation. The composer saves explicit approved access per chat and never silently substitutes an unavailable saved choice. Result details identify the recorded model configuration without asserting model quality or source delivery.

## Model comparison and key status — 2026-10-26

Settings displays only non-secret key-slot status and a coding-model comparison dropdown. Reuse existing branding and themes. Comparison modes are balanced capabilities (explicit heuristic), published output speed and largest context. Details show reasoning provenance, context/output limits, discovery timestamp and official source. Show unknown/unbenchmarked values honestly, including account free allowance. Do not equate output tokens/second to response latency. Composer dropdown groups approved project access separately from disabled listed models requiring setup. Never auto-select or enable a new model after catalogue refresh.

## Provider Settings — 2026-10-26

Provider metadata belongs inside the existing Settings surface, not chat navigation or a separate dashboard popup. Reuse bundled Inter and JetBrains Mono, white/black themes and existing blue brand accent. Show provider name/code, availability and explicit edit action. Keep protocol choices host supplied. Label catalogue availability separately from execution approval. Show no API-key field in this phase. Saved uncertain requests disable replacement edits and offer one original-identity reconciliation action. Browser/Windows WebView must retain accessible labels and fit the existing scrollable Settings dialog.

## Background/direct interaction boundary — 2026-10-22

The backend task contract is implemented for both headless and direct callers. The independent coding application must show the same task IDs, session links, scope, review mode, reserved/used budget, cancellation state and evidence. Offer opening a task in the separate workbench as a review action, not as a prerequisite for submission. Never imply that queued work is executing when no runner is available.

The native workbench is implemented as an internal preview for registered projects and preapproved connections. Jarvis receives no new coding panel, editor or prompt-entry surface from this milestone. Its role is delegation and approvals. The future coding UI must keep credentials in its host bridge and preserve the product's separate branding.

## Identity and design principles
A professional developer workbench with its own Skyra coding-product branding. It is visually separate from Jarvis's animated-orb orchestration canvas. Optimize comprehension, keyboard workflow, code readability and evidence inspection; do not use ornament to imply reasoning progress.

## Layout
Left project/session rail with folder selection and search. Main conversation/task surface with collapsible tool events, progress summaries and resumable checkpoints. Right editor/diff/evidence panel, detachable to a native window. Optional lower terminal/test panel bound to one explicit task and execution profile. Per-session model and permission context must remain visible. Avoid a dashboard of unrelated operations forms.

## Palette and typography
Current direction (2026-10-25): white light background and black dark background, subtle grey surfaces, electric blue accent (#2563EB light; #60A5FA dark text/highlights). Contrast-test actual button/focus/text combinations rather than assuming a token is accessible. Success green, attention amber, error red; status never relies only on colour. Inter Variable UI and JetBrains Mono code are already installed; keep fonts local. branding.css owns identity/theme tokens; style.css owns layout. Remove obsolete violet/cyan competing accents as components migrate. No competitor assets.

## Components and spacing
4px spacing scale; 8/12/16/24/32px component gaps. Accessible tree/session list, command palette, split editor, diff hunks, tool transcript, explicit approval sheet, artifact preview and test report. Provide high contrast, reduced motion, keyboard focus and scalable fonts. Selected session/model/project must be distinguishable beyond colour. The current UI is an internal preview. Native Windows integration has been exercised; commercial UI and installer readiness remain separate gates.


## Conversation receipt presentation

The service now exposes message references for explicit coding commands and observations. The future workbench should link the request, immutable acknowledgment and latest recorded engine observation. Show pending cancellation separately from confirmed cancellation; completed work remains completed when cancellation is requested later. A delegate request is tool activity, not an owner message. Distinguish historical recorded status from current live health and approved source delivery. This backend milestone adds no coding workspace UI to Jarvis.

## Implemented internal workbench

Skyra Code uses its own monogram/wordmark and dark cyan/violet palette, separate from Jarvis's orb/canvas. A project/session rail, central transcript/task composer and right context/review inspector form the main layout. Subtle inset/gloss on the composer and restrained gradients support hierarchy; they do not imply model progress. Fonts use local system UI and Cascadia Code/Consolas fallbacks, with no external font request.

Project permission mode, bound provider/profile, selected files, skill identifiers, conservative call budget and actual recorded state remain visible. Changes show removed/added content plus the full proposal/context; acceptance requires explicit review. Action approvals display exact payloads before approval. Pending cancellation stays pending, and completed snapshots do not imply delivery. Uncertain request recovery includes server-backed withdrawal, not a local-only clear button.

Long transcripts scroll independently while task controls stay on-screen. The inspector is collapsible and automatically closes on compact widths, with a narrow-screen drawer when explicitly opened. Keyboard Ctrl/Meta+K focuses project search; focus outlines and reduced-motion preferences are provided. Muted text colours were checked against the brighter surface and raised where necessary; this is not a blanket accessibility certification. Browser acceptance covers compact 820x650 and larger layouts. Native screenshots were reviewed during the full/ask execution scenarios.

The UI remains an internal preview for registered projects/preapproved connections. General source editing, folder admission, native administrative onboarding, detachable panes and commercial polish remain separate tasks.


## Folder onboarding interaction
Use the existing Skyra Code dark cyan/violet language for a bounded glossy review dialog. Show folder, name, review fingerprint and the read-only/no-execution explanation before the explicit review checkbox. Editing a field invalidates review. Browse can be cancelled without changing selection. Keep the review independently scrollable on compact windows, trap focus, isolate background controls and return focus to the opener. Show missing/replaced-folder state in the sidebar; never imply a healthy executor from a saved folder path.


## Coding access review
Use the same independent Skyra Code review dialog. Select from host-approved scopes; protected test files stay checked and disabled. Editing scope/provider/budget clears the previous review and consent. Display current permissions and a clear host-setup-required state for unconfigured/read-only projects. The exact review contains command, context hashes, model/provider settings, budget and expiry. Require explicit source-disclosure consent before creating access. Pending approval offers recover/confirm or withdraw/recover without enabling background work. Modal focus/background isolation follows folder onboarding.


## Source/test preparation flow
The separate Skyra Code sidebar opens Prepare source and tests. Use two explicit relative-path lists, concise privacy/execution boundaries and a collapsible file-hash review. Require owner confirmation before copying. Editing paths invalidates review and confirmation. Show prepared/preparing/withdrawn state, integrity, source freshness and saved history. Interrupted requests expose reconciliation and withdraw/recover actions; corrupt journals block replacement. Reuse the established glossy dark review dialog, focus isolation and independent scrolling. No coding workspace UI is added to Jarvis.


## Runtime and test activation
The separate Skyra Code activation dialog selects a fresh prepared snapshot, trusted Python/Node preset, distinguishable background worker, ask/full permissions and timeout. The exact review exposes command, executable hash, protected paths, source/resource identities and worker scope. Require explicit Windows-account/native-execution consent before confirmation. Do not imply OS isolation. Editing any input invalidates review. Saved activation history, stable interrupted intent and withdraw/recover actions follow the established modal/focus/journal pattern. Activation success points to Configure coding access; it starts no provider/task itself.

## Skyra appearance foundation - 2026-10-23

This section supersedes the previous blue/navy surface palette. Light mode uses a white canvas (#ffffff), near-white panels and charcoal text; dark mode uses a black canvas (#000000), neutral charcoal panels and off-white text. Borders, statuses, fields, dialogs, previews and native controls follow the selected color scheme through light-dark colors. Subtle gloss remains on cards without tinting the entire workspace.

Typography is bundled locally: Inter Variable for interface/body/headings and JetBrains Mono400 for code/logs. Both Fontsource dependencies are pinned at5.3.0; no runtime Google Fonts requests. Headings use restrained negative tracking; labels and metadata use a consistent smaller scale. Font assets ship with frontend/native builds.

Appearance selection is in the sidebar. It starts from a saved choice or the operating-system preference, persists as skyra.appearance.v1, and synchronizes with same-origin detached windows through storage events. Preferences are visual only; they grant no task or model authority.

Product identities remain distinct: Skyra Code uses a violet code-bracket mark and developer-workspace wordmark; Jarvis uses a cyan orbital mark and personal-intelligence descriptor. Both share neutral surfaces and typography. Jarvis keeps activity-specific particle colors and changes particle luminance for legibility on white versus black. This is a coherent interface branding foundation, not a finalized commercial logo/identity package.

Skyra Code accent: light #6d28d9 / dark #c4b5fd. Neutral ink: light #18181b / dark #f4f4f5. Panel border: light #e4e4e7 / dark #27272a.

## Branding stylesheet ownership - 2026-10-24

Product typography, theme foundation, wordmarks, appearance controls and accent definitions now live in src/branding.css. src/main.tsx imports layout styles first, then branding.css. Interface/code font declarations and accent treatments in component styles reference branding tokens (--font-interface, --font-code, --brand-accent); change those tokens in branding.css rather than duplicating literal font families or product accents in layout rules. Fontsource imports also belong to branding.css. Existing layouts and permission flows are unchanged.


## Desktop redesign acceptance - 2026-10-25
Compact left project/session navigation, conversation-centred content and optional resizable Changes panel. Hide engineering identifiers under Details. Settings groups Appearance, Models/providers, Integrations (MCP/connectors/adapters), Skills, Permissions, Projects/execution, Privacy/history and Account. No dead controls implying unavailable features.

A small decorative orb accompanies accessible actual-state text (reading, waiting for model, editing, testing, awaiting approval, completed, failed). Use restrained label fades/dots, reduced-motion support and no completion-loop animation. Never label waiting/disconnected as testing. Dictation requires visible consent/listening state and editable text before submission; defer unsupported speech providers rather than fake the feature.


## Implemented chat organisation - 2026-10-25
Chat list uses a bounded title search, explicit archived view, pinned indicators and per-chat menu. Shared Modal contains appearance and metadata editing, with keyboard focus/Escape recovery. Titles appear in the header; technical session IDs remain provenance details rather than primary navigation. Archive explains that running work continues and history remains. Title search is labelled explicitly; a separate Search messages action searches transcript content. Compact project switching, a fixed-access sidebar footer and anchored message navigation are implemented. Provider/mode onboarding and live file editing remain open; proposal full-file/diff review is implemented.


## Implemented compact project and composer controls - 2026-10-25
Project selection is one compact sidebar button opening a searchable native dialog; Ctrl+K focuses its search input and Escape restores focus. Project rows no longer consume permanent sidebar height. Chat rows scroll within remaining space while Settings stays at the bottom. Model & approved access retains canonical connection identity but shows configured model metadata where available. Approved access details explain work mode, execution, change review and budget separately. Unsent draft status is local-device status; invalid/conflicting draft recovery is explicit and never masquerades as submitted chat history.

## Search navigation — 2026-10-25

Search messages opens a focused modal with an explicit Search action, bounded plain-text results and optional archived/tool filters. Selecting a hit focuses its blue-highlighted message in context; a compact banner offers Back to latest. Query text never becomes a coding prompt. The composer preserves the selected chat's unsent draft, including across chat changes. Title search remains separately labelled Search chat titles. Compact project switching and draft recovery are implemented; live file editing and provider/mode onboarding remain open.

## File review experience — 2026-10-25
Changed files show A/M identities, selected-file state and readable paths. The toolbar offers Unified diff, Split diff and Full files. Unified rows carry old/new line numbers and textual +/− markers as well as semantic red/green backgrounds; colors do not carry the meaning alone. Split view pairs removals with additions while retaining unmatched rows. Three unchanged context lines surround changes by default, with an explicit unchanged-lines toggle. Final-newline changes are annotated.

Expand file review opens a wide modal that fits compact Windows screens. Escape closes it and restores the opener's focus. File text is rendered through React text nodes, never HTML. Exact proposal/context receipts sit in a collapsed technical section. The primary review remains a full change-set confirmation; source delivery has its own approval. Files beyond the line-diff display budget show full before/after text and an explicit explanation.

## Readable chat layout — 2026-10-25
Conversation content and the composer share an800px maximum reading column. User message blocks are positioned on the right with flat surfaces; assistant content and tool evidence align consistently on the left. The 2026-10-26 conversation update below defines the current borderless treatment. Short saved updates use compact headings, plain-language descriptions and a Saved update label. Raw records and technical IDs appear only in expandable technical details, except when search explicitly focuses a raw tool match. The latest task status, orb and review action sit in the conversation, labelled Current task / latest service update; they do not impersonate a stored message.

The generic invitation heading becomes Conversation when a session is open. Paragraph/list/code blocks have consistent spacing; code scrolls within its own bounded panel and remains inert text. The composer is narrower and calmer, sidebar title typography is consistent, and Jump to latest floats outside the scroll layout so it does not disturb prepend anchors. White/light and black/dark views use the existing blue brand. No fake timestamps, private reasoning or generated narrative is invented when the engine has not stored one.

Modals remain explicit actions: Settings, project selection/search, chat metadata editing, folder/source/runtime/access approvals and optional expanded file review. Automated native acceptance opens isolated fixture windows and closes them afterward. Ordinary progress is displayed inline rather than opening a modal.

Current task text is not repeated when the latest saved observation already matches its exact identity/state/phase/control. Keep one saved update and a small View task details action. History paging preserves feedback banners and retains the visible message's relative offset, including when technical details are expanded.

## Chat-to-task review — 2026-10-26
Known saved task updates offer View task and changes. The existing details panel switches to Task history, with a Back to current workspace action and Overview/Changes/Execution/Delivery sections. This adds no progress popup. Long task instructions scroll within a bounded, keyboard-focusable region. Opening the panel focuses its heading; leaving restores the originating control when it still exists.

Historical review is visibly read-only. File changes retain the existing full/unified/split views but hide acceptance controls. Recorded execution expectations and results remain explicit; baseline failure can legitimately meet its expectation. Delivery success is shown from a separate receipt, never inferred from task completion. Unknown/legacy tool records without a usable identity retain their technical details and do not gain guessed task links.

## Result details — 2026-10-26
Use a compact Result details card for the selected finished task, labelled from fetched records. Separate Recorded proposal, Verification and Source delivery sections. Show the actual stored proposal summary and added/modified file paths; reserve confirmation color for verified protected-execution evidence. Unavailable evidence stays explicitly unavailable. A successful source-delivery count is never substituted for a verified code diff or an execution record.

Refresh result is a read operation; View proposed file changes, View execution records and View delivery receipts open the matching section in the existing historical details panel. Historical Overview reuses the same summary, with low-level counters/IDs collapsed under technical metadata. Do not insert generated result prose into canonical chat or manufacture reasoning/timestamps. Keep incomplete generation refreshable and preserve the reader's scroll position when result records arrive asynchronously.

## Model comparison evidence

Settings → Coding model catalogue separates capability/context, published token throughput and Observed small JSON response. Display the observation time, safe failure code, client elapsed and single-sample limitation. Failed or older-than-seven-day observations do not rank as successful fast responses. Keep Coding-workload latency: Not benchmarked and account allowance unknown until independently verified. Approved connection labels may show a fresh successful JSON-probe time; these labels never switch the selected model automatically.

## Conversation turns and navigation — 2026-10-26

The flat conversation supersedes the earlier right-aligned bubble treatment: user blocks sit on the right with left-aligned text inside; assistant responses remain on the left. Message surfaces have no card border, shadow or background. Body text is 14px, headings 15px, using existing bundled fonts and white/black/blue brand tokens. Code and independently actionable test/file evidence may retain bounded review surfaces.

The newest content sits immediately above the composer. Scrolling upward retrieves the next 20-message page automatically; there is no Load older messages button. Preserve the first visible record offset during prepend. A local request lock prevents duplicate requests during a scroll burst. Wheel or keyboard movement at the upper boundary can request another page. Follow incoming records only while already near the bottom; otherwise show New response and retain the reader position. Session changes reset local reading/navigation state.

The right navigation rail represents user turns in loaded history only. Hover or focus displays a bounded plain-text request excerpt, never an inferred summary. Previews are hoverable and Escape-dismissable; keyboard activation jumps and focuses the request. Touch first previews, then jumps on a second tap. Markers have at least 24px target height and an active-location indicator. Earlier unloaded turns remain accessible through automatic paging and full-history search. A complete lightweight turn index and DOM virtualization remain future work.

Consecutive saved tool updates collapse into one activity disclosure with a truthful latest-state heading and update count. Single tool updates retain direct task links. Search-focused tool records expand for inspection. Raw JSON/record IDs remain in technical disclosures. Reduced-motion settings disable conversation animation; no synthetic thinking trace or timestamps are introduced.

## Focused everyday model picker — 2026-10-27

The composer shows existing approved project connections and only stable model suggestions with a successful status-JSON observation in the past seven days. Failed, unmeasured, stale and preview/experimental/latest aliases are omitted from suggestions. Sort suggestions by observed client elapsed. Keep the complete catalogue in Settings for explicit advanced setup. Suggestions remain disabled until project source/access/budget review creates an approved connection; filtering grants no authority and does not revoke existing connections. Response checks are not coding-quality or free-allowance certification.

## Compact composer model control — 2026-10-27

Supersedes the native select with setup/access optgroup headings. ModelPicker shows only the selected model name and a small chevron, immediately left of a 40px circular up-arrow submit button at the bottom right. Remove the composer context heading, Model & approved access caption, Choose model & access placeholder and setup-required suffixes. The themed popup has model names, small provider labels and a selected checkmark; it supports keyboard arrows/Home/End/Enter, Escape, outside click and focus restoration. The trigger accessible name includes its visible model name.

With no explicit preference or approved connection, default to the fastest fresh successful response-checked stable model (currently GPT-OSS 120B). Existing explicit project/chat choices are preserved; missing choices stay unselected. Model preference alone grants no source, execution or spending authority. On first submit without an eligible connection, preserve the draft, prepare/reuse the exact protected-key model binding and open the existing source/test/budget review. Do not submit a coding task before that approval. Expired/revoked connections remain expired/revoked.

## Compact history rail and conversational results — 2026-10-27

The conversation uses a single compact turn rail with hidden native scrollbar chrome. Desktop marker rows are 14px high; touch/coarse-pointer rows remain 28px. Markers have no extra vertical gap, retain focus/hover previews and sit close to the right edge. Wheel, keyboard, touch and automatic older-page loading still operate on the actual scroll surface. This is a supplementary navigation treatment; full accessibility certification remains pending.

Render saved tool activity as collapsed activity rows, including single-record groups. Keep a short task link visible; raw events, IDs and repeated descriptions appear only after expansion. A terminal task with a visible result does not also show the duplicate current-task/status-link block.

TaskResult is a borderless assistant-style response: bounded change-summary excerpt, concise verified-check/application state and View changes / Task details actions. No model configuration line, file-path inventory, receipt counts, repeated verification sections or engineering caveat footer in the ordinary conversation. A small labelled refresh icon remains available. OutcomeSummary and complete evidence stay in the scoped inspector, reached explicitly. Do not manufacture an assistant narrative or success status when records are missing.

## Task details and file review refinement — 2026-10-27

Keep task controls and Overview / Changes / Checks / Application tabs visible before the original prompt. Collapse the full original request and technical task metadata; preserve their exact recorded content. Separate recorded workflow actions from individual test counts or coverage. Application means recorded source delivery, not production deployment.

The desktop details pane defaults to 640px and supports pointer/keyboard resizing, bounded to leave a usable conversation column. Store only a local width preference. Compact windows use an overlay with a visible close action. Preserve the conversation reading anchor while resizing; near-latest readers continue following the latest content.

Changed-file navigation supports case-insensitive path filtering and exact file selection from the overview. Large expanded reviews use a file sidebar beside code. Unified / Split / Full files and unchanged-line preferences survive file switching and expansion. Split rows share one scroll surface; do not create a scrollbar per code line. Keep diff size budgets and complete-content fallback. Filtering changes only visibility, never which files an approval covers. History remains read-only. Use existing Inter, JetBrains Mono and white/black/blue branding tokens.

Split diff uses equal-width soft-wrapped columns, sharing row heights and a single vertical scroll region. Line numbers never wrap. Unified and Full files preserve unwrapped original text and horizontal scrolling. This avoids hiding one side behind a long line without cropping or changing the captured proposal.


## Syntax colour and review navigation — 2026-10-27

Use shared branding tokens for blue keywords, green strings, amber numbers/types, teal titles and muted comments in both light and dark themes. Added/removed backgrounds retain their independent diff meaning. Preserve exact source text; grammar failure must produce readable plain text. No grammar inference or syntax colour implies code validity or successful testing.

Display full relative paths and previous/next file controls. Keyboard file navigation uses Alt+Up/Down within review, avoids text inputs and preserves a focus target across file replacement. Previous/next change controls use Alt+Left/Right within code and identify shown edit regions. Disabled boundary buttons do not wrap. Counts are scoped to the visible filtered file set or rendered diff region set. Existing diff preferences, expanding, filtering and read-only history remain intact.

## Model visibility controls — 2026-10-27

Settings → Coding model catalogue includes a bounded provider-grouped checkbox list. Use existing typography/blue accent tokens, compact model/provider labels, full model IDs and truthful response-check status. Keep search separate from bulk actions; Show all / Hide all target the entire catalogue and legacy list, not only filtered rows. A global shown/total count stays visible. Unchecking removes the option from chat immediately. If it was selected, show no selected model and require an explicit replacement; preserve the draft. Empty and corrupt-preference states provide a clear route back to Settings. New unchecked models stay hidden through reload and across open windows on this device. No extra permission meaning is implied by a checked model.

## Settings visual organization — 2026-10-27

Use a1040px-wide,780px-high maximum Settings shell bounded by the viewport. Keep title and close action outside scrolling content. Sidebar categories are Appearance, Models, Providers & keys, Project access and About. Use existing white/black surfaces, Inter typography and blue selected-category treatment. At compact widths, reduce sidebar/padding while retaining category and close visibility. Keep provider rows aligned with name/code, status and edit action; collapse new-provider forms. Preserve exact model IDs beneath friendly names where they differ, avoiding duplicate identical label lines. No lengthy mixed-settings page or oversized introduction. Existing sensitive actions remain in their separately reviewed dialogs.

### Folder opening presentation

Use one compact modal with folder path, Browse, editable display name, Cancel and Open project. Keep actions visible without scrolling at the minimum supported window size. Do not expose engine stages, hashes, duplicate path reviews or mandatory review checkboxes. Opening selects the returned new chat without another modal. Show recovery wording only for a saved interrupted request. Advanced source/runtime/model scope belongs in Settings; action-specific limitations appear when the user tries that action. Preserve shared white/black themes and brand tokens.

### Conversation composer and activity

Use one rounded message surface with an expanding textarea and a compact lower toolbar. Chat is the normal mode; the separate legacy Build path is explicitly marked advanced until task-aware execution replaces its manual configuration. Model selection sits beside the circular send button. No attachment, voice or Stop controls are shown without working implementations. Chat uses Enter to send and Shift+Enter for a newline; Build retains multiline Enter and supports Ctrl/Cmd+Enter.

Live activity belongs in the conversation viewport below its messages, never inside the composer. Show a small brand-accent dot with the actual stage: preparing request, inspecting project, preparing response or reconnecting. Respect reduced motion; do not invent private reasoning or timing. Once admission is confirmed, clear only the submitted draft and display its canonical user message once. Keep Send disabled throughout generation and recovery, while allowing a separate follow-up draft during generation. Preserve that draft when the response finishes. Show recorded source inspection as a compact expandable conversation row with real paths and coverage limits. Proposed/applied files and passed/failed checks must remain distinct.


### Investigation activity

Show actual model-round reservations and tool results as compact expandable conversation rows. A reservation means prepared request data, not confirmed provider receipt. Keep file text escaped; preserve paths, real line evidence, errors and truncation in details. Refresh messages while the response runs; do not place tool status in the composer or invent private reasoning. No automatic setup dialogs in normal investigation.


### Text attachments and long paste

Use a small plus control beside Chat mode and compact filename/status chips above the textarea. Clicking a name expands a bounded escaped inline preview; no setup wizard or preview modal. Offer upload retry and remove actions without destroying the typed instruction. Unsupported/oversized inputs have explicit errors. A ready chip means locally uploaded and verified, not model-processed. Oversized paste becomes a named text attachment before truncation. Submitted attachments appear in saved chat activity; readable names replace opaque IDs in read-event titles.


## Document attachment presentation - 2026-10-28

Keep attachments above the composer controls using existing branding. The attachment picker accepts supported text/code and PDF/DOCX/XLSX/PPTX. Binary document preview uses an honest extraction notice; do not show decoded ZIP/PDF bytes or fake page thumbnails. Saved read activity exposes real document locators, extraction warnings and partial flags in the transcript using escaped text.


## Image OCR extension - 2026-10-28

Image attachments display an honest local-English-OCR notice. Transcript read evidence uses returned OCR locators and warnings; do not show binary text or imply visual analysis.


## Document search/scanned PDFs - 2026-10-28

Document-search activity displays readable regions, document/OCR locators and extraction warnings. No raw matches JSON by default. No-hit wording describes only extracted coverage; partial results explicitly avoid claims of absence.


### Attachment/submission surfaces - 2026-10-28

Pending user requests appear as flat right-aligned history content with an explicit saved-on-device/admission label. Working status remains in history; the composer holds the next draft. Drop and clipboard reuse the ordinary attachment chips. Local raster preview stays inline, bounded to 360px height; document previews retain truthful extraction limitations. Chat files opens an inline bounded panel, with a filter labelled loaded-files-only, explicit original download and inline unused-file removal confirmation. No new setup wizard or automatic modal.

### Concurrent chat state - 2026-10-29

Keep progress beside the active turn in the flat transcript, not inside the composer. The next draft remains editable, but Send stays unavailable while that chat has an active response. Show a small Stop response control only for a confirmed active turn. Switching to another chat does not replace the first chat's status. Connection indicators distinguish the local service from device network state and do not imply a model provider is reachable. Avoid duplicate controls when keyed chat components remount.

### Old-upload review - 2026-10-29

Chat files contains an optional Review old uploads action. Show eligible filenames and byte counts inline with Keep uploads and an explicit count-based confirmation. No automatic popup or background purge. After confirmation distinguish completed cleanup from pending physical deletion. Ready files and saved history remain visibly protected.

### Saved outcome presentation - 2026-10-29

Failed/stopped responses are flat, left-aligned transcript text after the corresponding request's activity, with actionable safe wording. They remain visible after reload and do not become fabricated assistant messages. An unobserved previous-host response has a factual uncertainty explanation and one scoped Stop action; never animate it as confirmed ongoing provider work or silently resend it. Keep any in-flight remote-request limitation explicit.

### Document brand specifications - 2026-10-29

Document themes are separate from desktop light/dark appearance. DA1 supports a request-owned font family, body point size, heading accent RGB and page margins; title uses the Word Title style in black, headings use named styles, and tables use a real Word grid with bold header text. No client-specific names/colors are hardcoded. Fonts are declared, not claimed to be installed or visually verified. Versioned brand/template profiles, images/logos, sophisticated header/footer design and rendered QA follow in DA2. Markdown is a readable reference and structured JSON retains supported declared formatting; neither should be presented as a pixel-accurate preview.


### Document output visual contract - 2026-10-29

Generated Word documents now align the fresh document theme's major/minor Latin fonts and accent1 with the requested creation profile, in addition to direct styles. This avoids a selected Arial brand rendering body/table text in inherited Calibri. Existing originals are not re-themed by targeted edits. The synthetic acceptance uses A4, 22 mm margins, Arial 11 pt body, black title, blue 2457C5 headings and readable table borders. This is a basic creation profile, not a complete versioned branded-template catalogue.

Page previews and successful export must remain separate from visual approval. Surface PDF page count, previewed page numbers and partial coverage; never imply all pages were checked when only ten previews are available. Original-content PDF/PNG needs the same confidentiality controls as its source. No new UI popup or settings wizard was added for this SDK slice.


### Artifact presentation contract - 2026-10-29

The artifact SDK adds no user-facing popup, setup step or technical form. Future chat output should show concise named downloadable results and preview coverage, with original/reference/export distinctions and truthful verification state. Opaque bundle identifiers, permission generations and full local storage paths belong in host diagnostics, not the normal conversation. A failed save must not be presented as a completed download. The present phase implements the underlying store only; no download/MCP/ordinary-chat export UI is claimed.


### Document job status presentation - 2026-10-29

Future chat integration should show queued/running activity inline in history and an exact-job Stop control. Keep the next draft independent from job progress. A cancelled job with execution=running is stopping/draining, not a claimed killed process. Interrupted/unobserved means the previous host ended and work was not replayed; provide deliberate new-request recovery later. Only completed persisted jobs provide output links. Journal errors must not display a successful export. No document job UI or setup popup was introduced in this SDK phase.


### MCP document interaction contract - 2026-10-29

MCP is background plumbing, not a new technical setup form. Future ordinary-chat integration should automatically bind the selected project's approved sources and permission mode. Show job progress and concise output links; never expose storage roots, permission generations or base64 files in normal conversation. Reference windows are Unicode-character based. The model can inspect actual capability limits and valid creation/edit examples instead of guessing their schema. Application settings/onboarding and chat artifact cards remain pending; this phase adds no popup or desktop UI change.


## Document evidence and controls - 2026-10-29

Use the existing light/dark branding, fonts and compact activity treatment for document jobs. Normal chat shows task state and readable outcomes rather than raw hashes/paths/receipt JSON. Per-job Stop is explicit; switching chats only stops observation. Generated outputs expose verified Save controls. Safe PNG render evidence up to the existing 1 MiB/four-megapixel client raster limit opens inline with Close preview, never an automatic modal or external URL. Larger PNGs remain downloadable. Preview viewing never automatically marks layout verified. Windows Save As appears only after the user presses Save.


## Dependency and Stop feedback - 2026-10-30

Show actual source waiting/readiness/terminal/deadline activity as compact history entries. A pending source is not a failed newly-created job. The response Stop notice distinguishes confirmed document cancellation from unconfirmed outcomes and explicitly avoids claiming native workers were killed. Preserve unrelated chat activity and drafts. Do not expose source-job/turn identities as required user inputs or present technical setup steps for these transitions.


## Goal-driven agent UX - 2026-11-04 (planned extensions)

Retain the existing Skyra Code branding file, white light-theme background, black dark-theme background and current font tokens. Jarvis retains its own branding and orb interface; do not embed a coding workspace inside Jarvis.

Primary journey: project selection -> named chat -> goal prompt. The composer keeps model, permission mode and Send/Stop controls compact. Show material clarification or concrete approval inline at the relevant action; keep provider credentials, connectors and advanced limits in Settings. Do not bring back workspace/test-profile/call-budget setup forms as a mandatory chat journey.

Use borderless assistant responses on the left and user messages on the right. Display real activity above the composer: inspecting, planning, changing files, reviewing, testing, repairing, waiting or paused. The small orb/word motion represents actual host state; respect reduced-motion preferences. Do not show fabricated thinking duration or private reasoning.

Progressive disclosure: concise plan and current step by default; expand to files read/changed, per-file diffs, command exit codes, test results and evidence. Proposed, approved, applied and tested changes are visually distinct. Success copy names verified acceptance and remaining limits. Failed/incomplete work is never green success. Avoid separate technical cards for every event.

Each chat shows its own running/waiting/failed indicator when offscreen. Switching chats preserves drafts and running work. Stop targets the selected task, with clear pending-cancellation semantics. A separate stop-all control, if introduced, requires explicit scope and must not silently cancel unrelated chats.


## 2026-11-05 — Failure-feedback requirements

Reported test diagnostics use a collapsed inline disclosure within change verification, with existing typography/color tokens. Show relative file:line and recognized compiler code, clear untrusted/limited-coverage copy, and no raw-log card, modal, retry or apply action. Existing light/white and dark/black themes are retained.


## 2026-11-05 — Independently verified revision snapshots

The existing inline verification review explains when a revision starts from a fresh copy and preserves earlier snapshots. Native consent remains unchecked by default. No additional setup wizard, modal, reset button or automatic retry/apply control is added.


## 2026-11-05 — Reviewed project-file delivery

Verified proposals expose an inline Review project-file delivery control. The review identifies the file, baseline requirement, original backup, permission grant and current Ask/full behavior. Consent starts unchecked. Accepted delivery shows its own queued/approval/cancelled/delivered/reconciliation status and whether the delivered file still matches the tested version. No popup or additional wizard is introduced. Existing white/black themes and branding tokens are retained.


## 2026-11-05 — Verified source-effect recovery

Source reconciliation exposes an inline Inspect delivery recovery action. The observed classification and original attempt state are explicit, with an unchecked acknowledgement before recording metadata. Blocked evidence has no force option. Lost recovery responses use a separate saved intent with lookup/retry-same/withdraw. Recovered source and baseline outcomes have distinct labels. Historical proposals use Proposed replacement without a persistent not-applied claim that could contradict later delivery.


### Goal history presentation (2026-11-05)
Retain the existing light/dark branding and plain conversation layout. Automated goal instructions use the Skyra/assistant side and the label “Goal instruction”, rather than masquerading as messages typed by the owner. Goal events have compact validated summaries; approval payloads, original context and internal hashes are not raw expandable UI details. Invalid known records show a neutral unavailable result. This phase adds no setup wizard; an inline goal approval/progress/control surface is still planned.


### Inline goal interaction (2026-11-05)
Use a collapsible Project goals section in the conversation area, with plain rows and existing Skyra typography/light-dark tokens. Review uses the composer-selected model and one unchecked consent control, not a new setup wizard or model/budget form. Show reserved rounds/calls, state, dispatch deadline and unverified acceptance. Keep the header visible during internal scrolling, constrain expanded height in compact windows, preserve the composer and restore summary focus after explicit actions. Do not expose raw approval hashes, key slots or stored recovery payloads.


### Goal proof presentation (2026-11-05)
Within the existing collapsible goal section, show short per-change proof and delivery summaries without raw IDs or diagnostic payloads. Keep “Acceptance unverified” visible even when protected snapshot checks pass. Distinguish historical recorded delivery from current source; report later source edits and reconciliation needs plainly. Direct owners to the existing file-change review rather than adding a second approval panel or source-write shortcut.


### Failure investigation interaction (2026-11-05)
Offer a plain inline Review failure investigation action only for a single failed change with remaining rounds. Use the original goal model, not a new model/settings form. Show remaining calls, one unchecked consent control and explicit investigation/cancel actions. Preserve and reconcile unknown approvals across reload, with no automatic resend. Stop can close an uncertain same-run continuation. Hide private failure records and hashes in chat history; label their saved activity without raw technical payloads.


### Owner outcome acceptance (2026-11-05)
Use inline Project goals outcome review, with separate unchecked criterion acknowledgments and final owner acceptance. Hide normal Resume/Stop actions after acceptance. Show historical acceptance and evidence drift separately. Recover interrupted acceptance through the existing saved-intent UI; no setup popup or additional wizard.


### Native document rendering recovery (2026-11-05)
Document conversion and preview status retain their existing chat presentation; no additional setup popup was added. A completed renderer receipt stays visually unverified until separately reviewed. Two generated fixture page images were inspected for readable headings, styling, table flow and clipping.


### Approved investigation recovery (2026-11-05)
Existing Project goals status follows ready-to-continue work with GET polling so host recovery becomes visible without a user click. No new popup, permission wizard or automatic mutation request was added. Paused/stopped/uncertain goals keep their existing controls and recovery guidance.


### Owner-approved automatic failure investigation (2026-11-05)
Keep automatic-investigation review inline within Project goals, unchecked by default. Show the original model, remaining-call ceiling, deadline and separate test/write permissions. Provide Turn off automatic investigation and durable recovery for lost enable/revoke responses. Stop this goal remains available for uncertain policy operations. Policy history uses a compact neutral activity summary without private receipts or raw hashes.


### Scoped correction verification (2026-11-06)
Keep correction-check consent separate from automatic investigation consent, inline in Project goals. Show the fixed profile, proposal limit, deadline, registered-worker requirement and current-Windows-account/no-OS-sandbox disclosure. Consent starts unchecked and resets when another review is opened. Enable/revoke use the shared durable intent journal, including unknown-response lookup and Stop. No setup popup or new project-selection flow was added. Registered checks can be revoked without granting or revoking source delivery.
