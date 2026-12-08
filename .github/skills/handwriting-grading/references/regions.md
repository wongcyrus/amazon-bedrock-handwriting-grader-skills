# Manual region review

## Prerequisites

- Successful offline preflight for input validation. There is no required
  scan-marker stage or heuristic orientation/order check.
- **Approved rubric (`output_dir/rubric/rubric.xlsx` + `approval.json`)**: Always extract/import
  and approve the rubric (`approve-rubric --confirm-reviewed`) before running `suggest-regions`
  so the Strands Amazon Bedrock request includes the finalized question IDs; teachers still check coverage.
- The project's Python environment (PDF rendering uses pure-Python `pypdfium2`; no Poppler install needed).
- An approved output location; `output_dir/regions` must not already exist for
  initial preparation. When resuming prepared regions, verify and reuse the
  existing run; do not prepare again or replace its evidence.

## Procedure

**CLI-only paid execution:** proposals use `handwriting-grader suggest-regions`,
not assistant-written inference scripts or direct model-client calls.
Synthetic diagnostic requests have the same boundary; no documented standalone
paid diagnostic command exists. If the CLI cannot perform an operation, stop
and explain it. Inspect retained errors/read-only metadata and require explicit
repository-change authorization before adding and testing a first-class feature.
Do not silently substitute locally measured boxes for genuine model suggestions.

1. Run `handwriting-grader prepare-regions --exam /path/to/exam.yaml`.
   It renders the first script into `output_dir/regions/images/`; it does not
   make model calls or modify the original PDF.
2. Optional Amazon Bedrock proposals: run `suggest-regions` with `--exam`,
   `--model-config /private/config.yaml --region us-east-1`.
   Layout proposal calls use actual Strands `BedrockModel`; local manual drawing
   needs no paid calls.
   The command previews the target and image count without sending anything.
   Obtain the user's explicit approval for data transfer and charges before
   repeating it with `--confirm-cost`. One page is submitted per request;
   retries or partial failures can add cost. Check model access and current
   pricing separately. A failure is not proof that no requests were billed.
   Failed attempts retain private service details/request IDs when available in
   `regions/telemetry/bedrock_failures.jsonl`; their unknown usage is UNPRICED,
   not zero. Preserve the file and inspect the actual error before proposing
   separately consented diagnostics or recovery. Never retry merely to expose
   an error message, silently change request options, or fabricate an explanation.
3. **The assistant starts the interactive editor**, not just instructions for
   the teacher to start it:
   `handwriting-grader review-regions --exam /path/to/exam.yaml`.
   This is a local HTTP server with a live editable canvas, not a static HTML
   export. Verify that the process is running and its localhost page responds;
   verify the authenticated `/api/state` read-only endpoint when possible.
   Give the teacher the complete printed private localhost URL, including
   `/#TOKEN`, and explain that the fragment authenticates the editor.
   Do not publish the token, store it in the output index or send it to external
   services. Opening the editor makes no paid requests.
   Keep the server running across turns while the teacher edits, using the
   execution tool's supported persistent/background mode. Do not start it as a
   short-lived command that will be terminated before the teacher can use it.
   If persistent hosting is unavailable, disclose that limitation and give the
   exact command for the teacher to run in a separate terminal.
   **Do not substitute static HTML, screenshots, crop previews, `xdg-open` or a
   chat approval form for the interactive editor.** Previews are supplementary.
   Use an offline/manual alternative only if the teacher explicitly requests it
   or the server cannot be made available, and explain the remaining review gates.
   If the teacher asks "how to review", direct them to this running editor and
   explain its actual controls. Do not respond only with a file path or a command
   for opening a static preview. Do not claim the editor is ready until its
   responsiveness has been verified.
4. When AI suggestions exist, they are automatically loaded across all pages
   on startup. The Load AI suggestions button can also reload them across all
   pages. On each page, adjust boxes (drag to draw with live preview, move,
   resize with handle, relabel, delete, or nudge a selected box with Arrow
   keys / `Shift+Arrow` and remove with `Delete`/`Backspace` when the canvas
   is focused). Click **Save and mark reviewed** on each page. Check all answer and
   metadata regions; the ID box must be on the first page.
