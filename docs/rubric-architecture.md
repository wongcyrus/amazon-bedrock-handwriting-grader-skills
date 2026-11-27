# Rubric Extraction, Verification & Approval Architecture

This document describes rubric schemas, Strands extraction, native Web Answer fact-checking and separate human approval in Amazon Bedrock Handwriting Grader Skills.

---

## 1. Rubric Architecture & Excel Schema

A valid marking scheme is structured into an Excel workbook (`output/rubric/rubric.xlsx`) on sheet `Marking Scheme` with the following mandatory columns:

| Column Header | Type | Description |
| :--- | :--- | :--- |
| `question_number` | String/Int | Question key (e.g. `Q1`, `1a`, `Question 2`) |
| `question_text` | String | Full question text provided to students |
| `marking_scheme` | String | Detailed criteria, model answer, mark allocation rules |
| `marks` | Float/Int | Maximum marks allotted (must be finite, $> 0$) |

Validation rules (`rubric.py`):
- No empty question numbers or zero maximum marks.
- No formula cells (values must be evaluated text or numbers).
- Question numbers must resolve to unique keys via `question_key()`.

---

## 2. DOCX Extraction Pipeline (`extract-rubric`)

When a teacher supplies a Word document (`exam.marking_scheme: scheme.docx`), `extract-rubric` extracts questions and marks into structured Excel through Strands `BedrockModel`:

1. **Extraction Pipeline**:
   - `mammoth` extracts raw text and tables from DOCX.
   - Sends criteria to the exact configured Amazon Bedrock model ID and validates the response with a Pydantic schema:
     ```python
     class RubricQuestion(BaseModel):
         question_number: StrictStr
         question_text: StrictStr
         marking_scheme: StrictStr
         marks: float
     ```
   - **Sub-Question Granularity**: The prompt requests separate individually marked sub-parts with combined labels and individual marks. Verify extraction manually; this is not a quality guarantee.
   - Writes `output/rubric/rubric.xlsx`.
2. **Safety Gate**:
   - Preview shows prompt shape and target model.
   - Requires explicit `--confirm-cost`.

---

## 3. Cited Fact-Checking (`verify-rubric`)

`verify-rubric` uses native managed AgentCore Web Answer through actual Strands
`MCPClient` to a **pre-existing IAM-authenticated AgentCore Gateway WebAnswer
target**. It is not Browser or third-party search, and provisions nothing.
IAM/SigV4 credentials come from `amazon_bedrock.profile`/`AWS_PROFILE`;
no API keys belong in configuration. Gateway and Bedrock regions must match,
currently us-east-1 only. Processing uses geographic cross-region inference
within the supported geography, not a strictly in-region guarantee.

```sh
handwriting-grader verify-rubric --exam /private/exam.yaml \
  --model-config /private/config.yaml --region us-east-1
```

This preview performs no network calls. Add `--confirm-cost` only after separate
data/cost consent and current manually verified Web Answer request pricing.
Execution makes one WebAnswer MCP call per rubric question, bounded by
`agentcore_web_answer.max_queries` (default 20); there is no `max_results`.
The managed service internally performs multiple searches and model synthesis;
our application makes no extra `BedrockModel` synthesis call and requires no
separately priced synthesis model.
Queries contain rubric/question material only, 1..30000 characters, no student
data. Preserve all structured answer blocks, their citations and source URLs
in DOCX, XLSX and manifest outputs, not just the first block. Sources may be
missing/inaccurate: human accuracy/source review is mandatory.
Verification **cannot approve a rubric**.

See [Web Answer configuration and pricing](model-configuration-and-caching.md#managed-agentcore-web-answer)
and the [official managed connector](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-target-connector-web-answer-tool.html).
No new paid or infrastructure resources are authorized. Web Answer/Gateway charges
are separate; request-price estimates exclude Gateway infrastructure/transport
charges and are not invoices. Never guess rates.

---

## 4. Cryptographic Binding & Approval (`approve-rubric`)

Before grading can commence, a human teacher must explicitly review `rubric.xlsx` and run:
```bash
handwriting-grader approve-rubric --exam exam.yaml --confirm-reviewed
```

This generates `output/rubric/approval.json`:
```json
{
  "version": 1,
  "rubric_sha256": "3a7bd2...",
  "approved_at": "2026-11-20T10:20:00Z"
}
```

**Anti-Tampering Rule**: During grading, the SHA-256 hash of `output/rubric/rubric.xlsx` is recomputed. If any mark, criteria, or question text was modified without re-approval, the grading pipeline immediately halts.
