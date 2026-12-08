# Exam and Amazon Bedrock configuration

Copy `exam.yaml.template` to a new private file. Relative paths resolve from its
directory, not the checkout. Never overwrite existing configuration or evidence.

| Field | User decision/check |
|---|---|
| `exam.name` | Explicit exam name |
| `exam.roster`, `exam.roster_sheet` | XLSX/sheet with complete ID, NAME, CLASS; preserve leading zeroes |
| `exam.attendance` | Optional complete reviewed ID,STATUS CSV; otherwise all roster entries are expected |
| `exam.answer_sheet_template` | Optional personalized DOCX answer sheet |
| `exam.scanned_pdf` | Combined scan; manually confirm page order and completeness |
| `exam.marking_scheme` | DOCX extraction or structured XLSX import |
| `exam.output_dir` | Separate private output location; inspect existing artifacts first |
| `exam.model_config` | Private model file, relative to exam YAML or absolute |
| `layout.pages_per_student` | Positive integer; compare PDF/present-roster count |
| `layout.same_layout_for_all` | Explicitly confirmed shared-layout assumption |
| `reporting.pass_mark`, `reporting.passing_includes_equal` | Both absent/null defaults to passing at >= 40% of approved total marks, without rounding up. To override, set both an absolute mark and equality policy before approvals. |
| `reporting.question_pass_marks`, `reporting.question_passing_includes_equal` | Both explicit for per-question pass statistics; thresholds are marks within question maxima |
| `reporting.advanced_analysis` | Not an automatic paid-stage trigger |
| `email.enabled` | Not permission to send; separate preview/approval/dispatch gates |

After approved regions, extract ALL scripts' ID/CLASS/NAME metadata before any
answers. IDs must be nonempty, complete, unique and cover the PRESENT roster
exactly, preserving leading zeroes without requiring roster order. All recovery
rechecks the gate; child runs validate current approved parent identity lineage
and require fresh review. This does not prove identity or other page ordering.
No scan-marker or heuristic orientation/order check is required. Bounded offline
registration runs before grading; uncertainty stops before provider calls. Preserve
raw and registered pages and evidence; never reorder or silently regenerate evidence. Source corrections
require fresh preparation, review and approvals in a new output directory.

## Amazon Bedrock model IDs, credentials and consent

Reuse valid established settings and ask only for unresolved stage decisions.
Offline preflight/review does not need cloud credentials. Use the root
[model template](../../../../model-config.yaml.template) and
[configuration guide](../../../../docs/model-configuration-and-caching.md).

`amazon_bedrock: {region: us-east-1}` is the provider configuration; optional
`profile` selects an AWS profile. The default credential chain supports IAM roles
and IAM Identity Center; `AWS_PROFILE` can select an existing profile.
Never put access keys in YAML or shell history. No AWS infrastructure deployment
is required. Review institutional data-transfer, region and retention policy.

Keep the standard workflow pinned: Kimi `moonshotai.kimi-k2.5` for all core
stages, Titan `amazon.titan-embed-text-v2:0` for optional embeddings, and the
Web Answer Gateway in `us-east-1`. Web Answer's managed geographic cross-region
processing is still applicable. Core uses a separate `us-west-2` image configuration;
ACTIVE Control Sketch uses a separate `us-east-1` image configuration and reviewed
US destinations. Core is not available in `us-east-1`.
Never change the main region to enable images or automatically substitute
another model/region after failure. Model/region changes require explicit review,
fresh matching price evidence and new consent; Qwen/GLM below are manual overrides.

`models` maps stages to **exact Amazon Bedrock IDs**, not deployment aliases:

- Default `moonshotai.kimi-k2.5` for all vision/grading and text stages.
- Optional `qwen.qwen3-vl-235b-a22b` vision alternative; Amazon Bedrock strict JSON
  is not supported by this model. Local schema validation is still required.
- Optional `zai.glm-5` for **text-only** moderation/analytics, never image stages.

Generative text/image input must use actual Strands `BedrockModel`, not direct SDK
calls inside workflow wrappers. Titan embeddings and Stability Core images use
`InvokeModel` inside actual deterministic bounded Strands tools; native Web Answer
uses actual Strands `MCPClient`.
Deterministic Python gates do not ask a model to approve.
Stage configurations cannot establish capability, quality, entitlement or consent.
No provider-family version policy, family declaration or deployment-alias mapping applies.

