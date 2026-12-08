# Amazon Bedrock grading, moderation and recovery

The port preserves results, checkpoint, review workbook and approval schemas.
Python gates orchestrate validation → grading → human review; **generative grading invocation
uses actual Strands `BedrockModel` integration**, never direct SDK inference inside
a workflow wrapper. No model decision can approve a stage or send email.

```sh
handwriting-grader grade --exam /private/exam.yaml \
  --model-config /private/config.yaml --region us-east-1 \
  --mode batch --concurrency 3
```

Preview first; verify exact model IDs, data transfer, request estimate and current
manual pricing evidence before separately consenting with `--confirm-cost`.
Both `grade` and `workflow-grade` retain deterministic gates; no separate
model-driven orchestration request is needed. See [configuration](model-configuration-and-caching.md).

## Metadata first, answers only after all IDs pass

After region approval, extract **ALL scripts' ID/CLASS/NAME metadata**, without
scanning or grading answers. Roster candidates assist transcription but do not
guarantee matching. IDs must be complete, nonempty, unique and cover the expected
**PRESENT roster exactly** (full roster without attendance). Preserve leading
zeroes; scan order need not match roster order.

Only a pass continues to answers. Otherwise stop with an incomplete metadata
checkpoint, no completed review workbook and private `grading/id-check.json`
containing exact 1-based source PDF page/script diagnostics. Diagnostics never
constitute approval. Roster consistency cannot prove correct identity interpretation
or other pages' order/completeness; teachers must inspect all identities and work.

Every recovery validates the invariant. Metadata-first original runs recheck
all IDs before answers. After source inspection and fresh preview/consent,
resume may re-extract missing/invalid saved metadata, bypassing known-rejected
cache entries while retaining valid metadata. Child regrading validates current
human-approved parent identity lineage, not new raw-OCR guesses, and requires
fresh child identity/score review. Metadata batch failures stop rather than
issuing paid single-field fallback.

## Modes, limits and output validation

| Mode | Behavior | Limits |
|---|---|---|
| `--mode batch` | Synchronous question image groups with structured grades | Not a hosted asynchronous batch job; comparisons are group-local, not whole-cohort |
| `--mode item` | Individual crop grading followed by text moderation | Moderation cannot re-inspect diagrams; human image review required |

Local Pillow filtering handles clearly blank crops, but apparent blanks still
need review. Prompts treat handwriting as untrusted data, not instructions.
Local schema/range checks reject invalid marks; they do not prove reasoning sound.

Default `moonshotai.kimi-k2.5` supports native structured output, with a 16K output
limit and 3 MB per-image limit in the reviewed model card. These are not a guarantee
that any large batch fits; total payload/context/service limits also apply.
Optional `qwen.qwen3-vl-235b-a22b` lacks Amazon Bedrock strict JSON: the adapter
schema-prompts one response and validates with Pydantic, without an automatic
paid repair call. `zai.glm-5` is text-only; never assign it image stages.
No exact-match rate, handwriting accuracy, latency or savings is established.

Metadata retains script index and ID/class/name OCR. Grades retain transcription/
diagram description, mark, similarity and reasoning; batch grades include moderation
flags/notes. Text moderation can flag/adjust inconsistencies, but similarity is
advisory and group comparisons do not guarantee global consistency.

## Checkpoints, locks and failures

Atomic writes and run locks protect supported checkpoints. Never remove a live
lock or edit a workbook while retry is writing. Supported interrupted runs use
previewed, separately consented `resume-grading`; completed failures use
`retry-grading`. Completed work is retained, but interrupted in-flight calls can
repeat and be billed. Existing workbooks/unsupported checkpoints cannot be resumed.
Targeted batch recovery and isolated child regrades retain their own revision,
review and consent gates; see [grading procedure](../.github/skills/handwriting-grading/references/grading.md).

Bounded transport retries may handle transient failures. Report failed counts,
questions and error types; offer manual marking, quota investigation or targeted
recovery. Never write blind retry loops or bypass content filtering.
Generate offline `cost-report`, disclosing missing usage/pricing and unlogged
retry/failed-response limits. AWS billing is authoritative.

Before provider calls, bounded offline registration corrects confident scanner
translation, rotation and scale against approved pages; uncertain pages stop with
page/script details. Preserve raw and registered pages and hash-bound evidence;
never reorder scans or infer their completeness. Source corrections need fresh preparation,
review and approvals in a new output directory, never silent regeneration.

## Human review and downstream gates

Check every identity, image, transcription, reason and mark in `review-grading`.
Failed/flagged/corrected answers require manual marks; every row needs explicit
review before `approve-grading --confirm-reviewed`. Saved edits are not approval.
Hash-bound approvals become stale after relevant changes and are local, not
tamper-proof audit records. Child runs preserve parent history and need fresh
identity/score review. Reports, analytics, analysis and email validate their own
current approvals.

Offline lexical grouping remains the default. Optional exact Titan V2 embeddings
use boto3 `InvokeModel` inside actual deterministic bounded Strands tool execution,
not Converse or an autonomous agent. Web Answer uses actual Strands `MCPClient`
to a pre-existing IAM-authenticated AgentCore Gateway WebAnswer target with no
provisioning. See [configuration](model-configuration-and-caching.md#embedding-configuration-resolution)
for bounds, consent, pricing and immutable revision/config/cache-bound results.
Optional Stability Core image generation uses actual bounded Strands `@tool.stream`
execution of `InvokeModel`, not a direct fallback. It supports only exact
`stability.stable-image-core-v1:1` in us-west-2, aggregate/question analysis,
one PNG, fixed 3:2 aspect ratio and standard pricing quality; no editing/reference
images. Separate preview/consent, reviewed per-image pricing, source/configuration
approval rechecks and human image review are mandatory. Ordinary Word/PPT reports
remain offline without model config.