5. After checking every page and box, the teacher clicks **Approve all regions**.
   The assistant must not click approval controls, mark pages reviewed, submit
   approval API requests or infer review from a saved draft on the teacher's
   behalf. The editor writes `annotations.json` and a separate hash-based
   `approval.json`. Verify the approval is current against the actual source,
   configuration, images and annotations before moving on.
   Stop the local `review-regions` server after verified approval or cancellation;
   do not stop it while the teacher is still reviewing.
   Only for an explicitly chosen offline/manual alternative, after the teacher
   reviews and edits `annotations.json` directly, run:
   `handwriting-grader approve-regions --exam /path/to/exam.yaml --confirm-reviewed`.
   Saving another edit invalidates approval; source PDF, page images or configuration
   changes block the run.

## Scan and crop review

New-run grading uses bounded offline four-quadrant FFT registration to align
rendered copies to the approved layout before cropping or provider calls. At least
three reliable landmarks must agree; conflicting landmarks, insufficient agreement
or other uncertainty stop with exact PDF page/script numbers. Sparse, blank or
faint pages also stop when they lack enough reliable landmarks, even if filtered
ink maps are identical. There is no automatic page flipping, reordering or
perspective correction.

Canvas normalization is bounded to output/input scale factors 0.9–1.1 with at
most 1% relative aspect-ratio difference. Additional content scale is limited to
0.90–1.10, rotation to 5 degrees and translation to the smaller of 150 pixels or
10% of the shorter page side. Out-of-bounds or uncertain pages require source
inspection, not blind stretching or another paid request. Alignment cannot recover
clipped data or establish scan completeness, order or identity. Review the first
script's orientation and page order when approving regions.

The source PDF and approved region images remain unchanged. Each new run preserves
raw rendered pages in `grading/original-images/`, registered copies in
`grading/images/`, and per-page transformations, confidence and hashes in
`grading/scanner-alignment.json`. Review and recovery validate this hash-bound
evidence. Retries and child regrading reuse saved images and child lineage retains
the parent evidence; existing runs are never silently realigned.

After region confirmation, extract all students' ID/CLASS/NAME metadata before
scanning or grading any answers. IDs must be nonempty, unique and exactly cover
the expected PRESENT roster (full roster without attendance). Scan order need not
equal roster order; preserve leading zeroes. A failed gate stops answers and saves
exact 1-based source PDF page/script diagnostics in private `grading/id-check.json`,
plus an incomplete metadata checkpoint, not a completed review workbook.
Tell the user which source pages to inspect; do not infer missing pages from
roster row order. A passing diagnostic is not human approval or proof of correct
identity interpretation or other pages' order/completeness.

For unchanged inputs, preview `resume-grading` and obtain new cost/data consent
before re-extracting missing or invalid saved metadata. Known-rejected cached
metadata must not be replayed; all IDs are checked again before answers.
For incorrect boxes on an unapproved completed run, review and approve corrected
regions, then preview targeted `retry-grading --re-ocr-id`, `--re-ocr-metadata`
or `--question Q`. Metadata-first original-run recovery enforces the ID gate.
Child regrading retains current human-approved parent identity lineage.
For separately reviewed answer-crop changes, see [child regrading](regrading.md).
Teacher identity and score review remain required.

Source corrections require a fresh output directory, preparation, review and
approvals. Existing images, including older aligned images, and approval-bound
evidence are never silently regenerated or modified. Restore missing evidence
only from a verified exact backup with permission.

## Limits

The editor does not compare the rubric, but grading requires the approved
labels to match it. The user must verify the layout applies to all scripts.
Duplicate canonical labels are blocked because the original
grader cannot safely process them. The editor is local-only, not a hosted
multi-user application. Its approval record is not a tamper-proof audit log,
and grading enforces it. Offline tests do not establish live handwriting quality,
spatial precision or speed. No inference benchmark has been performed.

If preparation detects an existing run, stop and ask the user to choose a new
output directory. Do not delete the existing run to retry.
