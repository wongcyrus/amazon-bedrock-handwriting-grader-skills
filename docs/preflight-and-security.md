# Preflight, Input Validation & Security Model

This document specifies the preflight verification system, input validation rules, and security model of Amazon Bedrock Handwriting Grader Skills.

---

## 1. Security & Privacy Philosophy

The grading pipeline operates on student educational records (scanned handwriting,
student IDs, academic rosters and teacher evaluations). Local gates reduce accidental
disclosure; paid Amazon Bedrock stages explicitly transfer data outside the local machine:

1. **Zero Unintended Network Calls**: Preflight, offline attendance, offline analytics, report generation, and region editing make zero external API or network calls.
2. **Path Containment & Jail Separation**: Input directories (roster, scan PDF, marking scheme) must be strictly separated from output directories to prevent recursive overwrites or accidental data loss:
   ```python
   if output and any(p == output or output in p.parents for key, p in paths.items()):
       errors.append("output_dir contains an input file; choose a separate output directory")
   ```
3. **Explicit Cost & Privacy Gates**: Generative stages (`suggest-regions`, `extract-rubric`, `grade`, `regrade`, `ai-analysis`) transmit data through actual Strands `BedrockModel` only after explicit cost/data consent (`--confirm-cost`) and current manual pricing verification. Optional Titan embeddings and Stability Core image generation use boto3 `InvokeModel` inside actual deterministic bounded Strands tool execution; `verify-rubric` uses actual Strands `MCPClient` and a pre-existing IAM-authenticated AgentCore Gateway WebAnswer target. Each needs separate consent and reviewed pricing; previews make no paid requests.
4. **Email Dispatch Double-Gate**: Email preview writes private local artifacts but sends nothing. Transmitting emails requires two distinct human gates:
   - `approve-email --confirm-reviewed` (validates exact recipient list and attachments).
   - `send-email --confirm-send` (authorizes actual SMTP dispatch).

---

## 2. Preflight Validation (`preflight`)

Invoked via `handwriting-grader preflight --exam exam.yaml`, this stage validates structural integrity without creating any files:

### 2.1 Exam Configuration Schema
`exam.yaml` must contain `exam` and `layout` mappings:
- `exam.name`: Non-empty exam title.
- `exam.roster`: Path to Excel workbook (`.xlsx`).
- `exam.roster_sheet`: Name of the sheet containing student data.
- `exam.scanned_pdf`: Path to multi-page scanned PDF.
- `exam.marking_scheme`: Path to DOCX or XLSX rubric.
- `exam.output_dir`: Designated output folder.
- `layout.pages_per_student`: Positive integer $N \ge 1$.
- `layout.same_layout_for_all`: Must be confirmed `true` (heterogeneous layouts across students are rejected).

### 2.2 Roster Integrity Checks
The Excel roster must contain:
- Exactly one column matching `ID`, `NAME`, and `CLASS` (case-insensitive).
- No rows with missing `ID`, `NAME`, or `CLASS`.
- Zero duplicate student IDs (fails fast if duplicates exist).
- Formatted leading zeroes: Excel string vs integer preservation.

### 2.3 Scanned PDF Geometry & Page Mathematics
The total page count $P$ in `scanned_pdf` is read via `pypdf.PdfReader`:
- Must satisfy: $P = S \times N$, where $S$ is the present student count and $N = \text{pages\_per\_student}$.
- If $P \pmod N \ne 0$, preflight fails immediately with a page-count mismatch error.

## Amazon Bedrock and offline-review boundary

Preflight does not validate credentials, model access, quality, quota, region
policy or human approval. Paid calls use exact Amazon Bedrock model IDs and the
canonical regional runtime endpoint, derived from `amazon_bedrock.region`.
Use the AWS default credential chain with IAM roles/Identity Center; optional
config `profile`/environment `AWS_PROFILE` selects a profile. No keys belong in
YAML or command history. Independently review retention/compliance policy.
Generative text/image input uses actual Strands `BedrockModel`; Titan embeddings
and Stability Core images use actual bounded Strands tools, and Web Answer uses
actual Strands `MCPClient`, never a direct SDK fallback.

Review and answer clustering default to cached/local lexical grouping; opening
the editor does not call AWS. `review-grading --confirm-cost` enables lazy optional
paid embedding tools; paid clustering needs the exact preview review revision.
Managed Web Answer uses SigV4 with the same profile/region, no API keys, Browser,
third-party search or provisioning. `verify-rubric` previews without network and
needs separate `--confirm-cost`; one WebAnswer MCP call per rubric question,
no extra application `BedrockModel` synthesis call. Queries (1..30000 characters)
contain no student data. Preserve all structured blocks/citations/source URLs in
DOCX/XLSX/manifest; sources may be missing or inaccurate, so human review is
mandatory and verification cannot approve a rubric. Current entry availability is
us-east-1 only; processing uses geographic cross-region inference within the
supported geography, not a strictly in-region guarantee.
Optional image generation supports only Stability Core in us-west-2: aggregate/
question analysis only, no student IDs/names/raw answers, one PNG, fixed 3:2
aspect ratio, standard pricing quality, bounded requests and separate consent.
Source/configuration approvals are rechecked; no editing/reference images or
arbitrary image model support. Preview/preflight is offline and writes nothing;
standard Word/PPT reports remain offline without model configuration. Human image
review and a unique report name are mandatory.
See [optional configuration/pricing](model-configuration-and-caching.md#embedding-configuration-resolution).
After approved regions, ALL-script metadata must pass complete, unique exact
PRESENT-roster ID coverage before answers; every recovery rechecks the invariant,
using current approved parent identity lineage and fresh review for child runs.
Before provider calls, bounded offline scanner registration stops on uncertainty
and preserves hash-bound raw and registered pages. It is not an orientation/order check.
Local browser servers use loopback
networking; keep their bearer-token URLs private. Shared caches and archives retain
sensitive data with no automatic retention policy.
