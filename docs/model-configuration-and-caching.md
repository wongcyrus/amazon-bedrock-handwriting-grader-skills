# Amazon Bedrock configuration, authentication and caching

Python 3.11+ and `strands-agents==1.67.0` provide the model integration.
Generative text/image-input invocation uses actual Strands `BedrockModel` calls;
deterministic Python workflow gates are not a substitute for that integration. No separate model-driven
orchestration calls are needed. There is no direct SDK inference fallback.
No AWS infrastructure deployment is required for this local application.

## Private model configuration

Copy the root [model-config.yaml.template](../model-config.yaml.template) to a
new private file. Never overwrite a configuration bound to existing approvals.
Templates are not loaded automatically. Select one with `--model-config`;
`exam.model_config` is resolved relative to the exam YAML directory.

The standard deployment pins all core stages to `moonshotai.kimi-k2.5` in
`us-east-1`, optional embeddings to `amazon.titan-embed-text-v2:0` there, and
rubric checks to an explicit `TARGET___WebAnswer` Gateway in `us-east-1`.
Web Answer still performs managed geographic cross-region processing.
Core images use `us-west-2`; ACTIVE US Control Sketch uses a separate us-east-1
image configuration with reviewed US destinations. Use the separate
[image template](../image-model-config.yaml.template). Core is not available in
`us-east-1`; never change the main region or silently reroute a failed request
to enable it. Core is LEGACY, with scheduled retirement on May 9, 2027.
Qwen/GLM support below is for reviewed manual overrides, not automatic selection.

```yaml
amazon_bedrock:
  region: us-east-1
  # profile: institution-role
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
  agents: {}
pricing: {}
pricing_sources: {}
```

These are **exact Amazon Bedrock model IDs**, never deployment aliases.
There is no alias-to-family mapping or provider-family version eligibility policy.
`one_pass_metadata_ocr` / `one_pass_grading` are legacy batch-stage key aliases,
not alternate providers.
The same aliases are accepted under `caching.agents` and normalize to
`batch_metadata_ocr` / `batch_grading` in previews and new run manifests.
Without batch-specific cache flags, batch calls retain the `ocr` / `grading`
cache fallback when those generic flags are enabled.

| Model ID | Intended role and limits |
|---|---|
| `moonshotai.kimi-k2.5` | Default for all vision/grading stages and text stages |
| `qwen.qwen3-vl-235b-a22b` | Optional vision alternative; lacks Amazon Bedrock native strict JSON support |
| `zai.glm-5` | Text-only moderation/analytics; never use for image input |

Native structured-output support is model-dependent. Local parsing, schema,
coverage and range validation remain mandatory even with native strict JSON.
Model availability/access is account- and region-specific; no handwriting
quality or speed benchmark has been performed.

## Target selection and credentials

```sh
handwriting-grader grade --exam /private/exam.yaml \
  --model-config /private/config.yaml --region us-east-1
```

This is a preview; repeat with `--confirm-cost` only after explicit data/cost
consent and manual price verification. The canonical endpoint is derived from
the region: `https://bedrock-runtime.us-east-1.amazonaws.com`.
Normal onboarding requires neither `--endpoint` nor an API-version flag.
The internal transport marker `converse` is not a dated provider API version.
An optional explicit endpoint is subject to canonical AWS endpoint validation.

Use the AWS default credential chain, preferably an IAM role or IAM Identity
Center session. Optional `amazon_bedrock.profile` or environment `AWS_PROFILE`
selects a profile; there is no required CLI profile flag.
Never put credentials in YAML, source, shell history, reports or logs.
Scope permissions to the selected models and review institutional data-transfer,
retention and region policies. The local browser/CLI/files do not require deploying
Agents, a Knowledge Base or other AWS infrastructure. Optional fact-checking
requires an already configured IAM-authenticated AgentCore Gateway WebAnswer target.
Offline stages do not need AWS credentials.

## Discovery and verified pricing

`discover-models --region us-east-1 [--write-config NEW_PATH]` and
`discover-bedrock --region us-east-1 [--profile existing]` are control-plane
operations, not inference. Config generation refuses overwrite.
Discovery does not establish handwriting accuracy, speed, quota, price or
permission to transfer student work. Control-plane availability/entitlement for
Kimi K2.5 in the setup account was checked; no inference was tested.
Do not infer another account's authorization from that observation.

