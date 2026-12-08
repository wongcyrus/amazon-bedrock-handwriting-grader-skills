---
name: handwriting-grading
description: >-
  Guides preparation and human review of scanned handwriting grading with
  Amazon Bedrock through Strands. Use for exam configuration, input validation,
  mandatory task decisions, rubric and bounding-box review, grading review,
  reports, or safe planning
  of student-score distribution. Does not provide a general OCR service or
  authorize automated grading or email.
version: 3
---

# Human-reviewed handwriting grading with Amazon Bedrock

## Mandatory task decisions

**Core stages are mandatory and cannot be skipped. Add-on tasks must be offered,
but their execution can be explicitly declined.**

At start/resume, show the core stages and add-on checklist below in plain language,
including current approvals and recorded decisions. Do not offer skip for core
stages or applicable safety gates. Explain the required action or ask which
supported route to use, such as rubric import versus extraction. If the user
declines a required action or its cost, pause or stop; do not continue past it.

Use grouped add-on menus, not a skip question at every step. Announce and carry
out required stages subject to their gates; ask a route question only when the
supported route is genuinely unresolved, never whether to skip the stage.
Offer extras together through the available structured question tool at four
milestones: preparation (printing, attendance setup, fact-checking), before score
review (grouping), after score approval (outputs), and finish (retention).
Explain purpose, offline/paid status and prerequisites in the menu.
Wait for an explicit menu response; do not preselect proceed or infer skip from
silence, "next step", a default, an existing artifact or missing configuration.
For multi-select menus, say "Select the extras you want; submitting declines the
other listed extras." Only an explicit submission has that meaning.
Reuse recorded decisions on resume; do not ask settled questions again or turn
missed earlier extras into a mandatory catch-up questionnaire. Unresolved extras
do not block unrelated core work or completion of a narrowly scoped request.
For valid existing outputs, offer reuse; never rerun approved work for a checklist.

Record each actual decision and reuse it on resume. A bulk "skip remaining tasks"
applies only to listed selectable add-ons, never core stages or applicable gates.
After listing exactly which add-ons it covers, record the menu decisions once.
Explain unmet prerequisites instead of silently dropping dependent tasks.
If AI feedback is declined, mark dependent Word/PPT and infographics unavailable
unless current approved analysis can be reused. Do not start a chain of extra
skip questions or invent a teacher decision for blocked dependencies.
Never skip required identity checks, human approvals or safety gates to continue.
Selecting proceed is not paid consent, approval, email dispatch or deletion
permission; all separate gates remain mandatory.

Before calling the workflow complete, show core stages as complete/current,
blocked or pending, never skipped. Show add-ons as completed, explicitly skipped,
blocked or undecided, with reasons and pending decisions. Unresolved required
work means the workflow is paused, not complete. For a narrowly scoped request,
report only that stage complete; its prerequisites still cannot be bypassed.

## Non-skippable core stages

Reuse valid current evidence rather than repeating completed work; reuse is not
skipping. These requirements apply to the requested stage and its dependencies.

The overall pass rule defaults to **40% of the approved total marks, with equality
passing (`>=`)**. State this default; do not make entering a threshold another
mandatory question. An explicit exam pass policy overrides it; settle overrides
before approvals. Per-question thresholds remain opt-in, not inferred.

| Core stage | Required action |
|---|---|
| Input validation | Validate the relevant configuration, roster, scans and input consistency before dependent work; run preflight before region preparation. |
| Rubric preparation and approval | Choose offline XLSX import or paid DOCX extraction; the teacher must review every question, criterion and maximum and approve the rubric. |
| Region setup and approval | Choose manual boxes or paid layout suggestions; the teacher must review every page and box and approve regions. |
| Metadata identity gate | Check all students' metadata first; every ID must be readable, unique and match the present roster before processing answers. |
| Grading | Use supported grading/recovery and preserve checkpoints; an incomplete run is not completed grading. |
| Human score review and approval | The teacher reviews every identity, answer, mark and exception, resolves unscored items, then explicitly approves scores before score-dependent reports or distribution. |

| Conditional gate | When it is non-skippable |
|---|---|
| Attendance review and approval | Whenever attendance is configured; do not remove configured attendance to bypass its approval. |
| AI analysis review and approval | Before using generated analysis in reports or distribution; declining review blocks those uses. |
| Paid-stage preview and cost consent | Before every paid stage, including selected add-ons and recovery. No consent means pause, not implicit authorization. |
| Email review and dispatch consent | Before sending: exact preview, human approval and separate dispatch authorization. |
| Cleanup backup and deletion consent | Before deletion: review the exact plan, verify the required backup and obtain separate authorization. |

## Prerequisites

