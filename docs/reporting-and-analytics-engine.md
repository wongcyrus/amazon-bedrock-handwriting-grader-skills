# Reporting, Offline Analytics & AI Feedback Engine

This document describes the student grade slip generation, class scorebook compilation, offline statistical analytics, and AI analysis pipeline in Amazon Bedrock Handwriting Grader Skills.

---

## 1. Grade Reports & Annotated PDFs (`report`)

Invoked via `handwriting-grader report --exam exam.yaml [--run CHILD_RUN]`:

### 1.1 Excel Scorebooks
- `output/reports/score_report.xlsx`: Master class grade sheet mapping each student to reviewed total marks and the assigned PDF path.
- `output/reports/details_score_report.xlsx`: Granular sheet containing `Answers` and `Reasoning` from human-reviewed marks, plus `AnswersRaw` and `ReasoningRaw` preserving model initial output for audit comparison.

### 1.2 Individual Scored PDFs
- Generates `output/reports/pdfs/<ID>_<NAME>_script-00001.pdf`, for example
  `001_One_script-00001.pdf`. IDs and names come from approved identities and the
  roster, not unreviewed OCR. Leading zeroes and Unicode names are preserved;
  unsafe characters are replaced and long components shortened. The script suffix
  prevents filename collisions. Scorebook paths and email attachments use these names.
- Existing version-1 reports retain their original index-only filenames and remain
  usable with PDF integrity checks. They are not automatically renamed.
- Each student's original scanned script is overlayed with teacher-approved question marks and total marks.
- `output/reports/all.pdf`: Concatenates all individual grade slips in script order mapped to reviewed identities for print batching.
- `output/reports/sampleOfN.pdf`: Ranked top/middle/bottom samples where cohort size permits; `sampleOfN_only_pass.pdf` uses the default >= 40% overall pass rule or an explicit exam policy when enough passing students are available.

---

## 2. Offline Statistical Analytics (`analytics`)

A pure-Python offline computation engine (`analytics.py`) that makes zero network or model calls:

### 2.1 Statistical Calculations (`statistics.xlsx`)
- Mean, Median, Standard Deviation, Interquartile Range (IQR), Minimum, and Maximum scores.
- Per-question facility index (difficulty level) and discrimination index.
- Overall/class pass rates and counts default to >= 40% of approved total marks. Explicit `reporting.pass_mark` and `reporting.passing_includes_equal` override the default together; per-question pass policies remain opt-in.

### 2.2 Question Box Plots (`question-boxplots-*.png`)
- Generates publication-ready box plots using Matplotlib.
- Displays 1.5-IQR whiskers, median lines, and highlighted outlier points.
- Groups up to 20 questions per image for clear legibility.

---

## 3. AI Performance Analysis (`ai-analysis` & `approve-analysis`)

Generates draft pedagogical feedback through Strands `BedrockModel` using exact
Amazon Bedrock analytics/student-feedback model IDs (`advanced.py`).
Preview with `--model-config /private/config.yaml --region us-east-1`; obtain data/cost
consent before `--confirm-cost`. No accuracy or pedagogical quality is guaranteed.
1. **Student Strengths & Weaknesses**:
   - Analyzes each student's question-by-question performance and drafts targeted next steps.
2. **Question Misconception Diagnosis**:
   - Compares high-scoring and low-scoring answer samples per question to identify common student misconceptions.
3. **Class-Wide Curriculum Review**:
   - Synthesizes class-level topics requiring re-teaching.
4. **Human Review Gate (`ai-analysis/review.xlsx`)**:
   - Every student feedback item and question analysis must be reviewed by the teacher and marked `reviewed = yes`.
   - Approved via `approve-analysis --confirm-reviewed`.

---

## 4. Advanced Office Reports (`advanced-report`)

1. **Teacher Report (`teacher-report.docx`)**:
   - Generates a text-only executive Word document with class overview, question breakdown, and individual student feedback. Infographics are not embedded in this file.
2. **Class Presentation (`class-presentation.pptx`)**:
   - Generates PowerPoint presentation with a native editable bar chart and slide-by-slide question breakdowns from approved analysis.

`advanced-report --exam /private/exam.yaml` creates standard Word/PPT reports
offline without model configuration and requires current analysis approval.
Optional image generation supports only `stability.stable-image-core-v1:1` in
us-west-2, through boto3 `InvokeModel` inside actual deterministic bounded Strands
`@tool.stream` execution. It is not `BedrockModel` or a direct fallback.
Core is **LEGACY since 2026-11-09**, scheduled **EOL 2027-05-09T08:00Z**:
explicit opt-in, never a core-grader default or new active-model recommendation.
Existing access may be required; read-only setup-account authorization does not
promise another account's access. No image inference or subscription was made.
Review the preview's LEGACY warning and recheck lifecycle/access; no alternative
third-party generative provider or fallback was verified.

```sh
# Offline preview/preflight; no consent, network or output writes.
handwriting-grader advanced-report --exam /private/exam.yaml \
  --infographics --image-model-config /private/image.config.yaml \
  --report-name reports-illustrated
```

Only after explicit data/cost consent repeat with `--confirm-cost`. The separate
private image file sets `amazon_bedrock.region: us-west-2`,
`models.analytics_image: stability.stable-image-core-v1:1` and
`image_options: {max_requests: 100}` (integer 1..100). Require actual reviewed
per-image pricing and same-day exact model/endpoint/region provenance with
`kind: image`, `size: '3:2'`, `quality: standard`, `unit: USD per image`;
see [configuration](model-configuration-and-caching.md#separate-image-configuration-for-infographics).
One PNG per request, text-to-image only, fixed 3:2 aspect ratio and standard
pricing quality; no editing/reference images or arbitrary image model support.
Only aggregate/question analysis is transmitted, no student IDs/names/raw answers.
Recheck source/configuration approvals and use a unique report name.
Review every generated image: precise text/infographic correctness is not
guaranteed. Actual-rate estimates are not invoices; failed/unpriced attempts
can still incur charges. No infrastructure is provisioned.

### Preserved report folders

Preserve earlier reports in a fresh named folder without changing the model
configuration bound to approved analysis:

```sh
handwriting-grader advanced-report --exam /private/exam.yaml \
  --report-name reports-revised
```

The new outputs are under `output_dir/ai-analysis/reports-revised/`:

| File | Contents |
|---|---|
| `class-presentation.pptx` | Editable score chart and reviewed class/question analysis. |
| `teacher-report.docx` | Reviewed class/question analysis and student feedback, text-only. |
| `manifest.json` | Report completion and provenance. |

Open the PPTX in the **new named folder**, not the earlier offline `reports/`
folder or a failed attempt's folder. Existing reports are not updated or renamed.
If the destination exists, choose a fresh `--report-name`; overwriting is refused.
Review all text, scores and charts before sharing. Optional paid embeddings and
Web Answer verification have separate [configuration/pricing/consent](model-configuration-and-caching.md#embedding-configuration-resolution)
requirements; neither is needed for offline grouping or reports. Optional image
generation likewise needs separate consent. Model output never grants human
approval or dispatch consent.
