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
| `reporting.pass_mark`, `reporting.passing_includes_equal` | Both explicit before pass-only samples/statistics |
| `reporting.question_pass_marks`, `reporting.question_passing_includes_equal` | Both explicit for per-question pass statistics; thresholds are marks within question maxima |
| `reporting.advanced_analysis` | Not an automatic paid-stage trigger |
| `email.enabled` | Not permission to send; separate preview/approval/dispatch gates |

After approved regions, extract ALL scripts' ID/CLASS/NAME metadata before any
answers. IDs must be nonempty, complete, unique and cover the PRESENT roster
exactly, preserving leading zeroes without requiring roster order. All recovery
rechecks the gate; child runs validate current approved parent identity lineage
and require fresh review. This does not prove identity or other page ordering.
No scan-marker, heuristic orientation/order check or automatic alignment is
required. Never rotate/reorder or silently regenerate evidence. Source corrections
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
processing is still applicable. Only optional Stability Core images use the
separate `us-west-2` image configuration; Core is not available in `us-east-1`.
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

Follow [pricing](pricing.md): manually verified per-exact-generative-model `input`, `cached`,
`output` rates and same-model `pricing_sources` with today's timezone-bearing UTC
evidence, matching canonical endpoint/region, USD/unit and official source.
Missing/stale/mismatched evidence blocks paid requests; never fabricate rates.
Preview model/data/request estimates and obtain separate `--confirm-cost` for each
paid stage. Discovery and verified pricing never grant inference consent.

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

The private image file uses `amazon_bedrock.region: us-west-2`,
`models.analytics_image: stability.stable-image-core-v1:1` and
`image_options: {max_requests: 100}`. Only that exact model in us-west-2 is
supported; max_requests must be an integer 1..100. boto3 `InvokeModel` executes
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
No image inference or subscription was made. Review the CLI preview's LEGACY
warning and recheck lifecycle/access; do not assume availability past EOL.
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