Use Python 3.11+ in this independent Amazon Bedrock checkout.
Prefer `uv sync --frozen`, then `uv run handwriting-grader`; alternatively install
with `python -m pip install -e .` in an activated environment.
The actual model integration uses pinned `strands-agents==1.67.0` and
**Strands `BedrockModel` for generative text/image input**, not direct SDK calls wrapped by
a workflow. Titan embeddings use boto3 `InvokeModel` inside actual deterministic
bounded Strands tool execution, not Converse or an autonomous agent.
Stability image generation also uses bounded Strands `@tool.stream` execution.
Managed AgentCore Web Answer uses actual Strands `MCPClient`.
Deterministic Python gate wrappers do not make separate model-driven
orchestration calls. See [configuration](../../../docs/model-configuration-and-caching.md).

Use the repository's Python tools, not original notebooks or another checkout.
No AWS infrastructure deployment is required: CLI/browser/files are local,
authorized inference is in Amazon Bedrock. `pypdfium2` renders PDFs cross-platform;
LibreOffice is needed only for optional DOCX answer-sheet conversion.
Quote exam/model paths; relative paths within exam YAML resolve from its directory.

## Reuse-first execution contract

Default to **running the existing skill, not developing a replacement**.
"Grade this exam", "next step", "do it" and "you are the skill tester" are
workflow requests, not permission to rewrite the implementation.

Before proposing or executing a stage:

1. Read the existing index and run `workflow-plan --exam /private/exam.yaml
   --json`. Use `capabilities --json` for the installed command/flag surface.
   Read its linked reference, inspect the current inputs/approvals/checkpoints,
   and check the installed `handwriting-grader COMMAND --help`.
2. Locate the existing handler in
   [the CLI](../../../src/handwriting_grader/cli.py) and follow its existing
   helpers when behavior is uncertain. Reuse those commands, validators,
   editors and report builders; do not recreate their behavior in a script.
3. Explain the current stage, its unresolved choice/gate and the next supported
   command. Reuse valid existing artifacts and decisions instead of starting
   another run, extracting again or inventing a new flow.

**Separate instruction repair from implementation repair.** A request to
"update/fix the skills" authorizes correcting skill guidance; it is not blanket
permission to rewrite runtime code, add a stage or upgrade Strands. If a real
implementation defect prevents the supported flow, explain the existing code
path and smallest proposed repair, obtain explicit bounded source-change
authorization, then patch and offline-test that path. Do not build a parallel
implementation, new orchestration framework or inference wrapper.

If a requested capability is missing, disclose it and offer the existing
supported/manual route. In particular, `grade` already combines identity OCR
and grading; there is no standalone OCR-review or paid diagnostic CLI, and
K3.1 is layout-only, not an answer cross-check stage. Do not create these during
a skill test. Cost consent and human review do not authorize implementation
changes. Preserve earlier code changes, original outputs and approvals.

## Required task checklist

These are selectable add-ons: offering each is mandatory, execution is not.
The core stages and applicable gates above are not part of this skip menu.

**Assume the teacher does not know which options exist.** Explain them
proactively in plain language; never wait for "what about embeddings?" or
"how about image generation?". A technical capability list or configuration
default is not an offered choice.

At the start/resume, give a short roadmap of the required flow. Offer the rows
together in the milestone menus above using the available structured question
tool, not a questionnaire repeated per step. Explain purpose, offline/paid status,
prerequisites and what changes; expand model/pricing details for a selected paid
preview. Do not require the user to know commands or model IDs.

| Selectable add-on | Required decision and checkpoint |
|---|---|
| Printable answer sheets | Before preparation: generate personalized sheets offline before scans, or skip printing. |
| Reviewed attendance | Before preparation: prepare/review an attendance list, or explicitly use the full roster without attendance. Configured attendance still needs current approval. |
| Cited rubric fact-checking | Before rubric approval: preview paid Web Answer cited verification, or skip verification; human rubric review remains required. |
| Answer grouping | After grading, before score review: No grouping; free word-overlap grouping; or paid meaning-based grouping (**embeddings**) to help review similar answers. |
| Standard reports | After score approval: generate offline marked PDFs/scorebooks, or skip. |
| Statistics and plots | After score approval: generate offline cohort/class/question statistics, or skip. |
| AI feedback | After score approval: preview paid feedback/misconception analysis with separate human review, or skip. |
| Word/PPT reports | Offer after score approval: generate offline teacher DOCX/class PPTX after analysis approval, or skip. |
| Visual infographics | Offer after score approval. After analysis approval, before Office reports: text-only (skip visuals), new paid image generation, or offline reuse of verified images; explain the teaching purpose. |
| Moodle/LMS export | After score approval: prepare offline LMS PDFs/CSV/ZIP with the required source files, or skip. |
| Email distribution | After score approval: prepare exact recipients/attachments for separate review and dispatch consent, or skip. |
| Retention/archive/cleanup | At finish: keep outputs (skip cleanup), preview archive, or preview cleanup; backup checks and deletion consent remain separate. |

Use novice-friendly questions, for example:
"Would you like similar answers grouped for easier review: no grouping, free
word matching, or paid meaning-based grouping? Grouping does not approve or
change marks." And: "Would you like a text-only presentation or visual
infographics showing concepts and teaching actions? New image generation
costs extra; reusing verified existing images is offline."

