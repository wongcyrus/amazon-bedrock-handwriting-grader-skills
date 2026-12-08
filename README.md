# Amazon Bedrock Handwriting Grader Skills

![Amazon Bedrock Handwriting Grader project logo](assets/branding/wordmark.png)

Service icon from [AWS architecture icons](https://aws.amazon.com/architecture/icons/).
Independent project; not affiliated with or endorsed by AWS.

Human-reviewed handwriting grading with **Amazon Bedrock** and actual Strands
integrations: **`BedrockModel`** for generative text/image input, bounded
Strands tools for Titan embeddings/Stability image generation, and **`MCPClient`**
for managed AgentCore Web Answer.
This independent repository preserves the local workflow from an earlier provider
snapshot; it does not modify or require the original checkout.

Local PDF rendering, rubric and region approvals, browser score review, resumable
grading, isolated regrades, reports, offline analytics and separately approved
SMTP distribution remain. No AWS infrastructure deployment is required:
the CLI, browser and files are local; authorized inference runs in Amazon Bedrock.
Optional fact-checking uses a pre-existing IAM-authenticated AgentCore Gateway WebAnswer
target; this application does not provision infrastructure.
Original student/example documents are not bundled.

**Validation boundary:** tests use synthetic data and mocked/local services.
Control-plane checks confirmed `moonshotai.kimi-k2.5` availability, entitlement
and authorization in `us-east-1` for the setup account. No inference was tested;
this is not evidence of handwriting accuracy, grading quality or speed.
Teachers must review identities, answers and scores.

## Installation

Python **3.11+**:

```sh
uv sync --frozen
cp exam.yaml.template exam.yaml
cp model-config.yaml.template config.yaml
```

Alternatively use `python -m pip install -e .` in an activated environment.
Run `uv run handwriting-grader`, `.venv/bin/handwriting-grader` on Unix, or
`.venv\Scripts\handwriting-grader` on Windows. The model integration dependency
is pinned to **`strands-agents==1.67.0`**. Review dependency updates independently;
a version pin is not a security certification.

PDF rendering uses `pypdfium2`; optional DOCX answer-sheet conversion needs
LibreOffice. Keep real configurations, scans, rosters, output and caches private.
Never overwrite an existing configuration or reuse another run's approvals.

### Workspace skill

Open this repository root as the workspace. The real directory
`.github/skills/handwriting-grading/` contains [SKILL.md](.github/skills/handwriting-grading/SKILL.md)
and its references; `.agents/skills.json` registers that local directory.
No personal installation or symlink is required. Installing the Python package
alone does not install a workspace skill. Use the host's skill discovery controls
and verify the loaded path belongs to this checkout.

## Amazon Bedrock configuration

The standard setup pins these targets; no automatic model or region fallback:

| Operation | Pinned target | Region |
|---|---|---|
| Grading, OCR, moderation and analysis | `moonshotai.kimi-k2.5` | `us-east-1` |
| Optional embeddings | `amazon.titan-embed-text-v2:0` | `us-east-1` |
| Optional cited rubric checks | AgentCore `TARGET___WebAnswer` | `us-east-1` Gateway |
| Optional image generation | `stability.stable-image-core-v1:1` | `us-west-2` only |
| Optional ACTIVE image generation | `us.stability.stable-image-control-sketch-v1:0` | `us-east-1` entry; reviewed US destinations |

Web Answer uses managed geographic cross-region processing, not a promise of
single-region execution. Stability images require the separate
[image configuration](image-model-config.yaml.template); Core is unavailable in
`us-east-1`, is LEGACY and is scheduled to retire on May 9, 2027. Do not change
the main region to enable images. All optional paid stages remain opt-in.

Use the root [model template](model-config.yaml.template) to create a **new private**
configuration. Stage values are exact Amazon Bedrock model IDs, **not deployment
aliases**. There is no alias-mapping or provider-family version eligibility policy.

```yaml
amazon_bedrock:
  region: us-east-1
  # profile: institution-role  # Optional AWS profile; no credentials here.
models:
  annotation: moonshotai.kimi-k2.5
  marking_scheme: moonshotai.kimi-k2.5
  ocr: moonshotai.kimi-k2.5
  batch_metadata_ocr: moonshotai.kimi-k2.5
  grading: moonshotai.kimi-k2.5
  batch_grading: moonshotai.kimi-k2.5
  moderation: moonshotai.kimi-k2.5
  analytics: moonshotai.kimi-k2.5
  student_feedback: moonshotai.kimi-k2.5
caching:
  enabled: false
  scope: run
pricing: {}          # Must be populated with manually reviewed current rates.
pricing_sources: {}  # Required provenance; this example cannot authorize AI use.
```

`moonshotai.kimi-k2.5` is the default for all vision and grading stages.
The adapters retain `qwen.qwen3-vl-235b-a22b` and **text-only** `zai.glm-5`
for explicitly reviewed advanced overrides, not automatic selection or fallback.
The standard configuration stays pinned to Kimi.
An explicit **Kimi K3.1 Pro - Highspeed layout comparison** is also supported,
US-only through `us.moonshotai.kimi-k3.1`; it is not a general grading override
or a new default. Use a separate run and follow the
[routing, implicit-cache pricing and review requirements](.github/skills/handwriting-grading/references/configuration.md#us-only-kimi-k31-layout-comparison).
Native structured output differs by model: Qwen VL lacks Amazon Bedrock strict
JSON support. Parsed outputs still require local schema/range validation; no model
choice guarantees correct handwriting interpretation.

The canonical regional runtime endpoint is derived, for example
`https://bedrock-runtime.us-east-1.amazonaws.com`. Normal AI commands need
`--region us-east-1 --model-config config.yaml`, not endpoint or API-version flags.
Use the AWS default credential chain with an institutional IAM role or IAM Identity
Center session. An optional `amazon_bedrock.profile` or `AWS_PROFILE` selects a
profile. Never put access keys in YAML, source, output or command history.
Review institution-specific region, retention and data-transfer policy.

`discover-models --region us-east-1 [--write-config NEW_PATH]` and
`discover-bedrock --region us-east-1 [--profile existing]` use the Amazon Bedrock
**control plane**; config generation refuses overwrite.
it is not inference, a quota test, a handwriting benchmark or price verification.
There is no deployment-alias discovery or automatic pricing approval.
`lookup-prices --model-config PRIVATE_YAML --output NEW_PRIVATE_DIR` retrieves
SDK-backed public pricing evidence for review. Exact established Kimi K2.5
mapping is supported; other mappings/missing dimensions remain UNPRICED.

### Reusable agent workflow helpers

`workflow-plan --exam EXAM_YAML --json` inspects gates/choices offline;
`capabilities --json` describes the actual CLI instead of a second command list.
After an explicit decision, use `record-choice --exam EXAM_YAML --option OPTION
--selection VALUE --reason "User decision" --confirm-choice`. `build-index
--exam EXAM_YAML` preserves the managed teacher index, stage order and history.
`prepare-infographic-content --exam EXAM_YAML --output NEW_PRIVATE_YAML` creates
an incomplete approval-bound scaffold, not generated teaching content.
These helpers do not grant approval, paid consent or automatic execution.

The repository's Copilot tool hook is opt-in: `HANDWRITING_SKILL_MODE=run` with
`HANDWRITING_SKILL_WRITE_ROOTS` as a JSON array of private directories. It blocks
replacement scripts/runtime edits and checks documented CLI arguments. It is
not a sandbox; hook timeout/disable behavior still applies. See the skill's
[execution guard](.github/skills/handwriting-grading/SKILL.md#optional-agent-execution-guard).

### Required reviewed pricing and consent

Before any paid stage, the assistant retrieves current rates from the official
AWS Price List API and reviews the exact model, region, runtime, tier and units.
The teacher is not asked to research public rates.
Private generative `pricing` is keyed by exact model ID with `input`, `cached`, `output`
in USD per million tokens. This adapter explicitly disables native prompt caching:
with `prompt_caching: disabled` in same-model provenance, omit `cached` and provide
only `input` and `output`. Local response caching is separate; unexpected reported
cache usage without a rate stays UNPRICED/null. Each `pricing_sources` entry must include the same
exact `model`, `verification: manual`, a timezone-bearing `verified_at` from
**today in UTC**, `bedrock_endpoint`, `region`, `currency: USD`,
`unit: USD per million tokens` and the official pricing source URL.
Use actual reviewed rates and verification time, never fabricated examples.
See the [pricing contract](.github/skills/handwriting-grading/references/pricing.md).

Missing, stale, mismatched or incomplete pricing evidence blocks paid requests.
Price verification never grants data-transfer or cost consent. Preview the
target model/region, transferred data and request estimate, then obtain explicit
consent before repeating with `--confirm-cost`. Failed calls/retries can cost money.
Unknown historical costs remain **UNPRICED** / JSON `null`, not zero;
AWS billing is authoritative.

## Reviewed workflow

Settle exam settings first; relative paths resolve from the exam YAML directory.

```sh
uv run handwriting-grader preflight --exam exam.yaml
uv run handwriting-grader import-rubric --exam exam.yaml
# Teacher reviews the workbook before approving:
uv run handwriting-grader approve-rubric --exam exam.yaml --confirm-reviewed
uv run handwriting-grader prepare-regions --exam exam.yaml
uv run handwriting-grader review-regions --exam exam.yaml
# Preview only:
uv run handwriting-grader grade --exam exam.yaml \
  --model-config config.yaml --region us-east-1
```

Review and approve configured attendance separately. DOCX `extract-rubric` and
optional `suggest-regions` are paid Strands calls: preview and consent first.
All pages/boxes need human region review. There is no required scan-marker stage,
or heuristic orientation/order check. Before grading, bounded offline registration aligns
scans to approved pages; uncertainty stops before model calls with page/script details.
Raw and registered pages and hash-bound evidence are preserved; never reorder scans
or regenerate approval-bound evidence. Source corrections
require fresh preparation, review and approvals in a new output directory.

After region approval, extract **ALL scripts' ID/CLASS/NAME metadata before
processing any answers**. IDs must be complete, nonempty, unique and cover the
expected **PRESENT roster exactly** (full roster without attendance), preserving
leading zeroes without requiring roster order. Only a pass proceeds to answers.
Failure retains an incomplete metadata checkpoint and private
`grading/id-check.json` with exact 1-based source PDF page/script diagnostics,
not a completed review workbook. Every recovery rechecks this gate; child runs
validate current human-approved parent identity lineage and require fresh review.
Roster consistency is not proof of correct identity interpretation or page order.

`grade` / `workflow-grade` use deterministic Python gate wrappers;
`--orchestrator strands` is the only supported selector.
**Strands is enforced at actual model invocation**, not merely wrapped around
direct SDK calls. Models cannot approve stages or send email.
Batch mode means synchronous image groups, not a hosted asynchronous batch job.
The application caps requests at 20 images (six scripts for three metadata fields);
service/model image, payload, context and output limits can be stricter.
Item mode grades individual crops and moderates text; diagrams need image review.
No fixed savings, speed or whole-cohort consistency is promised.

Preview and separately consent to `resume-grading`, `retry-grading` or isolated
`regrade`; never write blind retry loops. Review all identities, answers, flags,
marks and feedback in `review-grading`, then explicitly approve all rows.
`report` and `analytics` are offline after current score approval.
Paid `ai-analysis` needs separate consent, review and `approve-analysis`;
`advanced-report` then creates offline teacher DOCX/class PPTX outputs.
Email remains `preview-email` → `approve-email` → separate `--confirm-send`.
Keep local bearer-token review URLs private.

## Capability boundaries

| Capability | Strands integration and boundary |
|---|---|
| Layout suggestions, rubric extraction, student metadata, grading, moderation, analytics and feedback | Generative text/image calls through Strands `BedrockModel`, with local validation and human gates |
| Lexical answer grouping, reports, statistics, answer sheets, cleanup/export tools | Local/offline; existing gates remain |
| Embeddings / paid semantic grouping | Optional exact Titan V2 `InvokeModel` inside deterministic bounded Strands tool execution; offline lexical default |
| Image generation / report infographics | Explicit opt-in ACTIVE US Control Sketch with local aggregate-chart references, or LEGACY Core in us-west-2, through bounded Strands tools; ordinary DOCX/PPTX stays offline |
| Cited rubric fact-checking | Optional managed AgentCore Web Answer through actual Strands `MCPClient`; human accuracy/source review mandatory |
| Optional email | Separate reviewed preview, approval and dispatch consent |

No direct SDK fallback, external image tool or original notebook may bypass an
adapter boundary. Arbitrary image editing/uploaded references and other image models
are not supported.

### Optional embeddings, cited fact-checking and images

See [optional feature configuration](docs/model-configuration-and-caching.md#embedding-configuration-resolution)
for exact configuration and pricing evidence. Grouping remains offline by default:

```sh
handwriting-grader cluster-answers --preview-embedding --exam /private/exam.yaml \
  --model-config /private/config.yaml
# Only after reviewing the exact target/model/request upper bound and revision:
handwriting-grader cluster-answers --exam /private/exam.yaml \
  --model-config /private/config.yaml --confirm-cost --revision EXACT_PREVIEW_REVISION
```

Only `amazon.titan-embed-text-v2:0` is supported for embeddings, through boto3
`InvokeModel` **inside actual deterministic bounded Strands tool execution**,
not Converse, an autonomous agent or a direct fallback. Inputs must be nonempty
and at most 8192 UTF-8 bytes; there is no tokenizer or silent truncation.
`review-grading --confirm-cost` enables lazy optional paid embedding tools;
opening the editor does not call AWS. Precomputed grouping is immutable and
bound to the review revision, model configuration and cache identity.

`verify-rubric --exam /private/exam.yaml --model-config /private/config.yaml`
previews without network access; a paid repeat needs separate `--confirm-cost`.
It makes one native WebAnswer MCP call per rubric question through the configured
pre-existing Gateway. The service internally manages multiple searches and model
synthesis; our application makes no extra `BedrockModel` synthesis call.
Queries are 1..30000 characters of rubric/question material, with no student data.
All structured answer blocks, citations and source URLs are retained in DOCX,
XLSX and the manifest, but sources may be missing/inaccurate; human review is
mandatory and verification cannot approve a rubric. Web Answer uses IAM/SigV4 and
`amazon_bedrock.profile`/`AWS_PROFILE`, not API keys, Browser or third-party search.
No new paid or infrastructure resources are authorized by this documentation.
Use `agentcore_web_answer` with exact `TARGET___WebAnswer` and `max_queries: 20`,
without `max_results`; currently only us-east-1 is supported. Processing uses
geographic cross-region inference within the supported geography, not a strictly
in-region guarantee. Top-level `web_answer_pricing: {request: ...}` and
`web_answer_pricing_source` require manually reviewed same-day UTC evidence,
exact Gateway/tool/region, USD per Web Answer request and the official
AgentCore pricing source. No separately priced synthesis model is required.
Gateway infrastructure/transport charges are additional and excluded from
request-price estimates, which are not invoices. Never guess rates.

Optional `advanced-report --infographics --image-model-config
/private/image.config.yaml --report-name reports-illustrated` previews offline
without writes or consent; a paid repeat requires `--confirm-cost`.
Explicitly select ACTIVE `us.stability.stable-image-control-sketch-v1:0` with
us-east-1 entry and reviewed US destinations, or legacy Core in us-west-2, through
boto3 `InvokeModel` inside bounded Strands `@tool.stream` execution.
**Lifecycle warning:** Core has been **LEGACY since 2026-11-09**, with scheduled
**EOL 2027-05-09T08:00Z**. It is explicit opt-in, never a core-grader default or
a recommendation for a new active model. Existing access may be required.
Read-only checks confirmed TEXT-to-IMAGE and existing authorization, entitlement,
region and agreement availability for the setup account only; they do not
prove legacy eligibility: AWS blocks accounts without Core usage in the preceding
30 days. Do not retry that ResourceNotFoundException.
Review the preview's LEGACY warning and recheck lifecycle/access before use;
do not assume availability through or beyond EOL. No alternative third-party
generative provider was verified, and there is no provider fallback.
Use `models.analytics_image` and `image_options: {max_requests: 100}` (1..100),
one PNG per request, fixed 3:2 aspect ratio and standard pricing quality.
Only aggregate/question statistics leave the machine, never IDs/names/raw answers.
Control Sketch also sends a locally rendered 960x640 aggregate-score chart,
hashed in the consent preview and retained separately as a local artifact, not
model output. Its live US profile, ACTIVE lifecycle and access are checked
before every request; arbitrary uploaded references are unsupported.
Recheck source/configuration approvals and choose a unique report name.
Review every generated image: precise text/infographic correctness is not
guaranteed. Per-image reviewed rates/provenance are required; failed attempts
may be unpriced yet chargeable. Ordinary Word/PPT reports remain offline and
need no model config. See [image configuration](docs/model-configuration-and-caching.md#separate-image-configuration-for-infographics).

## Usage accounting

The private append-only journal is `telemetry/bedrock_usage.jsonl`.
`cost-report --exam exam.yaml` creates offline usage workbooks/JSON estimates
from recorded calls and reviewed exact-model rates. Failed responses and individual
retries may lack token records; estimates are not authoritative billed totals.
Unknown usage/prices stay UNPRICED/null. See [telemetry](docs/telemetry-and-cost-reporting.md).

## Testing and architecture

```sh
uv run --frozen python -m unittest discover -s tests -v
```

Optional browser tests need the `browser-test` extra and Chrome. Offline tests
cannot establish live inference quality, availability for another account, quota,
retention or real email delivery.

See [architecture](docs/design-logic-and-flow.md),
[grading](docs/grading-and-moderation-engine.md),
[configuration/caching](docs/model-configuration-and-caching.md),
[telemetry](docs/telemetry-and-cost-reporting.md) and [testing](docs/testing-skills.md).