```sh
handwriting-grader discover-models --region us-east-1
handwriting-grader discover-bedrock --region us-east-1 --profile existing
handwriting-grader grade --exam /private/exam.yaml \
  --model-config /private/config.yaml --region us-east-1
```

Discovery is control-plane only; the profile above must already exist and is
optional. `discover-models --write-config NEW_PATH` refuses overwrite.
Grading above is a preview. The canonical
runtime endpoint is derived as `https://bedrock-runtime.us-east-1.amazonaws.com`.
Normal commands need no explicit endpoint/API-version flag. Profile selection is
through config/environment, not a required CLI flag. Control-plane availability
does not prove handwriting accuracy, speed or actual successful inference.

Follow [pricing](pricing.md): retrieve public rates yourself from the official
AWS Price List API first; do not ask the user to look up rates or provide pricing
evidence. Review exact model/region/runtime/tier/unit mappings and preserve the
API evidence. Missing catalog dimensions are not a reason to demand a guessed
rate from the user. The CLI requires reviewed per-exact-generative-model `input`,
`output` and normally `cached` rates. This adapter disables native prompt caching:
explicit `prompt_caching: disabled` in the same-model `pricing_sources` allows
input/output-only rates, with `cached` omitted rather than guessed. Local response
caching is a separate setting. Evidence still needs today's timezone-bearing UTC
evidence, matching canonical endpoint/region, USD/unit and official source.
Missing/stale/mismatched evidence blocks paid requests; never fabricate rates.
Preview model/data/request estimates and obtain separate `--confirm-cost` for each
paid stage. Discovery and verified pricing never grant inference consent.

## US-only Kimi K3.1 layout comparison

Explicit opt-in only: Kimi K3.1 Pro - Highspeed uses the exact US inference
profile below, not an arbitrary deployment alias. Keep existing defaults and
historical evidence unchanged. Create a separate exam/output/model configuration,
import the unchanged reviewed rubric and obtain fresh run-specific approval;
never copy approval records or existing boxes into the comparison.

```yaml
amazon_bedrock:
  region: us-east-1
  inference_profile:
    id: us.moonshotai.kimi-k3.1
    destination_regions: [us-east-1, us-east-2, us-west-2]
models:
  annotation: us.moonshotai.kimi-k3.1
caching:
  enabled: false
  scope: run
  agents: {}
pricing: {}
pricing_sources: {}
```