**Use grouped add-on menus; do not silently skip or enable them.**
Defer unanswered extras without blocking unrelated core work.
"Next step" is not a yes/no answer to an unoffered task. Offline/free execution
still requires a decision, and the lexical default does not mean the user declined
embeddings. Selecting AI analysis or Word/PPT does not select infographics.
A choice selects a branch; paid execution still needs its own exact preview
and separate data/cost consent, and email/deletion keep their separate gates.

Record each relevant branch as `undecided`, `selected`, `skipped`, or
`not applicable` with its reason in existing private session/index guidance,
using `record-choice --exam /private/exam.yaml --option grouping --selection
semantic --reason "Explicit teacher decision" --confirm-choice` after the actual
decision. Use only values emitted by `workflow-plan`; do not invent choices.
The private `workflow-choices.json` is a decision/history artifact, not a new
exam configuration, approval or workflow framework. Completion/failure
is separate from selection. Explicit "skip all optional steps" is a valid
choice after the exact covered tasks have been shown.
Reuse valid explicit decisions on resume; do not repeatedly ask settled questions
or infer a decline from silence. A desired later-stage
option can be selected now but must wait for its prerequisites.
These are assistant interaction requirements, not a claim that the CLI
implements an optional-choice wizard or records human approval. The planner
emits grouped milestone advice, not a list of blocking questions. Missing
historical choices remain undecided; record only known explicit decisions,
not guesses from artifacts or a mandatory catch-up questionnaire.
For attendance and any task without a supported option, record the actual decision
in the existing private session/index; never invent `record-choice` values.
Missing configuration means blocked, not skipped or automatically not applicable.

## Mandatory CLI-only paid execution

**Every paid model operation must use a documented `handwriting-grader` CLI
command from this checkout.** This includes diagnostics, synthetic-image tests,
recovery and comparisons, not only student grading. Use
`uv run handwriting-grader` or the installed `.venv/bin/handwriting-grader`.

- **Never write or run an ad hoc inference wrapper.** Do not use `python -c`,
  `runpy`, notebooks, monkey-patching, direct `BedrockClient`/`BedrockModel`
  construction, raw SDK inference or AWS Runtime CLI calls as an alternative.
  Using Strands inside custom code does not make it a skill/CLI execution.
- **Cost consent does not waive this CLI-only boundary.** Consent authorizes
  the reviewed supported command, data and bounds, not an undocumented
  diagnostic script or another inference path.
- **If no documented CLI command supports the required operation, stop.**
  Explain the missing capability and inspect existing private error journals
  and read-only AWS metadata. Do not invent a diagnostic command or send a
  trial request to discover an error. Repository changes need explicit user
  authorization and offline validation before a new first-class CLI feature
  can be used; skill-only execution is not permission to implement a workaround.
- Read-only AWS control-plane and Price List API queries remain allowed.
  Offline local code may inspect files, calculate costs, copy reviewed inputs
  and maintain the teacher index. It must not invoke models, fabricate approval,
  mark pages reviewed or replace genuine model output with assistant boxes.
- State provenance honestly: identify the exact CLI command/model for model
  outputs, and label assistant-authored offline rubrics/drafts as such.
  Never describe assistant-prepared content as a model result.

## Scope and availability

Supported generative text/image calls cover layout, rubric extraction, student
metadata, grading, moderation, analytics and feedback through Strands.
Offline lexical grouping, answer sheets, reports, statistics, exports, cleanup
and optional gated email remain. Formatting/cache coverage differs from the
historical notebooks.

Embeddings are optional and limited to `amazon.titan-embed-text-v2:0`; offline
lexical grouping remains the default. Cited rubric fact-checking uses a
pre-existing IAM-authenticated AgentCore Gateway WebAnswer target, not Browser
or third-party search; no provisioning is performed.
Optional image generation/infographics have two explicitly selected backends.
Prefer ACTIVE `us.stability.stable-image-control-sketch-v1:0` with us-east-1 entry
and reviewed us-east-1/us-east-2/us-west-2 destinations. It uses a locally rendered
960x640 aggregate-score chart as a reference, never a student scan or arbitrary
uploaded image. References are deterministic local artifacts, **not model output**;
their hashes bind the consent preview and are preserved separately.
Legacy `stability.stable-image-core-v1:1` in us-west-2 remains text-to-image one PNG,
fixed 3:2 aspect ratio and standard pricing quality through bounded Strands tools.
Core is **LEGACY since 2026-11-09**, scheduled **EOL 2027-05-09T08:00Z**.
It is explicit opt-in, never a core-grader default or a new active-model
recommendation. Existing access may be required; control-plane
authorization/entitlement does not establish legacy eligibility.
AWS rejects Core accounts without usage in the preceding **30 days**, even when
metadata says AVAILABLE. Do not retry that ResourceNotFoundException.
For Control Sketch, the adapter checks the exact live US profile, ACTIVE lifecycle,
authorization, entitlement and regional availability before every request.
Review and authorize third-party terms separately: the CLI calls no
agreement/subscription APIs, but model use can still bind the account to terms.
Review the preview and recheck lifecycle/access. No alternative third-party
generative provider was verified; do not add a fallback or assume access past EOL.
Arbitrary image editing/reference images and arbitrary image models are unsupported;
only the internally rendered aggregate-chart reference is allowed for Control Sketch.
No direct SDK fallback, external image skill, alternate provider or notebook may
bypass these adapter-specific boundaries. Configuration or `--confirm-cost` does
not enable other image models/features. Stop and explain an unavailable feature.

