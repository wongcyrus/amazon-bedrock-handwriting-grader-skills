# Migrating an existing workflow to Amazon Bedrock

This checkout is independent of the historical Gemini notebook workflow and the
intermediate provider snapshot. Keep originals unchanged. Notebooks, student data,
caches and approvals are not imported or executed; exact scoring/formatting parity
is not claimed.

## Before creating approvals

Use Python 3.11+ and `uv sync --frozen`. The pinned integration is
`strands-agents==1.67.0`; [configuration](model-configuration-and-caching.md)
describes Strands `BedrockModel`, AWS role/Identity Center credentials and private
manual pricing. Generative text/image input uses actual Strands `BedrockModel`;
Titan embeddings use boto3 `InvokeModel` inside actual deterministic bounded
Strands tool execution. Optional Stability Core image generation uses actual
bounded Strands `@tool.stream` execution of `InvokeModel`; Web Answer uses actual
Strands `MCPClient`. No direct SDK fallback or autonomous application agent is
permitted. No AWS infrastructure deployment is performed; optional fact-checking
requires a pre-existing IAM-authenticated AgentCore Gateway WebAnswer target.

Copy templates only to new private files. Configure roster/sheet with text IDs,
NAME/CLASS, scans/pages/shared layout, optional reviewed attendance, rubric,
separate output location, optional answer-sheet DOCX and explicit pass policy.
Relative paths resolve from exam YAML. Changes invalidate bound approvals;
`advanced_analysis` and `email.enabled` never automatically trigger paid work/send.

Use `amazon_bedrock.region: us-east-1`, optional `profile`, and exact model IDs:
default `moonshotai.kimi-k2.5`; optional vision `qwen.qwen3-vl-235b-a22b`;
text-only moderation/analytics `zai.glm-5`. Native strict JSON differs (Qwen VL
lacks it); local schema/range checks remain mandatory.
Use `discover-models --region us-east-1` or
`discover-bedrock --region us-east-1 [--profile existing]` for control-plane
metadata only. No inference quality, speed or pricing is established by discovery.

## Equivalent stages and explicit gaps

| Historical task | Current task/control |
|---|---|
| Personalized answer sheets | Offline `answer-sheets`; inspect identity/pagination; LibreOffice for DOCX conversion |
| Input validation | Offline `preflight`; no scan-marker/orientation/order heuristics |
| Attendance | `prepare-attendance`, full human review, `approve-attendance` |
| Rubric | XLSX `import-rubric` or paid DOCX `extract-rubric`, review then `approve-rubric` |
| Cited fact-checking | Native AgentCore Web Answer via Strands MCP; one call/question, no extra application synthesis model; preview/consent, all citations and mandatory human review; never approves |
| Bounding boxes | `prepare-regions`, optional paid `suggest-regions`, human `review-regions`/approval |
| OCR/grading | Preview `grade` / `workflow-grade`, consent; ALL metadata before any answers |
| Semantic grouping | Offline lexical default; optional exact Titan V2 through bounded Strands tool execution, exact preview revision and separate cost consent |
| Score review | Inspect every identity/image/answer/reason/mark; failed/flagged/corrected answers need manual marks; explicit approval |
| Failure recovery | Preview/consent to supported resume/retry; retain history; no blind retry loops |
| Question revision | Separately approved proposals and isolated child `regrade`; fresh full child review |
| Reports/statistics | Approved `report` / `analytics` are offline |
| Feedback/Office reports | Paid `ai-analysis`, review, `approve-analysis`, offline `advanced-report` |
| Infographics | Optional exact Stability Core in us-west-2 via bounded Strands tool, aggregate/question analysis only, preview/consent and human image review; ordinary DOCX/PPTX stays offline |
| Distribution | Exact preview, `approve-email`, then separate `send-email --confirm-send` |
| Retention | Preview `clean`, exact consent before delete; ZIP backup; shared cache policy separate |

No direct SDK, external image provider/skill or notebook fallback bypasses adapter
boundaries. Optional [embedding/Web Answer/image configuration](model-configuration-and-caching.md#embedding-configuration-resolution)
requires current reviewed pricing and separate consent; it provisions nothing.
Web Answer currently enters through us-east-1 and uses geographic cross-region
processing within the supported geography, not a strictly in-region guarantee.

## Preserved invariants

After region approval, extract ALL scripts' ID/CLASS/NAME metadata, then require
complete, nonempty, unique IDs exactly covering the PRESENT roster, preserving
leading zeroes without requiring roster order. Only a pass proceeds to answers.
Failure yields private source PDF page/script diagnostics in `grading/id-check.json`,
an incomplete checkpoint and no completed review workbook. Every recovery rechecks
the invariant; child runs use current human-approved parent identity lineage and
require fresh review, not new raw-OCR identity guesses.
Roster consistency cannot prove identity or other page order/completeness.

Before provider calls, bounded offline registration stops on uncertain pages and
preserves raw and registered pages with hash-bound evidence; never reorder scans.
Source corrections require a new output directory, preparation, review and approvals.
Hash-bound approvals are local records, not tamper-proof identity proof.
Review URLs, archives and opt-in caches remain private. All paid stages/retries
need current manual per-model pricing and separate data/cost consent.
Unknown historical costs stay UNPRICED/null; AWS billing is authoritative.

Batch mode is synchronous image grouping, not a hosted asynchronous batch job.
The application caps requests at 20 images (six metadata scripts for three fields);
model payload/context/output/quota limits can be stricter. Text moderation cannot
re-inspect diagrams. No whole-cohort consistency, exact OCR, speed or savings is
guaranteed. See [flow](../.github/skills/handwriting-grading/references/flow-and-parity.md),
[review](score-review-and-approval.md), [email](email-distribution-architecture.md)
and [tests](testing-skills.md).