The empty prices above intentionally block inference. Populate complete
[implicit-cache/profile pricing](pricing.md#kimi-k31-us-only-layout-pricing)
from actually reviewed current evidence before preview/consent.
Only annotation/layout is enabled for this profile, not OCR, rubric extraction,
grading, moderation or analytics. Base `moonshotai.kimi-k3.1`, K3, global/India
profiles, another entry region or changed destination set are unsupported.
No inference profile, subscription or infrastructure is created.
The control-plane GetInferenceProfile check needs read permission before every
request; failure does not trigger inference or a fallback.

Requests remain real Strands `BedrockModel` single-turn Converse calls with
images before text and no prior reasoning replay. Native JSON and local schema
validation use the existing bounded path, without paid repair.
Conservative application caps are 8192 output tokens and 3 MB per image
(not advertised model maximums); the existing 8000-pixel/20-image bounds also apply.
Layout sends one image per request. AWS recommends another API for validated
reasoning-effort controls; this adapter sends no such override and uses the
model's default max reasoning. A truncated/invalid response stops and may charge.
K3.1 Converse rejects the `temperature` field. Layout deliberately omits its
usual temperature-zero setting for this profile, and the adapter rejects any
explicit temperature locally instead of silently ignoring it. Service-default
sampling applies; temperature-zero determinism is not claimed.
Automatic prompt caching remains enabled and needs separate read/write prices.
Offline transport tests prove request shape and gates, not spatial accuracy.
After separately authorized inference, start and verify the live editor as
required by [regions](regions.md), then let the teacher review and approve.

## Embedding configuration resolution

`review-grading` / `cluster-answers` default to offline lexical grouping.
Optional `models.embedding` must be exactly `amazon.titan-embed-text-v2:0`.
Top-level `embedding_options: {max_requests: 1000, dimensions: 1024}` bounds
requests to an integer 1..1000 and dimensions to 1024/512/256. Nonempty inputs
must fit 8192 UTF-8 bytes; no tokenizer or silent truncation is used.
The input-only reviewed price is USD per million tokens with existing same-day
`pricing_sources` evidence. No direct SDK fallback or Converse is allowed:
boto3 `InvokeModel` runs inside actual deterministic bounded Strands tool execution,
not an autonomous agent.

Preview `cluster-answers --preview-embedding --exam /private/exam.yaml
--model-config /private/config.yaml` for the exact target/model/request upper bound
and review revision. The paid repeat requires `--confirm-cost --revision
EXACT_PREVIEW_REVISION`. Precomputed results are immutable and bound to review
revision/configuration/cache identity. `review-grading --confirm-cost` enables
lazy optional paid embedding tools; opening the editor does not call AWS.
Full [configuration and native Web Answer contract](../../../../docs/model-configuration-and-caching.md#embedding-configuration-resolution).

Response caches for supported stages are disabled by default. Run scope is local
to one run; shared reuse needs `caching.scope: shared` and an explicit private
`caching.directory` relative to the model file. Cache identity binds transport,
endpoint/model, prompt/images/settings and metadata roster candidates. Caches
contain student data, have no automatic shared retention and never count as review.
Do not import another provider's caches or approvals.

## Separate image-generation resource

Ordinary Word/PPT `advanced-report` remains offline and needs no model config.
Optional `--infographics --image-model-config /private/image.config.yaml
--report-name reports-illustrated` previews offline without consent or writes;
the paid repeat requires `--confirm-cost`, source/configuration approval rechecks
and a unique report name.

Illustrated presentations replace, rather than append to, description slides:
one full-slide 16:9 infographic for the class and each question. Detailed reviewed
analysis remains in Word and speaker notes. The model prompt requests text-free
decoration; purposeful teaching content is rendered locally into 1440x810
`slide-*.png` composites. Main statements are approximately 29pt or larger,
with margins and no stretching of the native 3:2 model output.
The background is blurred and the factual card opaque so model lettering and
invented chart scales are not used as evidence. Preserve unmodified
`infographic-*.png` originals, including provider metadata, and record original
and composite hashes separately. Composites are local derivatives, not raw
model output; review readability and correctness at presentation size.

For an existing completed report, rebuild the layout without AWS or pricing:

```bash
handwriting-grader advanced-report --exam /private/exam.yaml \
  --reuse-infographics /private/output/ai-analysis/reports-illustrated \
  --infographic-content /private/teaching-content.yaml \
  --report-name reports-teaching
```

Only originals with matching hashes, section labels and current analysis approval
in the same analysis run can be reused. No model calls or telemetry are created.
Do not combine reuse with `--infographics`, image configuration or paid consent.
The new report refuses overwrite and retains both originals and local composites.
Text-only presentations retain their existing analysis and chart slides.

### Purposeful infographic content

Start with the existing offline scaffold command:
`prepare-infographic-content --exam /private/exam.yaml --output
/private/output/ai-analysis/new-content.yaml` (matching `--run CHILD` if needed).
It requires current human-approved analysis, binds its approval hash and exact
section order, and refuses overwrite. Its blank fields deliberately fail report
validation until useful source-supported teaching content and visual relationships
are filled. It does not generate claims, call a model or approve the content.

Do not call a mean-score bar an instructional infographic. Before generating
or reusing visuals, prepare a content plan with a specific message for the class
and every question: possible misconception -> correct concept -> teaching action.
Use the approved rubric for correct concepts. Treat qualitative feedback as
fallible: overlapping high/low response samples are not independent students.
Do not reuse their counts/percentages as cohort statistics or erase uncertainty.
Use approved-score analytics if a factual count is needed.

Pass `--infographic-content /private/teaching-content.yaml`; otherwise the CLI
looks for `ai-analysis/infographic-content.yaml`. A plan must contain every
section in the same order as the report and bind the current analysis approval:

```yaml
version: 1
analysis_approval_sha256: EXACT_CURRENT_ANALYSIS_APPROVAL_FILE_HASH
sections:
  - label: Class overview
    heading: Explain the connection, not only the keyword
    misconception: Naming a concept without explaining it.
    concept: Connect the concept to the required outcome.
    action: Practise a complete answer using a because sentence.
    visual:
      kind: process
      tip: Read -> explain -> check.
      nodes:
        - {icon: search, label: Read}
        - {icon: link, label: Explain}
        - {icon: checklist, label: Check}
  - label: Question 1
    heading: A specific explanatory takeaway for this question
    misconception: A source-supported possible misunderstanding.
    concept: The correct concept from this question's approved rubric.
    action: A concrete teaching exercise addressing that misunderstanding.
    visual:
      kind: combine
      tip: Explain how the two ideas work together.
      nodes:
        - {icon: book, label: Theory}
        - {icon: tools, label: Practice}
        - {icon: lightbulb, label: Application}
```

Replace generic placeholders; add Question 2 onward for the actual exam.
Each statement must fit two readable lines; over-dense text is rejected, never
shrunk. Missing plans, stale approval bindings and incomplete sections block
before inference or report writes. Plan hashes bind paid consent and are
rechecked during offline reuse. No new model is called to summarize the plan.
Assistant-prepared selections/paraphrases are local drafts, not genuine new model
output or human approval. Review the actual takeaway, correctness and usefulness
as well as font size. Detailed analysis remains in Word/speaker notes, with
sample-count limitations clearly disclosed.

**A visual infographic is not three paragraph cards.** Choose a layout matching
the actual relationship and keep the long misconception/concept/action text in
Word/notes. The required `visual` uses short node labels and locally drawn icons:
`process` (3 sequential nodes), `combine` (2 inputs + result), `comparison`
(2 alternatives), `pathway` (2 stages with a required `relation` condition),
or `hub` (1 source + 3 outcomes/reasons). A `tip` is one readable line.
Each node needs an `icon` and `label`, with optional short `tag` and `detail`.
Pathway nodes and hub outcomes omit `detail`; use notes for explanations.
Supported icons: book, tools, team, campus, cap, briefcase, industry, link,
lightbulb, search, checklist. Missing visuals, unsupported icons and oversized
labels are rejected before calls or report writes. Use distinct layouts where
the concepts differ, not the same generic card diagram everywhere. Arrows,
branching, contrast and icons must communicate the content even before reading
the notes. These are locally illustrated diagrams; geometry is explanatory,
not numerical evidence or new model-generated imagery.

For new image use, explicitly select ACTIVE Control Sketch:

```yaml
amazon_bedrock:
  region: us-east-1
  inference_profile:
    id: us.stability.stable-image-control-sketch-v1:0
    destination_regions: [us-east-1, us-east-2, us-west-2]
models:
  analytics_image: us.stability.stable-image-control-sketch-v1:0
image_options: {max_requests: 100}
```

Use the [image template](../../../../image-model-config.yaml.template), not an
approval-bound grading or analysis file. The application renders 960x640 PNG
aggregate-score charts locally and sends only those references plus aggregate
counts, means and maxima. Reference hashes bind the exact consent revision and
are preserved as `reference-*.png`, labelled local artifacts, **not model output**.
No student scans, identities, raw answers or arbitrary uploaded images are sent.
The real Strands tool checks the exact ACTIVE US profile, model lifecycle and
authorization/entitlement/region before each request; no direct base-ID invocation,
global routing, model substitution, automatic retry or fallback.

Legacy Core instead uses `amazon_bedrock.region: us-west-2`,
`models.analytics_image: stability.stable-image-core-v1:1` and
`image_options: {max_requests: 100}`. Only that exact model in us-west-2 is
supported for that configuration; max_requests must be an integer 1..100. boto3 `InvokeModel` executes
inside actual deterministic bounded Strands `@tool.stream` execution, not
`BedrockModel` or a direct fallback. Text-to-image only: one PNG per request,
fixed `aspect_ratio: 3:2`, standard pricing quality; no editing/reference images
or arbitrary image model support. Send aggregate/question analysis only,
no student IDs, names or raw answers. Precise text/infographic correctness is
not guaranteed; human review is mandatory.

**Lifecycle/access caveat:** Core is **LEGACY since 2026-11-09**, scheduled
**EOL 2027-05-09T08:00Z**. It is explicit opt-in, never a core-grader default or
a recommendation for a new active model. Existing access may be required.
Read-only setup-account checks confirmed TEXT-to-IMAGE and existing authorization,
entitlement/region/agreement availability, not access for other accounts.
AWS can reject Core accounts without usage in the preceding **30 days** with
ResourceNotFoundException, despite AVAILABLE metadata. Do not retry this error.
Review the CLI preview's LEGACY warning and recheck lifecycle/access; do not assume
availability past EOL or infer legacy eligibility from control-plane availability.
Ultra/SD3.5 text-to-image entries were also LEGACY; active editing/control models
are not drop-in replacements. No alternative third-party generative provider
was verified, and no fallback is authorized.

Require `pricing[stability.stable-image-core-v1:1].image`, an actual reviewed USD
per image rate. Same-model `pricing_sources` needs exact `model`,
`verification: manual`, today's UTC timezone-bearing `verified_at`,
`bedrock_endpoint: https://bedrock-runtime.us-west-2.amazonaws.com`,
`region: us-west-2`, `kind: image`, `size: '3:2'`, `quality: standard`,
`currency: USD`, `unit: USD per image`,
`source: https://aws.amazon.com/bedrock/pricing/`. No guessed rates.
Estimates are not invoices; failed/unpriced attempts can still incur charges.
No provisioning or other paid resources are authorized.

Control Sketch uses the same per-image evidence format under the exact literal
profile key `us.stability.stable-image-control-sketch-v1:0`, with endpoint
`https://bedrock-runtime.us-east-1.amazonaws.com`, region `us-east-1`, and
`deployment_type: us-geographic`. Additionally bind
`base_model: stability.stable-image-control-sketch-v1:0`,
`inference_profile: us.stability.stable-image-control-sketch-v1:0`,
`destination_regions: [us-east-1, us-east-2, us-west-2]`,
`runtime: bedrock-runtime`, `service_tier: standard`, and
`model_card: https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-control-sketch.html`.
Keep `kind: image`, `size: '3:2'`, `quality: standard`, and `unit: USD per image`.
Look up prices API-first; the exact model's read-only
`list-foundation-model-agreement-offers` rate card is another official source
when Price List catalogs omit Stability. Select **ControlSketch**, not another
service, and verify all three US region dimensions. Offers are not accepted by
looking them up. Review third-party terms and any required agreement separately
before cost consent; this CLI does not accept agreements or subscribe.
On failure, retain `failure.json`, partial manifest and private telemetry. Failed
attempts are UNPRICED, and do not count as generated images.
PNG validation preserves standard provider metadata/content credentials with
bounded chunk sizes and bounded decompression; it does not strip provenance.
Failed response bodies are retained privately as `telemetry/image-response-*.json`
when available, so diagnostics do not require another paid probe. Treat these
files as private; they can contain generated images and must not be committed.

## Managed Web Answer configuration

Top-level `agentcore_web_answer` contains `gateway_url:
https://GATEWAY.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp`,
`region: us-east-1`, `tool_name: TARGET___WebAnswer`, `max_queries: 20`,
with no `max_results`. Its region must match Bedrock; current availability is
us-east-1 only. Processing uses geographic cross-region inference within the
supported geography, not a strictly in-region guarantee.
Use a pre-existing IAM-authenticated Gateway WebAnswer target through actual
Strands `MCPClient`, SigV4 and
`amazon_bedrock.profile`/`AWS_PROFILE`; no API keys, Browser, third-party search,
direct fallback or provisioning.

Require `web_answer_pricing: {request: ...}` with an actual reviewed rate, plus
top-level `web_answer_pricing_source` containing `verification: manual`, today's UTC
timezone-bearing `verified_at`, exact `gateway_url`, `tool_name`, `region`,
`currency: USD`, `unit: USD per Web Answer request`,
`source: https://aws.amazon.com/bedrock/agentcore/pricing/`.
Never guess rates. Web Answer/Gateway charges are separate; request-price estimates
exclude Gateway infrastructure/transport charges and are not invoices.
No new paid or infrastructure resources are authorized.

`verify-rubric` previews without network; a separately consented `--confirm-cost`
run permits one WebAnswer MCP call per rubric question. The managed service
internally performs multiple searches and model synthesis; our application makes
no extra `BedrockModel` call and needs no separately priced synthesis model.
Queries must be 1..30000 characters of rubric/question material, no student data.
Preserve all structured answer blocks, citations and source URLs in
DOCX/XLSX/manifest; sources may be missing, so human review is mandatory.
It cannot approve a rubric. See [pricing](pricing.md).