## Safety and provider boundary

- Scans, rosters, feedback, output, caches and journals contain student data.
  Never commit, disclose, overwrite or delete them without appropriate authority.
- Never infer approval from a file, model response, passing test or saved edit.
  Executable stages enforce gates; skill text alone is not enforcement.
- Configure `amazon_bedrock: {region: us-east-1}` with optional `profile`.
  The standard setup pins all core stages to `moonshotai.kimi-k2.5` and optional
  embeddings to `amazon.titan-embed-text-v2:0` in that region. Keep Web Answer's
  Gateway in `us-east-1` (managed geographic cross-region processing still applies).
  Core uses a separate explicit `us-west-2` image configuration; Control Sketch uses
  a separate `us-east-1` configuration with the exact reviewed US inference profile.
  Core is unavailable in `us-east-1`. Never switch models or regions automatically,
  or change the main region to enable images.
  Use the AWS default credential chain with IAM roles/Identity Center; `AWS_PROFILE`
  can select a profile. Never put access keys in YAML or command history.
- Stage values are exact Amazon Bedrock model IDs, not deployment aliases:
  pinned default `moonshotai.kimi-k2.5`; reviewed manual vision override `qwen.qwen3-vl-235b-a22b`;
  `zai.glm-5` is **text-only moderation/analytics**, never image input.
  Native strict JSON differs: Qwen VL lacks Amazon Bedrock strict JSON support.
  Local schema/range checks and teacher review are always required.
- Optional **layout comparison only**: exact `us.moonshotai.kimi-k3.1`
  (Kimi K3.1 Pro - Highspeed), with `us-east-1` entry and explicitly reviewed
  `us-east-1`, `us-east-2`, `us-west-2` destinations. This is not a new default
  or general grading override. Read [configuration](references/configuration.md)
  before preparing a separate run. Direct base IDs, global/India profiles, K3
  substitution and automatic fallback are blocked. The adapter rechecks the
  live profile before every request, uses image-first single-turn Converse
  through Strands, and does not replay reasoning. No automatic repair/retry.
  K3.1 Converse rejects `temperature`; layout omits it and explicit caller
  settings fail locally. Service-default sampling applies, not temperature zero.
- AI commands use `--model-config /private/config.yaml --region us-east-1`.
  The endpoint is derived as `https://bedrock-runtime.us-east-1.amazonaws.com`;
  normal onboarding needs no endpoint or API-version flags.
- `discover-models --region us-east-1 [--write-config NEW_PATH]` and
  `discover-bedrock --region us-east-1 [--profile existing]` are control-plane
  only; config generation refuses overwrite. Discovery is not inference,
  price verification, a quota test or permission to send work.
  Setup-account Kimi availability/entitlement/authorization was checked; no
  inference, handwriting accuracy or speed was tested.
- Follow [pricing](references/pricing.md): **query the official AWS Price List API
  first**, preferring the official Python SDK (`boto3`) with existing credentials.
  Use AWS CLI only when the SDK is unavailable or cannot support the needed
  read-only operation; explain the fallback. SDK pricing/control-plane queries
  are allowed, but do not bypass the CLI-only paid-inference boundary.
  Do not ask the user to
  look up public rates or supply pricing evidence. Review the returned exact-model,
  region, runtime, tier and unit dimensions yourself; website lookup is a fallback,
  not the default. Distinguish API access errors, missing catalog dimensions and
  local validator limitations. An absent cache price is not zero. This adapter
  disables explicit native cache controls; for models without automatic caching,
  reviewed `prompt_caching: disabled` provenance permits input/output-only rates
  without inventing a cache price. Kimi K3.1 has **implicit prompt caching**:
  disabling explicit controls does not disable it. Require `input`, `cached`,
  `output`, `cache_write` rates and profile-bound `prompt_caching: implicit`
  evidence with `cache_write_ttl: 30m`; never apply the disabled-cache exception.
  Missing read/write usage remains UNPRICED. Disclose default max reasoning
  and the application's 8192-output-token/3 MB-image caps, not claimed model limits.
  Privately record actual reviewed
  per-exact-generative-model `input`, `output` (plus `cached` unless native prompt
  caching is explicitly disabled in provenance) and same-model `pricing_sources`
  with today's timezone-bearing UTC verification, matching canonical endpoint,
  region, USD/unit and official source. Missing/stale/mismatched evidence blocks
  paid calls. Never fabricate rates/timestamps or borrow another provider's prices.
  Exact Titan V2 needs input-only reviewed pricing with the same-day provenance.
  Web Answer additionally needs top-level `web_answer_pricing: {request: ...}` and
  `web_answer_pricing_source` with manual same-day UTC verification, matching
  Gateway URL/tool/region, USD per Web Answer request and the official
  `https://aws.amazon.com/bedrock/agentcore/pricing/` source.
  Web Answer/Gateway charges are separate; request-price estimates exclude Gateway
  infrastructure/transport charges and are not invoices. There is no separately
  priced synthesis model from our application. Image generation needs per-image
  reviewed pricing and matching image provenance. No new paid or
  infrastructure resources are authorized or provisioned.