The assistant queries the official AWS Price List API first, reviews exact
model/region/runtime/tier/unit dimensions and preserves the response privately;
the teacher is not asked to research public prices. There is no integrated
catalog importer. Populate private `pricing` and `pricing_sources` after review.
See the [exact evidence contract](../.github/skills/handwriting-grading/references/pricing.md).
Rates are keyed by exact model ID and need current region/endpoint-matching,
timezone-bearing verification from today in UTC. Never fabricate a rate or
timestamp. Missing, stale, incomplete or mismatched evidence blocks paid calls.
Unused unsupported optional stages do not authorize any other operation.
Offline usage reports retain UNPRICED/null for unknown historical cost.
Price verification and control-plane discovery never grant inference consent.

Except for the implicit-cache model below, the bounded generative adapter disables native prompt caching and
does not accept cache-point input. With `prompt_caching: disabled` in same-model
`pricing_sources`, provide only reviewed `input` and `output` rates and omit
`cached`; the verifier requires the operation to explicitly disable caching too.
Without that provenance declaration all three rates remain required. This is
independent of the application's local response cache. Do not invent a cache
rate: unexpected reported cache usage without a rate stays UNPRICED/null.

### Optional US-only Kimi K3.1 layout comparison

Kimi K3.1 Pro - Highspeed is explicitly supported only for annotation/layout,
using exact `us.moonshotai.kimi-k3.1` with `us-east-1` entry and reviewed
`us-east-1`, `us-east-2`, `us-west-2` destinations. Existing Kimi K2.5 defaults
remain unchanged. Follow the [complete configuration and limits](../.github/skills/handwriting-grading/references/configuration.md#us-only-kimi-k31-layout-comparison)
and [profile-bound implicit-cache evidence](../.github/skills/handwriting-grading/references/pricing.md#kimi-k31-us-only-layout-pricing).
Create a separate run; do not copy approvals. Global/India/base-model invocation,
K3 substitution and automatic fallback are unsupported.

This model caches implicitly even though explicit Strands cache controls are
disabled. All four `input`, `cached`, `output`, `cache_write` prices are required.
Missing read/write usage remains UNPRICED. Every call rechecks the live profile
before real Strands image-first single-turn Converse. Default max reasoning
applies; application caps are 8192 output tokens and 3 MB per image, not claims
about model maximums. Teacher region review in the running editor is mandatory;
offline tests do not establish accuracy or paid service success.
K3.1 Converse rejects temperature: its layout requests omit the usual zero
setting, while explicit caller temperature settings fail before AWS invocation.

## Response cache

OCR, grading, moderation and configured annotation/rubric/analytics caches
contain private student data. Cache hits avoid matching remote requests but
never establish approval, correctness or freshness.

- Disabled by default; opt-in run scope remains private to one run.
- Shared reuse requires `caching.scope: shared` and an explicitly configured
  private user-owned `caching.directory`, relative to the model configuration.
- Identity includes the Amazon Bedrock transport namespace, endpoint, exact model
  ID, agent/prompt, images and applicable settings; metadata also binds roster
  candidates. Never import another provider's cache as equivalent evidence.
- A model's behavior may change; bypass a cache when fresh inference is needed.
- Shared caches have no automatic retention policy. Separately approve cleanup.
- Known-rejected metadata cache entries cannot bypass the complete all-script ID
  gate during recovery. Cached decisions never grant human approval.

## Embedding configuration resolution

`review-grading` and `cluster-answers` default to offline lexical grouping.
Optional paid embeddings invoke boto3 `InvokeModel` **inside actual deterministic
bounded Strands tool execution**. This is not Converse, an autonomous agent,
or a direct SDK fallback. Only the exact Titan model below is allowed:

```yaml
models:
  embedding: amazon.titan-embed-text-v2:0  # Optional; retain other stage entries.
embedding_options:
  max_requests: 1000
  dimensions: 1024
```

`max_requests` must be an integer from 1 through 1000; `dimensions` must be
1024, 512 or 256. Each input must be nonempty and at most **8192 UTF-8 bytes**.
This conservative local bound is not a tokenizer; no silent truncation occurs.
The [Titan documentation](https://docs.aws.amazon.com/bedrock/latest/userguide/titan-embedding-models.html)
describes the service token/character limits, which are distinct from this bound.
Supply an input-only reviewed entry (literal YAML key
`amazon.titan-embed-text-v2:0` under `pricing`, containing `input`)
in USD per million tokens, with existing same-day `pricing_sources` evidence for
that exact model, canonical endpoint and region. No cached/output rate is required
for this embedding entry. Never guess a rate.

```sh
handwriting-grader cluster-answers --preview-embedding --exam /private/exam.yaml \
  --model-config /private/config.yaml
handwriting-grader cluster-answers --exam /private/exam.yaml \
  --model-config /private/config.yaml --confirm-cost --revision EXACT_PREVIEW_REVISION
```

The offline preview identifies the exact target/model/request upper bound and
review revision. Paid execution requires that exact revision; stale review,
configuration or cache identity must not be reused. Precomputed results are
immutable and bound to the review revision/configuration/cache settings.
`review-grading --confirm-cost` enables lazy optional paid embedding tools;
opening the editor does not call AWS. Group suggestions never approve scores.
Embedding caches contain private student data and require explicit retention
decisions; neither cache presence nor pricing evidence grants consent.

## Managed AgentCore Web Answer

Use a **pre-existing IAM-authenticated AgentCore Gateway WebAnswer target**:

```yaml
agentcore_web_answer:
  gateway_url: https://GATEWAY.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp
  region: us-east-1
  tool_name: TARGET___WebAnswer
  max_queries: 20
```

Replace `GATEWAY`/`TARGET` placeholders with the existing Gateway identifier and
target prefix; these are not resources to create. The rubric question count must
fit the query bound. There is no `max_results` setting. Current connector
availability is **us-east-1 only**, matching `amazon_bedrock.region`.
Web Answer uses **geographic cross-region inference within the supported
geography**; do not promise strictly in-region processing.
Actual Strands `MCPClient` invokes the managed Web Answer tool using IAM credentials selected by
`amazon_bedrock.profile`/`AWS_PROFILE` and SigV4 signing. No API keys belong in
configuration. This is not AgentCore Browser, third-party search, or a direct
Web Answer API fallback. The application does not create Gateways, targets, roles,
or any other resources. No new paid or infrastructure resources are authorized.
See the [official managed connector documentation](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-target-connector-web-answer-tool.html).

Required top-level pricing evidence:

- `web_answer_pricing: {request: ...}`: actual reviewed USD per Web Answer request;
  the ellipsis is a placeholder, not a valid rate.
- `web_answer_pricing_source`: `verification: manual`, timezone-bearing
  `verified_at` from today in UTC, exact `gateway_url`, `tool_name`, matching
  `region: us-east-1`, `currency: USD`, `unit: USD per Web Answer request`, and
  `source: https://aws.amazon.com/bedrock/agentcore/pricing/`.

Never guess rates, discounts or a free tier. Missing/stale/mismatched evidence
blocks paid Web Answer calls. Web Answer/Gateway charges are separate; request-price estimates
exclude Gateway infrastructure/transport charges and are not invoices.

`verify-rubric --exam /private/exam.yaml --model-config /private/config.yaml`
previews without network. Only a separately consented `--confirm-cost` repeat
can invoke **one WebAnswer MCP call per rubric question**. The managed service
internally performs multiple searches and model synthesis; our application makes
no separate `BedrockModel` synthesis call and needs no separately priced synthesis
model. Queries must be 1..30000 characters and contain rubric/question material
only; no student data is transmitted. Preserve all structured answer blocks,
their citations and source URLs in DOCX, XLSX and manifest outputs, not just
the first block. Sources may be missing or inaccurate, so human review is mandatory.
Verification cannot approve a rubric; `approve-rubric --confirm-reviewed`
remains separate.

## Separate image configuration for infographics

Ordinary `advanced-report` Word/PPT reports remain **offline**, requiring no model
configuration. Image generation is **explicit opt-in**, never a core-grader
default. For new image use, prefer the explicitly selected ACTIVE backend:

```yaml
amazon_bedrock:
  region: us-east-1
  # profile: institution-role
  inference_profile:
    id: us.stability.stable-image-control-sketch-v1:0
    destination_regions: [us-east-1, us-east-2, us-west-2]
models:
  analytics_image: us.stability.stable-image-control-sketch-v1:0
image_options:
  max_requests: 100
```

This uses locally rendered 960x640 aggregate-score chart references, never
student scans or arbitrary uploads. Reference hashes bind the consent revision
and are preserved separately from genuine model images. The exact ACTIVE US
profile, lifecycle and access are checked before every request.

Legacy `stability.stable-image-core-v1:1` remains **us-west-2 only**, using a
separate explicit configuration with no inference profile.
**Core is LEGACY since 2026-11-09, with scheduled EOL
2027-05-09T08:00Z**. Existing access may be required. Read-only control-plane checks
confirmed TEXT-to-IMAGE and the setup account's existing `AUTHORIZED` status,
entitlement/region/agreement `AVAILABLE`; this is not an access promise for other
accounts. AWS blocks Core accounts without usage in the preceding 30 days, even
when metadata says AVAILABLE. Do not retry that ResourceNotFoundException.
Review the CLI preview's
LEGACY warning and recheck current lifecycle/access before paid use; do not assume
availability through or beyond EOL.

The verified native Stability text-to-image alternatives (Ultra and SD3.5) were
also LEGACY in us-west-2. Active Stability editing/control services are not
drop-in text-to-image replacements; Control Sketch is implemented with its own
reference-image schema and profile validation. No alternative third-party generative provider
was verified; do not expand providers or add a fallback.

boto3 `InvokeModel` executes inside actual deterministic bounded
Strands `@tool.stream` execution, not `BedrockModel`, an autonomous agent or a
direct fallback. `image_options.max_requests` is an integer 1..100.
The adapter supports text-to-image, one PNG per request, fixed `aspect_ratio:
3:2`, and `standard` quality for pricing identity. It does not expose a general
quality selector, arbitrary editing/uploaded references or all Bedrock image models.
See the [official Stable Image Core request/response](https://docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-diffusion-stable-image-core-text-image-request-response.html).

Require actual manually reviewed `pricing` under literal exact-model key
`stability.stable-image-core-v1:1`, with `image` in USD per image.
The same model's `pricing_sources` entry needs exact `model`,
`verification: manual`, today's UTC timezone-bearing `verified_at`,
canonical `bedrock_endpoint: https://bedrock-runtime.us-west-2.amazonaws.com`,
`region: us-west-2`, `kind: image`, `size: '3:2'`, `quality: standard`,
`currency: USD`, `unit: USD per image`, and
`source: https://aws.amazon.com/bedrock/pricing/`. No guessed rates.
For Control Sketch use its exact profile key, us-east-1 endpoint/region,
`deployment_type: us-geographic` and the base-model/profile/destination/runtime/
standard-tier/model-card evidence documented in the
[skill configuration](../.github/skills/handwriting-grading/references/configuration.md#separate-image-generation-resource).
Review prices API-first, then the exact model's official agreement-offer rate
card when Price List catalogs omit it. Looking up offers does not accept them.
The CLI does not accept agreements or subscribe; review terms and required
access separately. Private failure diagnostics and partial manifests are preserved;
failed attempts remain UNPRICED and do not count as generated images.

```sh
# Offline preview/preflight: no consent, network or output writes.
handwriting-grader advanced-report --exam /private/exam.yaml \
  --infographics --image-model-config /private/image.config.yaml \
  --report-name reports-illustrated
# Only after reviewing data, exact model/region, request bound and actual rates:
handwriting-grader advanced-report --exam /private/exam.yaml \
  --infographics --image-model-config /private/image.config.yaml \
  --report-name reports-illustrated --confirm-cost
```

Only aggregate/question analysis is transmitted: no student IDs, names or raw
answers. Source/configuration approvals are rechecked before paid execution.
Use a unique report name; never overwrite existing reports. Generated images
may contain inaccurate text or misleading infographic content: human review is
mandatory. Local cost estimates are not invoices; failed/unpriced attempts can
still incur charges. This does not authorize provisioning or other paid resources.

Ordinary generative text alone is not live research; even Web Answer requires
human comparison with sources and separate rubric approval.
