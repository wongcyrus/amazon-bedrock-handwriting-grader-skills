# Detailed workflow and historical comparison

This independent Amazon Bedrock checkout preserves local workflow architecture,
not exact parity with historical Gemini notebooks or an intermediate provider
snapshot. Original notebooks, student documents, caches and approvals are not
bundled or imported. Keep the originals unchanged.

## Decisions and prerequisites

Inspect known configurations/current approvals and the existing CLI/helpers
before planning a stage. Reuse the implementation; running/testing this skill
does not authorize rewriting it. Missing capabilities must be disclosed, not
recreated in an inference script. Instruction changes and runtime repairs are
separate scopes; the latter need explicit bounded authorization.

The skill's [core stages](../SKILL.md#non-skippable-core-stages) and applicable
safety gates are non-skippable. Only selectable add-ons in the
[decision checklist](../SKILL.md#required-task-checklist) belong in grouped add-on menus
at preparation, before review, after approval and finish, not skip prompts per
step. Reuse submitted menu decisions; defer unanswered extras without blocking
unrelated core work. Show both categories on start/resume; never offer skip for required
work. Silence, defaults and missing configuration are not add-on skips.
Declining a required action pauses/stops the workflow, not its safety gates.

Assume the teacher does not know the tasks exist. Present an upfront
plain-language roadmap, then offer the grouped milestone menus above. Reuse the
output-menu selection after analysis approval, asking only missing report settings,
not whether to skip again. Explain **meaning-based grouping (embeddings)**
and **visual infographics** proactively, not only after the teacher asks.
Record `undecided`, `selected`, `skipped`, or `not applicable` in existing private
session/index guidance. Defaults and silence are not decisions; selection is
not paid consent or human approval. Reuse valid explicit decisions on resume.

Settle the following prerequisites without re-asking known valid decisions:

1. Exam name, roster XLSX/sheet with complete ID/NAME/CLASS, leading zeroes and
   private separate output location; optional complete reviewed attendance.
2. Combined scan, pages per script, shared layout and manually checked page order/
   completeness. Preflight cannot infer absences or prove page order.
3. Rubric DOCX extraction or structured XLSX import, labels and maximum marks.
4. State the default overall pass rule: >= 40% of approved total marks, without
   rounding up. Ask only for a requested override, setting both absolute pass
   mark and equality policy before approvals. Per-question thresholds are opt-in.
5. Only when needed: answer-sheet DOCX, model configuration/AWS region/role profile,
   or email recipients/settings. Retrieve public pricing yourself using the
   official AWS Price List API first; do not ask the user to research rates.
   See [pricing](pricing.md). No credentials in YAML/history.

Use Python 3.11+, local `pypdfium2`, optional LibreOffice for DOCX conversion.
Relative paths resolve from exam YAML. There is no AWS infrastructure deployment.
Generative text/image input uses actual Strands `BedrockModel`, not direct SDK
calls wrapped by workflow gates. Titan embeddings use boto3 `InvokeModel` inside
actual deterministic bounded Strands tool execution, not Converse or an autonomous
application agent. Stability Core images also use bounded Strands `@tool.stream`
execution of `InvokeModel`; Web Answer uses actual Strands `MCPClient` to a
pre-existing IAM-authenticated AgentCore Gateway WebAnswer target, not Browser or
third-party search. No provisioning or direct fallback is allowed.
`grade --orchestrator strands` / `workflow-grade` have deterministic
Python approval boundaries; no model autonomously approves anything.

## Stage-by-stage flow

Each command is `handwriting-grader COMMAND`; see [grading](grading.md),
[regions](regions.md), [attendance](attendance.md), [answer sheets](answer-sheets.md)
and [email](email.md) for executable detail. After every stage, including failure
and confirmed cleanup, refresh the private [teacher index](../SKILL.md#teacher-output-index).
It is a guide, not proof of completion or approval.

| Stage | Outputs and human decision |
|---|---|
| Optional `answer-sheets` | Personalized PDFs/mapping/combined PDF; inspect identities and pagination |
| `preflight` | Read-only input/roster/page-count validation, not scan-order, cloud or approval validation |
| Optional attendance | `prepare-attendance`, inspect every status, `approve-attendance`; never infer absences |
| Rubric | `import-rubric` or paid `extract-rubric`; inspect every question/criterion/maximum; `approve-rubric` |
| Regions | `prepare-regions`, optional paid `suggest-regions` after rubric approval, manually inspect/save every page/box, approve |
| ALL-script metadata gate | After approved regions, extract ID/CLASS/NAME only; require complete nonempty unique exact PRESENT-roster IDs before any answers |
| Grading/moderation | Preview/consent to `grade`; draft results/checkpoints, manifest/review workbook only after valid completion |
| Recovery | Preview/consent separately to supported resume/retry/batch recovery; preserve manual edits/checkpoints and recheck identity invariant |
| Isolated regrade | Approved parent plus approved proposals, child `regrade`, fresh all-row child review; select downstream `--run CHILD` |
| Required grouping decision | Ask no grouping, free word matching in `review-grading`, or paid meaning-based embeddings via revision-bound `cluster-answers`; no automatic selection |
| Teacher score review | Compare every identity/image/answer/reason/mark; failed/flagged/corrected answers need manual marks |
| `check-grading-review` | Private read-only discrepancy diagnostics; exit zero is not approval |
| `approve-grading` | Explicit full human review, exact coverage/range checks and separate hash-bound record |
| Optional `report` / `analytics` | Ask select/skip; offline scorebooks/PDFs/samples/statistics/charts from current approved scores |
| Optional `ai-analysis` | Ask select/skip; separately paid Strands feedback; inspect/correct every row, then `approve-analysis` |
| Optional `advanced-report` / infographics | Offer visual output at score approval; after analysis approval apply the text-only/visual choice; existing CLI provides offline Word/PPT, separately consented image generation or hash-verified offline image reuse |
| Distribution | Exact preview/recipient/attachment review → `approve-email` → separate `send-email --confirm-send` |
| Cleanup | Exact preview/backup and separate `--confirm-delete`; retain approval-bound evidence by default |

## Identity, state and recovery invariants

The sequence is **approved regions → metadata for ALL scripts → validate complete,
nonempty, unique exact PRESENT-roster IDs → answers only after pass**.
Preserve leading zeroes without requiring roster order. On failure retain private
`grading/id-check.json` with exact 1-based source PDF page/script diagnostics,
incomplete metadata checkpoint and **no completed review workbook**.
The diagnostic is not approval; roster consistency cannot prove identity or other
page order/completeness.

Every recovery validates that invariant. Metadata-first original resumes may,
after inspection and separate cost/data consent, re-extract missing/invalid saved
metadata, bypass known-rejected cache entries and recheck all IDs before answers.
Children validate current human-approved parent identity lineage rather than new
raw-OCR guesses and require fresh full child identity/score review.

No required scan-marker stage or heuristic orientation/order check remains.
Bounded offline registration runs before provider calls and stops on uncertainty;
raw and registered images and evidence are retained. Never reorder or silently
regenerate approval-bound images. Correct source inputs only with fresh preparation, review
and approvals in a new output directory. Missing evidence needs an explicitly
authorized verified exact-backup recovery.

Hashes bind approvals to exact inputs/reviews; saved edits/model responses are
not approvals. Parent changes can stale descendants; existing reports do not
disappear automatically. Preserve partial outputs/review history/delivery journals.
Never remove live locks or write blind retry loops. A completed checkpoint can
precede workbook publication; supported resume may finish publication without
another model call, but in-flight calls can repeat and be billed.

Similarity suggestions and group marks save unreviewed drafts; corrected answers
cannot inherit original similarity as a new score. Offline grouping never sends
data. Shared caches need explicit private directories, contain student data and
have no automatic retention; behavior can change under an unchanged model ID.
Cache hits never grant consent, freshness or review.

## Capability boundaries, not false parity

| Historical area | Amazon Bedrock/Strands status |
|---|---|
| Layout/rubric/metadata/grading | Supported generative text/image calls, local validation and human approvals |
| Standalone OCR review / answer cross-check / paid diagnostics | No documented standalone CLI; `grade` includes OCR, K3.1 is layout-only; disclose the gap rather than create a new stage |
| Moderation/analytics/feedback | Supported generative text; diagrams still require image review |
| Native strict JSON | Model-dependent: Kimi K2.5 supports it; Qwen VL does not; local schema validation always required |
| Embeddings / semantic grouping | Optional exact Titan V2 via bounded Strands tool; offline lexical default, preview revision and separate cost consent |
| Image generation/infographics | Bounded Strands tool; ACTIVE US Control Sketch with hashed local aggregate-chart references, or legacy Core text-to-image in us-west-2; one PNG, 3:2, standard pricing quality; arbitrary uploaded references/editing unsupported |
| Cited fact-checking | Native AgentCore Web Answer through Strands MCP; one call/question without extra application synthesis model, network-free preview, separate consent, all citations and mandatory human review; cannot approve |
| Reports/statistics/answer sheets/exports | Offline workflows retained, without identical historical formatting |
| Email | Separate reviewed preview/approval/dispatch; SMTP acceptance is not delivery |

No direct SDK, external image provider/skill or notebook fallback bypasses adapter
boundaries. Optional embeddings/Web Answer/images require [configuration](configuration.md),
bounded execution, current reviewed pricing and separate data/cost consent.
No new paid or infrastructure resources are authorized.
Web Answer currently enters through us-east-1 and uses geographic cross-region
processing within the supported geography, not a strictly in-region guarantee.

## Session-tested interaction failures to prevent

These are reusable operating rules, not student data or an approval record.

| Failure | Required behavior |
|---|---|
| Ignoring implemented commands and rebuilding the flow | Inspect CLI help and existing helpers first; use the supported command, not a replacement script |
| Treating "fix the skill" as engine-rewrite permission | Correct guidance; obtain separate bounded authorization for a necessary runtime repair |
| Hiding embeddings or infographics behind defaults | Explain the benefit/cost in plain language and ask explicit select/skip at the correct checkpoint |
| Substituting static previews or telling the teacher to launch review | Start/verify the existing interactive CLI editor, retain it for review, verify approval and stop it |
| Asking the teacher to research public prices | Assistant-owned official API-first exact-model pricing; separate consent before each paid stage/recovery |
| Confusing assistant drafts with genuine model output | Preserve originals/hashes/metadata and label corrected rubrics or local graphics honestly |
| Calling a technically valid but unreadable/text-only picture an infographic | Review usefulness, visual relationships and full-slide readability, not only PNG/Office validity |
| Turning duplicate example-sample counts into cohort facts | Use approved-score analytics for counts; preserve uncertainty in qualitative diagnoses |
| Treating an accepted file launcher as visible opening | Identify the requested current artifact, give an absolute path/file URL and describe only what was verified |
| Inferring review or approval from "next step", files or tests | Require actual hash-bound human review; modifying review flags needs explicit authorization, not inference |

## Operational limits and evidence

Use exact Amazon Bedrock IDs with `--model-config /private/config.yaml --region
us-east-1`; canonical endpoint is derived, no endpoint/API-version flag required.
`discover-models --region us-east-1 [--write-config NEW_PATH]` and
`discover-bedrock --region us-east-1 [--profile existing]` are control-plane only.
Discovery/configuration is not pricing, inference quality or consent.
Never overwrite existing configs or fabricate rates; follow [pricing](pricing.md).

Default `moonshotai.kimi-k2.5` is vision-capable; optional vision
`qwen.qwen3-vl-235b-a22b` lacks strict JSON, and `zai.glm-5` is text-only
moderation/analytics. Batches are synchronous, not hosted asynchronous jobs.
Application cap is 20 images (six metadata scripts for three fields); model image
bytes/payload/context/output/quota limits can be stricter. Group comparisons do
not establish whole-cohort consistency.

Offline tests use synthetic data/mocks and optional browser/LibreOffice checks.
Setup-account Kimi availability/entitlement/authorization was checked via the
control plane only; **no inference was tested**. No handwriting accuracy, speed,
savings, live grounding or real SMTP delivery is established.
Unknown historical costs stay UNPRICED/null; recorded calls exclude some retry/
failed-response usage, so AWS billing is authoritative. Human review remains mandatory.