- Before **every paid stage**, preview target/model/region, transferred data,
  request estimate/bounds and verified rates, then obtain explicit data/cost consent
  before `--confirm-cost`. Discovery, pricing, caching and model decisions never
  grant approval. Separate consent applies to recovery and child runs.
- Bounded transport retries can still incur charges on failures. Never write blind
  Python retry loops. Offer manual review, quota investigation or separately
  consented targeted recovery. `cost-report` is offline; disclose unpriced usage
  and unlogged retry/failed-response limits. Unknown cost is UNPRICED/null, not zero.
  AWS billing is authoritative, not the local journal.
- Review institutional data-transfer, region and retention policy independently.
  Keep local bearer-token browser URLs private and stop servers after review.

## Teacher output index

Maintain a teacher-friendly `index.html` in configured `exam.output_dir`.
Use `build-index --exam /private/exam.yaml` after each stage/decision/failure;
it prints the absolute file URL and refreshes only the managed section.
`record-choice` also refreshes it. These commands never grade, approve or send.
Use matching `--run CHILD` for an isolated child index and decision journal.
It opens locally without internet/server; provide plain-language descriptions and
relative clickable links. This is assistant-maintained guidance, not a CLI
completion marker or approval record. Once the exam/output location is settled,
initialize it before the first stage. Refresh it when resuming and after every
stage, explicit decision, failure, archive or cleanup, before presenting the
outcome. Index maintenance is separate from read-only CLI previews; never claim
that those commands write the index. Link it and explain it can be opened in a browser. If writing fails,
disclose that and give direct artifact links without hiding stage failures.

**Persistent workflow ledger, not a fresh free-flow plan on every run.**
Read the existing index before choosing the next step, then reconcile its
summary with current configuration, artifacts and hash-bound approvals.
Resume the recorded agreed flow; do not invent a different sequence on each
invocation. The index preserves navigation and explicit decisions, while
underlying evidence remains the source of truth for completion and approval.

Keep the same four sections and stage order across refreshes:

| Index section | Required content |
|---|---|
| Current deliverables | Recommended current files, purpose, review warnings and verified relative links; show pending when none exist |
| Workflow ledger | Preparation/attendance -> rubric -> regions -> grading/recovery -> grouping/score review -> reports/statistics -> AI analysis/review -> Word/PPT/infographics -> export/email -> retention |
| Decisions and next step | Recorded select/skip choices, unresolved questions, current blocking gate and the next supported command or human action |
| Run history and costs | Original/child/alternative run context, preserved superseded/failed attempts, actual UTC update time and links to existing cost evidence; unknown charges stay UNPRICED |

- Keep every stage visible, including skipped, blocked and not-applicable
  branches. Do not remove or reorder rows because an option was not selected
  or a stage failed. Explain the stage's purpose in plain language.
- For each stage, show required/optional status, branch selection
  (`undecided`, `selected`, `skipped`, or `not applicable`), execution status,
  evidence links, human-approval status and the unresolved prerequisite/gate.
  Keep selection, execution, human approval and paid consent separate.
  Explicitly include embeddings and infographics even before they are ready.
- Preserve valid recorded choices, their reason and the explicit user decision
  supporting them. A refresh must not reset choices to defaults or infer new
  ones from files. Change the agreed plan only after an explicit user decision;
  record the change and reason in the run history instead of erasing the old plan.
- Revalidate evidence on resume. Changed inputs or stale approvals block the
  affected stages; keep the chosen branch and explain what must be reviewed
  again. Failure is not permission to rerun, switch models or rebuild the flow.
  Offer only existing supported recovery/manual routes.
- Record the next supported command or human action before pausing. Use the
  existing CLI help/references, not proposed or invented commands. "Next step"
  resumes that checkpoint; unresolved optional choices, current price review,
  separate paid consent and human approval still require their own gates.
  Do not treat an index entry as authorization to invoke, approve, email or delete.
- If the index is missing, reconstruct the summary from verified artifacts and
  explicit known decisions, leaving unknown choices `undecided`. Never fabricate
  a previous decision, approval or successful stage. Append meaningful changes,
  not a new history entry for every unchanged reopen.

- Inspect actual files, completion manifests and **current hash-bound approvals**.
  Presence alone never proves approval, correctness, freshness or sharing permission.
  Mark partial, failed, stale, unverified, superseded and unavailable artifacts.
  Never link absent outputs as though they exist.
