# Workflow and human gates

The Amazon Bedrock port invokes generative text/image input through actual Strands
`BedrockModel`, Titan embeddings through boto3 `InvokeModel` inside actual
deterministic bounded Strands tool execution, Stability Core images through
bounded Strands `@tool.stream` execution of `InvokeModel`, and managed Web Answer
through actual Strands `MCPClient`. No direct SDK fallback, Converse embeddings
or autonomous application agent is used. Deterministic Python orchestration retains gates.
Models never grant approvals.

**CLI-only paid execution:** every model call, including a diagnostic or
synthetic test, must originate from a documented `handwriting-grader` command.
Never substitute an ad hoc Python/SDK wrapper, even if it uses Strands and has
cost consent. If the required CLI capability is missing, stop and disclose it;
use existing error journals/read-only AWS metadata, not a custom paid probe.
Do not invent commands or implement workarounds during a skill-only test.
Explicitly authorized repository changes must be offline-tested separately.

## Required stages and add-on decisions

Follow the [non-skippable core stages](../SKILL.md#non-skippable-core-stages):
input validation, rubric approval, region approval, the metadata identity gate,
grading, and human score review/approval. Reuse valid current evidence; do not
offer skip for these stages. If a required action is declined, pause or stop.
Configured attendance and selected paid/analysis/email/cleanup stages retain
their applicable non-skippable approval and consent gates.

Use grouped add-on menus from the [add-on checklist](../SKILL.md#required-task-checklist):
preparation extras, review aids, post-approval outputs, and retention at finish.
Offer each milestone menu once, not a skip question per step. Explain that an
explicit multi-select submission declines unselected listed extras; silence,
defaults, missing configuration or an omitted question do not. Record decisions
once and reuse them. Unanswered extras do not block unrelated mandatory work.
Explain blocked dependencies without a chain of downstream skip questions.
Planner `decision_groups` guide menus; `next_action` preserves required progress.
Before reporting the workflow complete, core stages must be complete/current,
never skipped; account for add-on decisions and pending work separately.

Run the existing skill, not a replacement. Before planning a stage, read its
reference and CLI help, locate the existing handler/helpers, and reuse them.
"Next step" and "skill tester" do not authorize source changes. Instruction
fixes are documentation work; an implementation repair needs a separately
authorized minimal patch to the existing path, not another workflow or script.
Missing standalone OCR/cross-check/diagnostic commands are gaps to disclose,
not stages to invent. See the [reuse-first contract](../SKILL.md#reuse-first-execution-contract).

Assume the user does not know the options exist. Give an upfront plain-language
roadmap and offer grouped add-on menus at the relevant milestones:
preparation alternatives; **no/free word-overlap/paid meaning-based grouping
(embeddings) before score review**; reports/statistics/AI feedback/Word/PPT/
**visual infographics**/export/email/retention after score approval; and
text-only versus illustrated report modes in the same output menu. Selected
infographics can wait for analysis approval; do not omit the option until then.
Explain purpose, offline/paid status and prerequisites, not just command names.

Never infer "skipped" from silence or a default, nor "selected" from "next step".
Record `undecided`, `selected`, `skipped`, or `not applicable` in existing private
session/index guidance and reuse valid decisions on resume. Defer unanswered
extras without blocking unrelated core work. Free outputs also require an
explicit menu decision. Selection
is not paid consent, approval, email dispatch or deletion permission; existing gates still apply. This is an
assistant interaction contract, not a new CLI choice wizard.
Use `workflow-plan --exam /private/exam.yaml --json` to inspect current gates,
explicit choices and unresolved questions without writes or AWS sessions.
Its next-command entries expose `missing_flags`; complete them from existing
stage configuration/help, never treat an incomplete command as runnable.
After the actual user decision, `record-choice --exam /private/exam.yaml
--option OPTION --selection VALUE --reason "Explicit user decision"
--confirm-choice` saves only decision/history and refreshes the private index.
Choices stay separate from cost consent and approval.

## Persistent index checkpoint

Maintain the [teacher index](../SKILL.md#teacher-output-index) as a persistent
workflow ledger, not a fresh free-flow plan on every invocation.
Read the existing index before choosing the next step, then verify its summary
against actual inputs, completion manifests and current hash-bound approvals.
Keep the fixed sections **Current deliverables**, **Workflow ledger**,
**Decisions and next step**, and **Run history and costs** and the stage order
specified in the skill. Keep skipped/blocked branches visible, especially
embeddings and infographics; selection is separate from completion and approval.

Preserve explicit choices and the agreed flow across resumes. Change the agreed
plan only after an explicit user decision and record its reason/history.
Stale evidence changes readiness, not the user's selection. Missing history
means an undecided choice, not permission to infer one from an output file.
After each stage, decision or failure, record the blocking gate, next supported
command/human action and verified artifact links before presenting the outcome.
The index is guidance, never paid consent or human approval.
Use `build-index --exam /private/exam.yaml` (matching `--run CHILD` when needed).
It preserves user content outside the managed section and archives earlier
managed guidance rather than erasing warnings. Unmanaged/ambiguous indexes are
refused. These helpers add no automatic execution or new approval schema.

## Supported stage flow

1. **Orient:** read the existing index first, then inspect configurations,
   artifacts and current hash-bound approvals; resume the agreed flow,
   reuse valid known settings and ask only unresolved decisions.
   Offline preparation needs no AWS credentials. Use exact model IDs and
   `amazon_bedrock.region`, optional config `profile`/`AWS_PROFILE`, and AWS role/
   Identity Center credentials. Never write keys into YAML or command history.
   `discover-models --region us-east-1` and
   `discover-bedrock --region us-east-1 [--profile existing]` are control-plane
   only, not inference, pricing, quota tests or permission to send work.
2. **Prepare:** ask proceed with answer sheets before scans, or skip; inspect
   identities and pagination. An explicit answer-sheet selection uses roster/template/output
   validation before scan-dependent preflight; reuse complete current sheets,
   and preserve partial or stale sheets instead of overwriting them.
   `preflight` is offline/read-only. If attendance is configured, first
   `prepare-attendance`, then review every student and `approve-attendance
   --confirm-reviewed`. Stale reviews need a new preserved version, not approval
   of stale evidence. Confirm shared layout, scan order and paths.
   No scan-marker stage or heuristic orientation/order check. Bounded offline scanner
   registration runs before provider calls and stops on uncertainty with page/script
   details. Preserve raw and registered images and evidence; never reorder or
   regenerate evidence. Source corrections need fresh preparation/review/approvals in a new
   output directory.
3. **Rubric:** import XLSX or preview/consent to paid DOCX extraction. Teacher
   checks all questions/criteria/maxima then explicitly approves. Optional
   `verify-rubric` previews without network; separately consented `--confirm-cost`
   permits one WebAnswer MCP call per rubric question. The service internally
   manages multiple searches and model synthesis; no extra application
   `BedrockModel` synthesis call. Queries (1..30000 characters) contain no student
   data. Preserve all structured answer blocks/citations/source URLs in
   DOCX/XLSX/manifest; human accuracy/source review is mandatory.
   Verification cannot approve a rubric.
4. **Regions:** render pages offline, optionally preview/consent to Strands layout
   proposals, then start `handwriting-grader review-regions --exam /private/exam.yaml`.
   Verify the local server responds and provide its complete private localhost
   URL with fragment token. Keep it running for interactive box editing; the
   teacher checks every page/box, clicks **Save and mark reviewed** on each page,
   then **Approve all regions**. Static previews or chat confirmation are not
   substitutes. Verify current approval and stop the server after review.
5. **Grading:** preview `grade --exam /private/exam.yaml --model-config
   /private/config.yaml --region us-east-1` (`--orchestrator strands` is the only
   supported selector). `workflow-grade` preserves the same gates.
   The endpoint is derived; normal use needs no endpoint/API-version flags.
   Retrieve and review current exact-model pricing through the official AWS
   Price List API first; follow [pricing](pricing.md). Do not ask the user to
   look up public prices. Require separate data/cost consent before `--confirm-cost`.
6. **ALL metadata before any answers:** approved regions → extract every script's
   ID/CLASS/NAME metadata → require complete, nonempty, unique IDs and exact
   **PRESENT-roster coverage** → only then process answers. Preserve leading zeroes;
   roster order is not required. Failure stops with private source PDF page/script
   diagnostics in `grading/id-check.json`, incomplete metadata checkpoint and no
   completed review workbook. The diagnostic is never approval or proof of correct
   identity/page interpretation.
   Every recovery rechecks the invariant. Metadata-first original resumes can
   separately consent to re-extract missing/invalid saved metadata, bypass known-
   rejected caches and check all IDs before answers. Children validate current
   human-approved parent identity lineage and need fresh child identity/score review.
7. **Modes/recovery:** batch is synchronous image groups, not hosted asynchronous
   batch. Application cap is 20 images (six scripts with three metadata fields);
   model/payload/context/output/quota limits still apply. Group comparisons do not
   guarantee whole-cohort consistency. Item mode text moderation cannot re-inspect
   diagrams. Roster assistance and blank filtering are fallible.
   Disclose failures and offer manual marking, quota investigation or separately
   previewed/consented targeted resume/retry/regrade; never blind retry loops.
   A valid interrupted child uses `resume-grading --run CHILD`, not
   `retry-grading`; invalid lineage, existing review or locks need inspection.
8. **Grouping/review:** lexical grouping is offline. Inspect every identity,
   transcription, image, reasoning, flag and mark. Corrected/failed/flagged answers
   need manual marks. Saved edits and similarity suggestions are not approval.
   Review all rows, then explicitly approve; hash changes invalidate approval.
   Optional exact Titan V2 clustering requires `--preview-embedding` with exam
   and model configuration, then `--confirm-cost --revision EXACT_PREVIEW_REVISION`.
   Preview exact target/model/request upper bound and review revision. Precomputed
   results are immutable and review/config/cache bound.
   `review-grading --confirm-cost` enables lazy optional paid embedding tools;
   opening the editor does not call AWS.
   Before starting review, ask whether to use no grouping, free word matching,
   or paid meaning-based grouping. Do not silently choose lexical or hide Titan
   embeddings. Start and verify the CLI editor yourself. For saved embeddings,
   select their existing model configuration when starting the editor, without
   enabling lazy paid tools unless separately authorized.
9. **Post-approval options:** proactively offer offline reports/statistics/export;
   separately consented `ai-analysis`, teacher review/approval and offline
   `advanced-report` DOCX/PPTX; optional email preview/review/approval and separate
   dispatch. Optional `advanced-report --infographics --image-model-config
   /private/image.config.yaml --report-name reports-illustrated` previews offline
   without consent/writes; a separately consented `--confirm-cost` repeat uses
   explicitly selected ACTIVE US Control Sketch or legacy Core in us-west-2,
   reviewed per-image pricing and rechecked
   source/configuration approvals. Aggregate/question analysis only, no student
   IDs/names/raw answers. Review generated images and use a unique report name;
   precise text/infographic correctness is not guaranteed. Standard Word/PPT
   reports need no model configuration.
   Reuse the grouped output-menu selection, including visual infographics, before
   generating optional outputs. AI analysis or standard Word/PPT does not imply
   infographic consent. After analysis approval, clarify missing report settings
   only; reuse the existing explicit choice without asking it again.
   Illustrated PPTs have one full-slide 16:9 infographic per section and no
   duplicate description slides. The model supplies text-free decoration;
   the CLI adds large teaching diagrams locally. A required source-bound content
   plan supplies a specific misconception, correct concept and teaching action
   for every section; score-only bars are not instructional infographics.
   Require a concept-appropriate visual layout with icons, short labels and
   meaningful arrows/branches/comparisons. Do not replace a score bar with three
   paragraph boxes and call it an infographic. Full explanations stay in notes.
   Use `--infographic-content /private/teaching-content.yaml`. Local selections
   remain drafts requiring teacher review. Never turn overlapping example-sample
   counts in qualitative feedback into cohort facts. Preserve the raw
   AI images separately and label `slide-*.png` as local composites. Detailed
   analysis stays in Word and speaker notes. Check readability at presentation
   size, not only PNG validity. For an offline layout repair, use
   `advanced-report --exam /private/exam.yaml --reuse-infographics
   /private/output/ai-analysis/OLD_REPORT --infographic-content
   /private/teaching-content.yaml --report-name reports-teaching`;
   it rechecks current approval and original hashes without any model calls.
10. **Retention:** offer exact cleanup preview; preserve history and verified
    backups. Never delete without explicit authorization. Refresh the private
    teacher HTML index after each stage, failure and confirmed cleanup.

Image support is adapter-specific: ACTIVE `us.stability.stable-image-control-sketch-v1:0`
uses us-east-1 entry and reviewed US destinations; legacy Core uses us-west-2.
Control Sketch references are deterministic local aggregate charts, not model output.
The live profile, ACTIVE lifecycle and access are checked before each request.
Core may be blocked after 30 days without usage; AVAILABLE metadata does not
prove eligibility, and the error must not be retried.
Both produce
one PNG, fixed 3:2 aspect ratio, standard pricing quality, 1..100 requests.
No arbitrary editing/uploaded reference images, other image models or direct fallback.
Optional Web Answer needs a pre-existing IAM-authenticated AgentCore Gateway
WebAnswer target, not Browser or third-party search, with SigV4, matching region
and current reviewed per-request pricing. Only us-east-1 entry region is currently
supported; processing uses geographic cross-region inference within the supported
geography, not a strictly in-region guarantee.
No new paid or infrastructure resources are authorized or provisioned.
See [configuration](configuration.md) for embedding bounds and Web Answer/image settings.
Offline lexical grouping, statistics, Office reports and gated email remain.

Native strict JSON is model-dependent: default `moonshotai.kimi-k2.5` supports it,
optional vision `qwen.qwen3-vl-235b-a22b` does not; `zai.glm-5` is text-only.
Local schema/range checks and human review remain mandatory.
See [pricing](pricing.md): never fabricate rates; unknown historical cost stays
UNPRICED/null, and AWS billing is authoritative. Control-plane availability,
passing tests or model decisions establish neither accuracy/speed nor approval.
