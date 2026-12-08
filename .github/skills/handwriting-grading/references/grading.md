# Rubric, grading and reporting

## Prerequisites

- Read configuration.md and regions.md; settle the exam configuration before
  creating approvals. Obtain user confirmation of scan order and layout.
- Use a private, separate output directory. Never commit student data.
- For Amazon Bedrock operations, obtain explicit user approval of the exact model ID,
  region, data transfer and costs. Authenticate separately with the AWS default
  role/Identity Center credential chain; never keys in YAML/history. Live model
  availability and quality have not been verified by the offline tests.

## Procedure

1. Import an XLSX with `handwriting-grader import-rubric --exam /private/exam.yaml`.
   Sheet `Marking Scheme` requires `question_number`, `question_text`,
   `marking_scheme`, `marks`. DOCX `extract-rubric` uses `--model-config
   /private/config.yaml --region us-east-1`;
   preview and obtain consent before `--confirm-cost`.
   Optional `verify-rubric` previews without network; paid repetition requires
   `--confirm-cost` and reviewed Web Answer request pricing. Actual Strands `MCPClient`
   invokes a pre-existing IAM-authenticated AgentCore Gateway WebAnswer target,
   not Browser or third-party search, with no provisioning/direct fallback.
   One WebAnswer MCP call per rubric question; the managed service internally
   manages multiple searches and synthesis. No extra application `BedrockModel`
   synthesis call or separately priced synthesis model is required.
   Queries are 1..30000 characters of rubric/question material, no student data.
   Preserve all structured answer blocks/citations/source URLs in DOCX/XLSX/manifest.
   Sources may be missing/inaccurate: human review is mandatory and verification
   cannot approve a rubric. Only us-east-1 entry is currently supported; processing
   uses geographic cross-region inference within the supported geography,
   not a strictly in-region guarantee. See [configuration](configuration.md#managed-web-answer-configuration).
2. Compare `rubric/rubric.xlsx` with the source, then explicitly
   `approve-rubric --exam /private/exam.yaml --confirm-reviewed`. Complete region
   review and approval separately.
3. Preview:
   ```sh
   handwriting-grader grade --exam /private/exam.yaml \
     --model-config /private/config.yaml \
     --region us-east-1 \
     --mode batch --concurrency 3
   ```
   Explain data sent, exact model IDs and estimated requests/cost; add `--confirm-cost`
   only after consent and current pricing verification. Retrieve and review
   official prices yourself using the API-first [pricing procedure](pricing.md);
   ask the teacher for data/cost consent, not pricing research. Unknown historical
   costs are UNPRICED/null; missing current evidence blocks paid requests.

   `grade --orchestrator strands` and `workflow-grade` preserve deterministic
   Python validation → grading → human-review gates. Every generative grading invocation
   uses Strands `BedrockModel`, not direct SDK calls wrapped in orchestration.
   No separate model-driven orchestration calls, autonomous approvals or emails.
   The endpoint is derived from region; no endpoint/API-version flag is required.

   - **Batch (default)**: synchronous multi-image inference, not hosted asynchronous
     batch. Up to 20 question scripts are sent together per request, without
     payload-size micro-batching. Comparisons occur within groups;
     no whole-cohort consistency or fixed savings/runtime guarantee.
   - **Item**: individual crops then whole-question text moderation. Transport limits
     still apply. Moderation cannot re-inspect diagrams: teachers must review images.
     The request estimate includes a possible separate answer OCR call for each
     graded crop; resume previews the remaining item-mode requests separately.
   - Completed runs retain `results.json`, `review.xlsx`, and private usage journals. Pillow blank
     filtering saves calls only for clearly blank crops; confirm them during review.
   - **Metadata first, answers only after all IDs pass:** extract every student's
     ID/CLASS/NAME metadata without scanning or grading answers. IDs must be nonempty,
     unique and exactly cover the expected PRESENT roster (full roster without
     attendance). Scan order need not match roster order; preserve leading zeroes.
     A pass automatically continues; failure stops with exact 1-based source PDF
     page/script numbers in private `grading/id-check.json`, an incomplete metadata
     checkpoint and no completed review workbook. Tell the user which source pages
     to inspect. This diagnostic is not approval; roster consistency cannot prove
     correct identity interpretation or other pages' order/completeness.
     Roster candidates assist ID/CLASS/NAME OCR but do not guarantee correct matching.
     Metadata requests contain at most 20 images and `min(35, 20 // fields)`
     scripts (six with ID/CLASS/NAME, ten with ID/CLASS).
     A batch failure stops the run instead of issuing paid fallback calls.
     Successful metadata batches are checkpointed before the next batch. After
     source inspection, separately cost-consented resume can re-extract missing
     or invalid saved metadata, bypass known-rejected cache entries, and recheck
     all IDs before answers. Valid saved metadata is retained. Metadata-first
     original-run recovery enforces the same gate; no automatic paid fallback
     or retry loop. Child regrading uses current human-approved parent identity
     lineage and still requires fresh child identity/score review.
     A request interrupted before its response is saved
     may still be repeated and billed.
     Model-specific image bytes, payload, context, output-token budgets and quota
     can still cause failures. Kimi K2.5 has a 16K output limit and 3 MB per-image
     limit in the reviewed model card. Qwen VL lacks native strict JSON: one
     schema-prompted response is Pydantic-validated without automatic paid repair.
     GLM-5 is text-only; never assign it image stages.

   Run `cost-report --exam /private/exam.yaml` for offline usage and priced estimates.
   Question-batch failures stop further questions by default and retain the error
   detail in the partial checkpoint. Concurrent requests already in flight may finish.
   For original batch runs, adding `--continue-on-image-policy-block` to `grade`
   or `resume-grading` opts in to continuing after a specifically recognized image-policy
   rejection. Preview and obtain explicit approval of data transfer and costs for the
   remaining calls first. No blocked batch is retried and provider filtering is not
   bypassed. All nonblank answers in that failed question batch, including any
   previously successful chunks of the same question, are left unscored and
   flagged for mandatory human review. Other failures still stop the run.
   Resuming does not automatically regrade previously failed marks.
   For an incomplete batch run without a review workbook, preview
   `retry-failed-batches --exam /private/exam.yaml`, obtain separate cost and data
   consent, then add `--confirm-cost --checkpoint-sha256 <preview-hash>`. It retries failed crops question by question
   in rubric order, preserves the original checkpoint in `grading/retry-history/`,
   and stops on the first failure. Successful rows and the incomplete status are
   preserved. Use `--exclude-question <id>` in both preview and execution to leave
   a blocked question unchanged; excluded failures still need human attention.
   Preview and separately authorize `resume-grading` to process questions
   that had not yet run.
   For an incomplete batch run, `export-failed-review --exam /private/exam.yaml
   --output /private/new-directory` creates a separate offline worksheet and crops,
   grouped by question. It does not import marks, resume grading, or record approval;
   the worksheet and crops contain private student data.
   For a completed original batch run with unreviewed failed answers, preview
   `bisect-failed-batch --exam /private/exam.yaml --question Q21 --max-requests 39`.
   After reviewing the question, target, request limit, data transfer and current
   pricing, obtain explicit consent and rerun with the previewed `--revision` and
   `--confirm-cost`. The command splits only confirmed content-filter failures,
   keeps successful grades, and leaves filtered singleton answers unscored for
   manual review. Other errors stop the retry. This does not bypass filtering and
   a singleton failure does not prove its image caused the filter. Review edits
   and approvals are protected by a revision check and writer lock. Use a freshly
   started score editor after recovery: the workbook itself is not updated with
   recovered answers or reasoning. Previously reviewed or edited rows are excluded.
   The private retry history retains attempt details and any grades recovered
   before an interruption or review conflict, but there is no automatic import
   or resume for those staged grades.
   Bounded transport retries may handle transient failures; after exhaustion report
   failed counts/questions/error codes. Offer manual marking, quota investigation or
   user-approved `retry-grading`; never add blind retry loops. Retry is previewed and
   separately cost-consented, and preserves manual review history.

3b. **Review-aids menu before review**:
    Use grouped add-on menus, not per-step skip prompts. Offer once, reusing any
    recorded choice: no grouping, free word-overlap grouping, or paid meaning-based
    grouping (embeddings). Unanswered extras do not waive or block mandatory
    human score review. Explain that grouping helps human review but does not
    change or approve marks. A default is not the user's choice; do not wait
    for the teacher to know or request embeddings.
    `review-grading` provides local word-overlap grouping with no eager paid
    network calls. `cluster-answers --exam /private/exam.yaml [--threshold 0.82]`
    without embedding flags only reports that editor grouping is available;
    it does not generate a separate lexical grouping artifact.
    Optional exact `amazon.titan-embed-text-v2:0` embeddings use boto3 `InvokeModel`
    inside actual deterministic bounded Strands tool execution, not Converse,
    an autonomous agent or a direct fallback.
    Preview `cluster-answers --preview-embedding --exam /private/exam.yaml
    --model-config /private/config.yaml` for the exact target/model/request upper
    bound and review revision; paid repetition requires `--confirm-cost --revision
    EXACT_PREVIEW_REVISION`. Precomputed results are immutable and bound to review
    revision/configuration/cache identity. `review-grading --confirm-cost` enables
    lazy optional paid embedding tools; opening the editor does not call AWS.
    Existing private artifacts are not approval; see
    [configuration resolution](configuration.md#embedding-configuration-resolution).
    Local word-overlap grouping remains available; metadata identities are excluded.
    Embedding caches contain sensitive student data and need explicit retention
    decisions. Inputs are bounded to 8192 UTF-8 bytes with no tokenizer/truncation;
    request bounds/dimensions and input-only reviewed pricing are mandatory.
4. **Start `review-grading --exam /path/to/exam.yaml` yourself**, verify the
   interactive editor responds, and give the teacher the full private local
   URL including its fragment token. Keep it running for review and stop it
   after verifying current human approval or cancellation. Do not substitute
   a static preview or instruct the teacher to launch it as the default.
   If precomputed embeddings were selected, start with their existing
   `--model-config /private/embedding.config.yaml` so saved groups load;
   omit `--confirm-cost` unless lazy paid tools were separately authorized.
   For no grouping, use the editor's ungrouped view.
   The score editor presents a one-page blind
   marksheet per question (hiding student IDs during question review), groups
   similar answers together under similarity banners with a dedicated `📌 Grouped`
   toggle button, lets the teacher sort by clicking table headers (`Answer`, `Script`,
   `Mark`, `Answer Similarity` or `Group Similarity`, `Status`), filter to only rows requiring a mark/review
   (`Needs Mark ⚠`), expand bounding boxes (`Expand Box`), resize or zoom/pan
   handwriting crops (`+Context` / `Full Page`), toggle columns, and edit marks,
   answers, and reasoning inline (display, grouping, filter, and sort preferences
   persist across questions). Answer similarity reflects alignment with the marking
   scheme; in grouped view, group similarity instead compares answers
   with their group representative. Empty answers are assigned group similarity
   1.0; this does not indicate a correct answer or a full mark. The question details, controls and table header stay
   visible while scrolling the marksheet; on small screens the pinned controls can
   be scrolled separately. The question and marking scheme are open by default;
   collapse the heading to one line, or open Review menu for assignment-wide actions.
   In grouped view, blank answers with a valid zero mark
   appear last; unscored answers and those needing manual marks remain elsewhere.
   Blank answers still require human review.
   Each multi-answer group has a mark field: confirming it replaces the manual
   marks for the shown group members and leaves them unreviewed for inspection.
   Answers without a similar group appear under "Ungrouped answers"; they are
   not necessarily similar and are not changed by another group's mark.
   - **All Questions Status Modal (`Alt+S`)**: A live overview dialog showing
     review completion for all questions and identity matching, filtering by
     "Incomplete Questions Only", and allowing instant keyboard (`Enter`) or mouse
     jump to any question.
   - **Batch Review Confirmation (`Ctrl+Enter`)**: "Confirm Question Reviewed"
     blocks the entire confirmation if any mark is empty, non-numeric, or outside
     the question's range, including marks hidden by a filter. After marks are
     corrected, it and "Match OCR IDs" save items in one batch request (`/api/save-batch`).
   - **Review Reset / Rollback (`/api/reset`)**: The "Reset Review" button allows
     safely rolling back all edits and review flags to the fresh AI grading output,
     automatically creating a timestamped backup in `grading/review-history/`.
   - **Strict Human Approval Gate (`Alt+A`)**: "Approve Entire Assignment"
     strictly requires 100% human review of student identities and all questions
     before approval can be granted, and writes approval in a single instant batch
     without slow sequential workbook writes.
   - **Keyboard Shortcuts**: `Alt+S` (Questions Status), `Alt+A` (Approve Assignment),
     `Ctrl+Enter` (Confirm Question Reviewed), `Alt+G` (Focus 1st Row), `Alt+R` (Needs Mark),
     `Enter` / `↑↓` (Row navigation), `Alt+M` (Toggle Row Reviewed), `Alt+Z` (Zoom Row),
     `Alt+V` (View Mode: Crop/+Context/Full Page).
   Review identities and each answer against the crop or expanded/full page, edit text
   and marks, then explicitly mark every item reviewed. The approval button asks
   for confirmation and uses the same validator as `approve-grading`. Once review
   and approval are complete, stop the local `review-grading` server. Do not leave spreadsheet editors open:
   non-cooperating applications can race with saves. Prior workbook versions
   remain in private `grading/review-history/`; edits invalidate approvals.
   Investigate a stale `.score-review.lock` before removing it; never remove a
   live lock. Alternatively inspect `grading/review.xlsx` against the scripts.
   `Scripts` needs distinct roster IDs and `reviewed=yes` for each script.
   `Marks` requires every row reviewed. Edit `answer` and `reasoning` to
   correct the OCR or feedback. Failed or flagged grades, and any corrected
   answer (including clearing it), require a `manual_mark`. When changing a
   mark, also verify that the reasoning remains appropriate. Script indices
   start at zero and images are in `grading/images`. A human must check OCR
   and feedback, not just numbers.
   The editor displays similarity for new runs and can calculate a per-answer
   suggestion after the teacher enters a threshold and increment. It does
   not use moderation and is unavailable for corrected or older answers
   lacking similarity. Explicitly copy and save any desired manual mark;
   calculating a suggestion does not change the grade.
   The read-only comparison table shows one question across students; filter
   by review status or flags, sort by script or effective mark, and open a
   row for individual review. It shows saved values, not unsaved edits; use
   its refresh button after external changes. It never approves or saves marks.
   The crop controls preview pixel-coordinate adjustments on the current
   question page without saving them or changing grading. To use changed
   shared or per-script crops for a paid regrade, follow the separate
   proposal, review and consent procedure in `regrading.md`.
   The comparison table can also preview similarity-based suggestions for
   that question. After checking the saved answers and moderation, explicitly
   select suggestions and confirm applying them. Selected manual marks become
   unreviewed drafts, even if they were previously reviewed; other rows remain
   unchanged. Corrected answers and unavailable similarities are ineligible.
   Existing approval becomes stale and the saved review history is retained.
   Optionally run `check-grading-review --exam /path/to/exam.yaml` for
   read-only discrepancy diagnostics; add `--run CHILD` for a child run.
   It reports missing, duplicate, unreviewed and invalid identities or marks,
   plus the first error from the approval validator. Output is private.
   Exit status 1 means discrepancies or an input error; status 0 does not
   mean the teacher has reviewed or approved the work.
5. After explicit approval in the editor or via `approve-grading --exam
   /path/to/exam.yaml --confirm-reviewed`, offer one multi-select output menu:
   marked reports, statistics, AI feedback, Word/PPT, visual infographics,
   Moodle export and email. Offer retention at finish.
   The teacher may not know these features exist; do not list only command
   names or interpret "next step" as a selection. Infographics must be offered
   here even if their analysis-approval prerequisite is still pending.
   If marked reports were selected, run `report --exam /path/to/exam.yaml`. Inspect the
   workbooks and scored PDFs before sharing. The score workbook maps reviewed
   students to numbered PDFs; samples use ranked score strata. `Answers` and
   `Reasoning` use reviewed text; their `Raw` counterparts retain model output.
6. If offline overall, class and question statistics were selected, run `analytics --exam
   /path/to/exam.yaml`. It requires current approved scores and writes
   `analytics/statistics.xlsx` and question box-plot PNGs from reviewed marks;
   it makes no AI calls. Box plots use 1.5-IQR whiskers and show outliers,
   with at most 20 questions per image. Overall/class pass counts and rates
   default to >= 40% of approved total marks; explicit exam policies override
   that default. Per-question pass results remain blank without a policy.
   Per-question thresholds and equality behavior must be set
   before approvals; see configuration.md.
7. Reuse the output-menu decisions; do not ask each again. If analysis is
   declined, explain unavailable dependent reports without collecting more
   skip answers. If **AI qualitative analysis** was explicitly selected, preview
   `ai-analysis --exam /private/exam.yaml --model-config /private/config.yaml
   --region us-east-1`. It sends student
   answers and costs money; add `--confirm-cost` only after consent. Review and
   correct every row in `ai-analysis/review.xlsx`, mark `reviewed=yes`, then explicitly
   `approve-analysis --exam /private/exam.yaml --confirm-reviewed`.
   After analysis approval, ask text-only versus visual reports if that choice
   is unresolved; otherwise reuse the teacher's explicit selection. Standard
   Word/PPT does not imply image-generation consent.
   `advanced-report --exam /private/exam.yaml` generates an offline text-only
   teacher DOCX and editable 16:9 class PPTX from approved analysis.
   Preserve an existing report with a fresh `--report-name reports-revised`;
   do not edit the approved analysis configuration.
   Optional `--infographics --image-model-config /private/image.config.yaml
   --report-name reports-illustrated` previews offline without consent or writes;
   the paid repeat requires `--confirm-cost`, source/configuration approval
   rechecks and a unique report name. Explicitly select ACTIVE
   `us.stability.stable-image-control-sketch-v1:0` with us-east-1 entry and reviewed
   US routing, or legacy Core in us-west-2. Both use boto3 `InvokeModel` inside actual bounded
   Strands `@tool.stream` execution. Request budget is integer 1..100; one PNG,
   3:2 aggregate-chart references for Control Sketch, or fixed 3:2 text-to-image
   for Core, standard pricing quality.
   Reviewed per-image pricing/provenance is mandatory. Send aggregate/question
   analysis only, no student IDs/names/raw answers. Control Sketch references
   are locally rendered charts, hashed in the preview and labelled not model output.
   No arbitrary editing/uploaded reference images,
   arbitrary image models or direct SDK/external image-skill fallback.
   Review images/documents/scores before sharing: precise text/infographic
   correctness is not guaranteed. Failed/unpriced attempts may charge.
   Core can be blocked after 30 days without account usage; AVAILABLE metadata
   is not eligibility. Do not retry or silently switch backends. Preserve the
   private `failure.json`, incomplete manifest and cost journals on failure.

For an approved parent needing one-question regrading, read
`regrading.md`. Child-specific review, reports and later stages use `--run`
and never replace the original run.

## Validation and failure handling

Approvals bind to input hashes; changes invalidate them. Reports have a
completion marker at `reports/manifest.json` and contain the review and
approval hashes. Reports already generated do not automatically disappear
when input changes; never share partial or stale reports. Pass-only samples
require both explicit pass settings before the run; no threshold is assumed.
Failed or flagged model outputs are not silently accepted as zero.

### Transient errors, Amazon Bedrock quota exhaustion and retry governance

Strands transport uses bounded retries for transient failures; do not assume a failed call was unbilled.

When API operations exhaust their built-in retry attempts:
- **No blind Python loops**: Never write ad-hoc retry scripts (`scratch/*.py`), while-loops, or automatic restart scripts. If Amazon Bedrock quota is exhausted, blind retries prolong failures and can incur charges.
- **Human-in-the-loop notification**: The agent must inspect `results.json` and report error diagnostics to the user (failure count, question numbers, error types: 429 Quota / 504 Timeout / 5xx Server Error).
- **User decision required**: The agent must prompt the user to choose:
  1. Inspect quota, then separately preview/consent to targeted `retry-grading`.
  2. Grade the failed items manually in `review.xlsx` without additional API calls.
- **Targeted retry and re-run commands**: After explicit retry consent or reviewed
  bounding-box adjustments (see `regions.md`). Metadata-first originals recheck
  all IDs before answers. Completed legacy/child retries retain their existing
  reviewed identity workflow; do not reinterpret corrected raw OCR as approval:
  - `handwriting-grader retry-grading --exam /path/to/exam.yaml`: Retries failed marks and completes unmoderated questions. Teacher edits are preserved in the workbook and a previous copy is saved in `grading/review-history/`. Affected questions and identities must be reviewed again, even if retry is interrupted. Do not edit the workbook while retry is running; if it changes, retry stops rather than overwriting it.
  - `handwriting-grader retry-grading --exam /path/to/exam.yaml --re-ocr-id`: Re-runs student ID OCR for all scripts using the approved bounding box.
  - `handwriting-grader retry-grading --exam /path/to/exam.yaml --re-ocr-metadata`: Re-runs metadata in groups of up to six scripts (18 images); payload limits still apply and every identity needs human verification.
  - `handwriting-grader retry-grading --exam /path/to/exam.yaml --question <Q_NUM>`: Re-grades and re-moderates a specific question using its approved box.
  Always preview the action plan without `--confirm-cost`, obtain explicit user cost confirmation, and rerun with `--confirm-cost`. The command updates `results.json`, syncs manifest hashes to current region approvals, and updates `review.xlsx` while preserving existing manual reviews.

Runs refuse overwrite. Supported interrupted grading checkpoints can resume
with `resume-grading --exam /path/to/exam.yaml`; preview the recorded target
and obtain consent before adding `--confirm-cost`. In-flight requests can
repeat and be billed; completed failures still need manual review. Older
checkpoints and runs with existing review workbooks cannot be resumed.
Source changes require a fresh output directory, preparation, review and approvals.
Bounded offline scanner registration runs before provider calls; uncertain pages
stop with page/script details. Preserve raw and registered images and hash-bound
evidence; do not reorder or silently regenerate approval-bound evidence.
Investigate any stale `processing.lock` and never remove a live lock.
Optional OCR/grading/moderation, annotation, rubric-extraction and analytics
caches contain sensitive data.
Shared caching needs an explicitly configured private, user-owned directory;
it has no automatic cleanup and can become stale as model behavior changes.
Web Answer fact-checking never grants rubric approval. Preserve partial runs
and never delete them automatically.
Calls already made may be billed even if grading fails. These approvals are
local records, not tamper-proof audit logs. Email requires separate review.