- Start with recommended current deliverables, group other outputs by stage,
  describe purpose/review warnings/run context and distinguish child/alternative/
  manually modified artifacts. Include reviews/reports/analysis/distribution/cost
  summaries when present. Link folders rather than enumerating student identities.
  The index and every linked file remain private.
- Keep HTML self-contained, accessible and script/external-resource free. Escape
  text/attributes and URL-encode relative link path components.
  Maintain only the single unambiguous managed section delimited by
  `<!-- handwriting-grading:index:start -->` and
  `<!-- handwriting-grading:index:end -->`; preserve user content outside it.
  Create an index if absent. Never overwrite an unmanaged/ambiguous index;
  obtain permission before modification or an alternate index.
  Preserve user text in an earlier managed Markdown index, marking only its
  managed section superseded with the HTML link; never alter unmanaged Markdown.
- Recheck links after cleanup. Never modify underlying outputs, approvals or
  manifests, start paid requests, retry, email or delete data just to build an index.

## Optional agent execution guard

The repository's `.github/hooks/handwriting-grading.json` is **opt-in**, not
enabled by this task. With the installed virtualenv and trusted repository,
launch Copilot with `HANDWRITING_SKILL_MODE=run` and
`HANDWRITING_SKILL_WRITE_ROOTS` set to a JSON array of explicitly allowed private
directories, for example `["/private/exam"]`. The `guard-tool` hook checks actual
CLI arguments against the installed parser, denies ad hoc execution and runtime
edits, and asks for approval on confirmation/choice commands. Use native read
tools for inspection; arbitrary shell utilities/notebooks are not allowlisted.
Never self-disable the guard to work around a blocked skill stage.

Keep development separate: source repairs need the user's bounded authorization
outside this opt-in execution mode. The hook is not a sandbox, cannot prove a
skill was loaded or that human consent occurred, and may be disabled; this
Copilot build permits a timed-out hook call to proceed. Existing model gates
and institutional/tool-permission controls remain necessary.

## Prepare or resume an exam

1. Read the existing index first, then inspect exam/model configuration,
   approvals, manifests, checkpoint and output artifacts before choosing a stage.
   Reuse valid known decisions;
   ask only for unresolved choices. A saved file is not proof of completion.
   Read [configuration](references/configuration.md). Settle roster, optional
   attendance, scans/shared layout, rubric, output and explicit pass policy before
   approvals. Keep the original checkout and historical run evidence unchanged.
2. Use a new private copy of the root [model template](../../../model-config.yaml.template)
   when needed; no cloud setup is required for offline stages. Never rewrite a
   configuration bound to existing approvals. Discovery is optional control-plane
   metadata, not consent or inference validation.
3. Include printable [answer sheets](references/answer-sheets.md) in the
   preparation menu, which can precede scans.
4. Run `handwriting-grader preflight --exam /private/exam.yaml`.
   It is offline/read-only, not credential, model access, scan-order or approval
   verification. Review/approve configured attendance separately via
   [attendance](references/attendance.md).
5. There is **no required scan-marker stage or heuristic orientation/order check**.
   Before provider calls, bounded offline scanner registration compares each page
   to the approved layout; uncertainty stops with page/script details. Preserve raw
   pages, registered pages and hash-bound evidence; never reorder scans. Source corrections need a fresh output directory,
   preparation, review and approvals. Missing approval-bound images require an
   explicit verified-backup recovery decision, not silent regeneration.
6. Read [grading](references/grading.md). Import structured XLSX with `import-rubric`,
   or preview/consent to DOCX `extract-rubric`. Teacher reviews every question,
   criterion and maximum, then `approve-rubric --confirm-reviewed`.
   Include cited verification in the preparation menu before rubric approval.
   `verify-rubric` previews without network; separately consent with
   `--confirm-cost` after reviewing Web Answer pricing. One WebAnswer MCP call per
   rubric question; the managed service internally performs multiple searches and
   model synthesis, with no extra `BedrockModel` call from our application.
   Queries are 1..30000 characters of rubric/question material, no student data.
   Preserve all structured answer blocks, citations and source URLs in
   DOCX/XLSX/manifest. Sources may be missing/inaccurate: human review is mandatory;
   verification cannot approve. Configure `agentcore_web_answer` with
   `tool_name: TARGET___WebAnswer`, `max_queries: 20` and no `max_results`.
   Only us-east-1 entry region is currently supported, matching Bedrock;
   processing uses geographic cross-region inference within the supported
   geography, not a strictly in-region guarantee.
7. Read [regions](references/regions.md). `prepare-regions` renders pages;
   Resolve the manual/paid layout decision first. `suggest-regions` is paid and
   needs finalized rubric IDs plus separate preview/consent. Local manual drawing
   is always possible.
   **Start `handwriting-grader review-regions --exam /private/exam.yaml` yourself**
   to serve the interactive local browser editor. Verify it responds and give
   the teacher its complete private localhost URL, including the fragment token.
   Keep it running while the teacher edits. Explain dragging/resizing boxes,
   **Save and mark reviewed** on every page, then **Approve all regions**.
   Do not substitute static HTML, image previews, `xdg-open` or chat confirmation
   for this interactive workflow. An offline/manual alternative is only for an
   explicit teacher request or a disclosed server limitation.
   Recheck hash-bound approval after the teacher finishes, then stop the server.
   Every page and box (ID/NAME/CLASS/questions) needs human review; spatial model
   suggestions and assistant-prepared boxes are not approval.

## Grade, recover and review

Preview `grade --exam /private/exam.yaml --model-config /private/config.yaml
--region us-east-1`, verify current prices and obtain consent before `--confirm-cost`.
Both `grade` and `workflow-grade` retain deterministic approval gates;
`--orchestrator strands` is the only supported selector.
**every generative grading call is through Strands `BedrockModel`**.
Models never approve attendance, rubrics, regions, scores, analysis or email.

**ALL-script metadata-only identity gate:** after approved regions, extract
every student's ID/CLASS/NAME metadata without scanning or grading any answers.
IDs must be complete, nonempty, unique and cover the expected **PRESENT roster
exactly** (full roster without attendance). Preserve leading zeroes; roster order
is not required. Only a pass automatically continues to answers.
Failure stops with private `grading/id-check.json`, exact 1-based source PDF page
and script diagnostics, an incomplete metadata checkpoint and **no completed
review workbook**. Tell the teacher which pages to inspect. Diagnostics are not
approval; roster consistency cannot prove identity or other page order/completeness.

Every recovery validates the same identity invariant: metadata-first originals
recheck all IDs before answers, re-extracting only missing/invalid saved metadata
after separately consented preview and bypassing known-rejected cache entries.
Child regrading validates current human-approved parent identity lineage rather
than new raw-OCR guesses and requires fresh child identity/score review.
Never use retry/resume to skip this gate or to overwrite source evidence.

- Batch means synchronous image groups, not hosted asynchronous batch inference.
  Application cap is 20 images (six metadata scripts for three fields).
  Model/service image bytes, payload, context, output and quota limits apply; no
  whole-cohort consistency, exact OCR, runtime or savings guarantee is made.
  Metadata batch errors stop, not paid single-field fallback.
- Item mode grades crops then text-moderates; diagrams require human image review.
  Local blank filtering and roster candidates are fallible.
- Inspect failed counts/questions/error types immediately. Preview separately
  consented `resume-grading`, `retry-grading`, `retry-failed-batches` or isolated
  `regrade` only where supported. Do not retry content-policy blocks blindly or
  bypass filtering. Offer manual marking/export for failures; preserve checkpoints,
  review history and approvals. Never remove a live lock.
- `cluster-answers` / editor grouping default to offline lexical.
  **Ask the grouping choice first**, before opening score review or treating
  this default as the teacher's decision. Explain embeddings as meaning-based
  grouping, not a prerequisite for grading. For no grouping, use the editor's
  ungrouped view; free word-overlap grouping is in `review-grading`.
  `cluster-answers` without embedding flags only explains that availability;
  it does not write a new lexical grouping artifact.
  `cluster-answers --preview-embedding --exam /private/exam.yaml
  --model-config /private/config.yaml` shows the exact target/model/request upper
  bound and review revision. Paid execution requires `--confirm-cost --revision
  EXACT_PREVIEW_REVISION`; precomputed results are immutable and review-revision,
  configuration and cache bound. See [configuration](references/configuration.md).
  `review-grading --confirm-cost` enables lazy optional paid embedding tools;
  opening the editor does not call AWS. Input is bounded to 8192 UTF-8 bytes,
  with no tokenizer or silent truncation.
- In `review-grading`, inspect every identity, answer image, transcription,
  reasoning, flag and mark. Corrected/failed/flagged answers require manual marks.
  Review all rows before explicit approval. `Alt+S` shows status, `Ctrl+Enter`
  confirms question review, `Alt+A` approves only after complete human review.
  Group marks/similarity suggestions are unreviewed drafts, never approval.
  Close external spreadsheet editors; preserve review-history backups.
  `check-grading-review` is diagnostic, not human approval.

## Post-approval options

Proactively explain and **ask the teacher to select or skip** all available
options after score approval. Explicitly include embeddings at the earlier
grouping checkpoint and infographics here; do not bury them in technical
instructions or wait for the teacher to request an unknown feature.

1. **`report`**: offline individual/combined marked PDFs, audit samples, scorebooks.
2. **`analytics`**: offline cohort/class/question statistics and box plots.
3. **`ai-analysis`**: separately paid Strands feedback; preview/consent, teacher
   reviews every row in `ai-analysis/review.xlsx`, then `approve-analysis`.
   **`advanced-report`** produces offline teacher DOCX/class PPTX from approved
   analysis without model configuration. Optional `--infographics
   --image-model-config /private/image.config.yaml --report-name reports-illustrated`
   previews offline without consent or writes. A paid repeat requires
   `--confirm-cost`, source/configuration approval rechecks and a unique report name.
   Use a separate image configuration from
   [configuration](references/configuration.md#separate-image-generation-resource):
   ACTIVE `us.stability.stable-image-control-sketch-v1:0` with reviewed US routing,
   or explicitly selected legacy Core in us-west-2.
   `image_options: {max_requests: 100}` is bounded to 1..100.
   boto3 `InvokeModel` runs inside actual bounded Strands `@tool.stream` execution.
   Send aggregate/question analysis only, no student IDs/names/raw answers.
   **Presentation-first infographics:** ask the image model for text-free
   decorative visuals, not written descriptions, numbers or charts. The CLI
   adds large, useful teaching diagrams locally from a source-bound content plan.
   **A mean-score bar is not a useful teaching infographic.** First settle the
   purpose: misconception -> correct concept/answer structure -> teaching action.
   Give each question a specific explanatory takeaway and the class actionable
   priorities, not repeated percentages. Prepare a private YAML plan following
   [purposeful content](references/configuration.md#purposeful-infographic-content).
   `--infographic-content /private/teaching-content.yaml` selects it; the default
   is `ai-analysis/infographic-content.yaml`. Missing, stale, incomplete or
   overly dense plans block the report before inference or output writes.
   Plan hashes bind paid consent and offline reuse. Locally selected/rewritten
   text is a draft, **not new model output or inherited human approval**.
   Source concepts from the current approved rubric and review qualitative
   diagnoses critically. Overlapping low/high example samples are not unique
   students; never promote their counts, percentages or uncertain claims to
   cohort facts. Use approved-score analytics for factual counts. Identify
   possible misconceptions as hypotheses unless evidence supports them.
   **Visual information, not text cards:** select a relationship layout for
   each concept: `comparison` for alternatives, `pathway` for progression,
   `combine` for complementary ideas, `hub` for causes/outcomes, or `process`
   for a sequence. Required `visual.nodes` use illustrative icons and short
   labels; arrows, branching, comparison and spatial position convey the idea.
   Do not put the three explanatory paragraphs into coloured boxes and call
   that an infographic. Keep those explanations in Word/speaker notes.
   Use one concise teaching takeaway, not a page of text. The CLI rejects a
   missing visual plan or unsupported layout/icons before inference or writes.
   Icons and relationship graphics are rendered locally and are not genuine
   model-generated illustrations or quantitative evidence.
   Illustrated PPTs contain one full-slide 16:9 infographic per section,
   **no duplicate text-description or summary-chart slides**. Keep detailed
   analysis in Word and the slide speaker notes; text-only PPTs are unchanged.
   `slide-*.png` are locally composed 1440x810 presentation images, **not raw
   model output**. Their background is a blurred AI-derived decoration, not
   factual evidence. Main teaching statements are approximately 29pt or larger
   on the full-slide layout. Preserve unmodified `infographic-*.png`
   originals and their provider metadata separately; record both hashes.
   Check every slide at normal presentation size for readable text, correct
   values, margins, full-slide fit and unwanted model lettering. Do not shrink
   a dense model image, stretch a 3:2 image into 16:9, or claim local text was
   generated by the model.
   To repair layout **without more inference**, use the documented offline
   `advanced-report --exam /private/exam.yaml --reuse-infographics
   /private/output/ai-analysis/OLD_REPORT --infographic-content
   /private/teaching-content.yaml --report-name reports-teaching`.
   It requires completed, hash-verified originals in the same currently
   approved analysis run, makes zero model calls and refuses overwrite.
   Never add image-model or paid-generation flags to this offline rebuild.
   Preserve the previous reports and update the teacher index to the new PPT.
   One PNG per request, 3:2 aggregate-chart reference for Control Sketch or fixed
   3:2 text-to-image for Core, standard pricing quality; no arbitrary editing
   or uploaded reference images. Review every image; precise text/infographic correctness
   is not guaranteed. Failed/unpriced attempts can still incur charges.
   Compare every generated label/number against the deterministic reference and
   approved statistics. Garbled text or invented figures make the image unsuitable
   for factual reporting; successful generation is not image approval.
   See [image configuration and pricing](references/configuration.md#separate-image-generation-resource).
4. **`moodle-export`**: offline PDFs/recipient CSV and optional worksheet/ZIP.
5. **Email**: [preview, review and approve](references/email.md), then separate
   `send-email --confirm-send` immediately before dispatch. Nothing auto-sends.
6. **Retention**: offer preview of `clean --exam /private/exam.yaml`; never delete
   without explicit `--confirm-delete`. Default slim ZIP preserves approval-bound
   region/grading images, reviews/approvals/reports, removing only selected transient
   `.grading-*`/model-cache data. Full archive and purge require exact preview.

Read [regrading](references/regrading.md) for isolated child runs and `--run CHILD`
downstream selection. Read [workflow](references/workflow.md) for the short gate
overview and [flow/history](references/flow-and-parity.md) for explicit capability
gaps. No test result or skill instruction substitutes for human authorization.
