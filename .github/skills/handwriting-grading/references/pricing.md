# Amazon Bedrock pricing and cost consent

## Retrieve official AWS pricing yourself

**Query the official AWS Price List API first. Do not ask the user to look up
public rates or supply pricing evidence.** Prefer the official Python SDK
(`boto3`) with the existing AWS credential chain. Use AWS CLI only when the SDK
is unavailable or cannot support the needed read-only operation, and explain
why. An IAM denial or missing catalog product is not an SDK limitation; do not
repeat the same query through CLI as a workaround. No model invocation, student data transfer, subscription
or infrastructure provisioning is needed for these catalog queries.
Use the existing SDK-backed lookup command, not a replacement Python script:

```sh
handwriting-grader lookup-prices --model-config /private/config.yaml \
  --output /private/new-pricing-evidence
```

It refuses overwrite, preserves private raw pages and exact-dimension candidates,
and does not alter model configuration or approve rates. Established exact Kimi
K2.5 catalog mapping is supported; unmapped models and missing/ambiguous dimensions
remain UNPRICED. Access errors are separate from absent catalog products.
Review the candidates before recording any rates in configuration.

Discover attributes and exact catalog model names before filtering. The pricing
API endpoint region is separate from the inference region; use `us-east-1`
for the pricing client and filter `regionCode` to the actual inference region.
Use SDK paginators for `describe_services`, `get_attribute_values` and
`get_products`; discover model names before applying exact filters.
The helper uses `pricing.get_paginator("get_products")` rather than a partial
first page. It uses `boto3.Session(profile_name=...)` only for the existing explicitly configured
profile; never embed keys or silently change identity. Preserve the raw evidence
privately and inspect the decoded products/dimensions before recording any rate.
The SDK lookup sends no student content and makes no model calls. It does not
authorize Cost Explorer/billing queries with separate request charges.
Paid inference still requires the documented grading CLI and Strands integration.

Equivalent **CLI fallback** (`--region us-east-1` is the pricing API region):

```sh
aws pricing describe-services --service-code AmazonBedrock \
  --region us-east-1 --no-cli-pager
aws pricing get-attribute-values --service-code AmazonBedrock \
  --attribute-name model --region us-east-1 --no-cli-pager
aws pricing get-products --service-code AmazonBedrock --region us-east-1 \
  --filters 'Type=TERM_MATCH,Field=model,Value=Kimi K2.5' \
            'Type=TERM_MATCH,Field=regionCode,Value=us-east-1' \
  --output json --no-cli-pager
```

Use the configured existing AWS profile when applicable. Allow full pagination;
do not treat one partial page as a complete catalog. `PriceList` entries are JSON
strings: decode them, inspect `product.attributes`, and inspect each
`terms.OnDemand` price dimension. Confirm:

- The exact model ID is mapped to the catalog model, provider and `usagetype`;
  a family name or another model's rates is not enough.
- The product region matches the inference region, not merely the pricing API
  endpoint.
- Runtime and tier match the application. For `bedrock-runtime` standard
  inference, exclude `-mantle-`, priority, flex and hosted-batch entries.
  The grader's synchronous multi-image batch mode is not hosted batch pricing.
  A catalog naming discrepancy is not permission to assume another runtime:
  preserve it and resolve the exact mapping using the official model card.
- Input, output and any applicable cache dimensions have the expected currency,
  unit, range and effective date. Do not substitute cache-write for cache-read.
  An absent cache-read SKU does not establish a zero rate or prove unsupported
  caching; report what the catalog actually returned.
- Normalize rates with Python `decimal.Decimal` or another deterministic
  calculator. For an actual `1K tokens` dimension, multiply USD by `1000` to
  obtain USD per million tokens. Do not perform conversions by mental arithmetic
  or apply token conversions to request/image dimensions.

Preserve the raw response and a private evidence summary with actual retrieval
time in UTC, query filters, SKU/rate codes, effective dates, original units,
normalization and selected runtime/tier. Never hard-code this example's prices
or reuse its retrieval date as current evidence.

If the API is denied, credentials expire or a product is absent, distinguish the
exact error from unavailable pricing. Try the official AWS public Price List
Bulk API/catalog as an API alternative; use the relevant official pricing page
only when catalog APIs do not expose the needed product or dimension. Do not
silently switch models, regions or providers. Ask only for a necessary access or
configuration decision, not for the user to research public prices. Public
catalog rates do not establish account-specific discounts or final billed cost.
Control-plane model discovery is not price verification.

## Review and record private evidence

Review the retrieved official evidence yourself before populating configuration;
no rates are guessed or copied from another provider. The current CLI schema
uses `verification: manual` to record reviewed evidence; it does not mean the
teacher must fetch prices or that the assistant must use a browser. Its required
`source` value is the canonical AWS pricing overview URL below; preserve the
actual API response and retrieval method separately rather than claiming that
the website published a missing dimension. Do not add unsupported provenance
values or claim the CLI automatically approves rates or populates model YAML.

For each used generative model, private configuration requires:

- `pricing.<exact-model-ID>.input`, `.output`, and `.cached` unless explicitly
  disabled as described below: actual reviewed
  **USD per million tokens** rates. Zero is allowed only if genuinely verified,
  never as a placeholder for missing pricing.
- `pricing_sources.<exact-model-ID>.model`: the same exact model ID.
- `verification: manual`.
- `verified_at`: an actual timezone-bearing timestamp whose date, converted to
  UTC, is **today**, not stale or future evidence.
- `bedrock_endpoint`: the canonical runtime endpoint, such as
  `https://bedrock-runtime.us-east-1.amazonaws.com`.
- `region: us-east-1` (or the explicitly selected matching AWS region).
- `currency: USD`.
- `unit: USD per million tokens`.
- `source: https://aws.amazon.com/bedrock/pricing/`.

The shape is `pricing: {modelID: {input, cached, output}}` and
`pricing_sources: {modelID: {model, verification, verified_at, bedrock_endpoint,
region, currency, unit, source}}`. Model IDs with periods are literal YAML mapping
keys, not nested paths. No numeric sample or timestamp here constitutes evidence.
Never invent either; leave the stage blocked until review is complete.

**Disabled native prompt caching (not Kimi K3.1):** this bounded generative adapter explicitly
sets Strands `cache_config`, `cache_prompt` and `cache_tools` to `None`, accepts
only text/image input (not caller-supplied cache points), and tells the verifier
`prompt_caching=False`. For this operation, add `prompt_caching: disabled` to the
same-model `pricing_sources` entry and supply only `input` and `output` rates.
Omit `cached` rather than assigning null, zero or the input price. The verifier
accepts this mode only when both the evidence and operation explicitly disable
native prompt caching. Without that declaration, `cached` remains required.
Embeddings and images cannot use this generative exception.
Neither can models with automatic server-side caching: disabling explicit
cache controls is not proof that implicit caching is off.

Do not ask the user to supply an unpublished rate. An absent SKU is not proof
that a model lacks caching; the omission is justified by the adapter's disabled
operation, not by guessing model capability. Application response caching
(`caching.enabled`) is separate and does not establish native prompt-cache
applicability. Unexpected reported cache reads without a rate remain
UNPRICED/null in usage accounting; never claim they were free.

### Kimi K3.1 US-only layout pricing

Only exact `us.moonshotai.kimi-k3.1` is supported for annotation/layout.
Retrieve prices API-first for the exact Kimi K3.1 product. If the Price List
Query and Bulk catalogs omit it, preserve those results and use the pricing
table in the [official model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-moonshot-ai-kimi-k3-1-highspeed.html).
Never substitute K3 prices, Global CRIS prices, a different tier or runtime.
Do not silently re-label a catalog `-mantle-` dimension as runtime pricing.

The private configuration must declare the exact routing shape in
[configuration](configuration.md#us-only-kimi-k31-layout-comparison).
Use the profile ID as the literal key in both `pricing` and `pricing_sources`.
Require all four reviewed rates: `input`, `cached` (read), `output`,
`cache_write` (30-minute billing category). Alongside the usual exact-profile,
endpoint, region, currency, unit, source and same-day evidence, require:

```yaml
deployment_type: us-geographic
base_model: moonshotai.kimi-k3.1
inference_profile: us.moonshotai.kimi-k3.1
destination_regions: [us-east-1, us-east-2, us-west-2]
runtime: bedrock-runtime
service_tier: standard
model_card: https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-moonshot-ai-kimi-k3-1-highspeed.html
prompt_caching: implicit
cache_write_ttl: 30m
```

These are fields of the same-model source, not numeric rates or an approval.
The canonical `source` compatibility field remains the AWS pricing overview;
`model_card` and private raw evidence identify the actual fallback used.
Omit top-level `pricing_lookup` when mixing in-region and profile models;
otherwise it must match the applicable deployment mode and entry region.

Kimi K3.1 implicitly caches without explicit request controls. The verifier
rejects `prompt_caching: disabled`, omitted cache rates and unreviewed routes.
Before each inference the adapter checks the ACTIVE, SYSTEM_DEFINED profile
and exact three destination foundation-model ARNs. A mismatch or control-plane
failure stops before inference, without selecting another profile.
Cache read/write counts must both be reported, including explicit zeroes;
missing/invalid usage is UNPRICED/null, not zero. The documented 30-minute
cache-write billing category is attached only for this exact reviewed model.
Default reasoning effort is max; no effort override or cache-hit guarantee is made.

Keep the real file outside version control. Preserve the source configuration
and approvals: create a new private copy for changed rates/model/region settings
and a fresh run when bound inputs change. Do not edit historical evidence to make
an old approval appear current.

## Fail-closed checks

Missing applicable rates, invalid/nonfinite/negative values,
stale dates, wrong model IDs, noncanonical endpoints, mismatched regions or
incomplete provenance must block paid requests before model invocation.
An offline price cache is not permission to invoke. No fabricated free tier,
negotiated discount or model-family proxy is acceptable.

Generative text/image-input stages use real Strands `BedrockModel`.
Optional exact `amazon.titan-embed-text-v2:0` embeddings use boto3 `InvokeModel`
inside actual deterministic bounded Strands tool execution, not Converse,
an autonomous agent or a direct fallback. Its `pricing` entry needs only `input`
in USD per million tokens, with the same exact-model, endpoint/region-matching,
same-day `pricing_sources` evidence above.

Managed AgentCore Web Answer uses actual Strands `MCPClient` and a pre-existing
IAM-authenticated Gateway WebAnswer target in us-east-1. Processing uses geographic
cross-region inference within the supported geography, not strictly in-region.
Require top-level `web_answer_pricing: {request: ...}` with an actual reviewed rate, and
`web_answer_pricing_source` containing `verification: manual`, a timezone-bearing
`verified_at` from today in UTC, exact `gateway_url`, `tool_name`, matching
`region: us-east-1`, `currency: USD`, `unit: USD per Web Answer request`, and
`source: https://aws.amazon.com/bedrock/agentcore/pricing/`.
The ellipsis is not a valid rate. Never invent prices or assume free queries.
Web Answer/Gateway charges are separate: request-price estimates exclude Gateway
infrastructure/transport charges and are not invoices. One WebAnswer MCP call per
rubric question internally manages multiple searches and model synthesis; our
application makes no extra `BedrockModel` call and needs no separately priced
synthesis model.

Optional image generation supports explicitly selected ACTIVE
`us.stability.stable-image-control-sketch-v1:0` with us-east-1 entry and reviewed
US destinations, or legacy `stability.stable-image-core-v1:1` in
us-west-2, through actual deterministic bounded Strands `@tool.stream` execution
of boto3 `InvokeModel`, not a direct fallback. Core is **LEGACY since 2026-11-09**,
scheduled **EOL 2027-05-09T08:00Z**, explicit opt-in and never a core-grader default.
Existing access may be required; AVAILABLE metadata does not prove legacy access.
AWS blocks Core accounts without usage in the preceding 30 days. Do not retry
that ResourceNotFoundException. Pricing/consent cannot establish model availability.
No alternative third-party generative
provider was verified. Recheck lifecycle/access and do not add a fallback. Require
`pricing[stability.stable-image-core-v1:1].image`, an actual reviewed USD per image
rate, and same-model `pricing_sources` containing exact `model`,
`verification: manual`, today's UTC timezone-bearing `verified_at`,
`bedrock_endpoint: https://bedrock-runtime.us-west-2.amazonaws.com`,
`region: us-west-2`, `kind: image`, `size: '3:2'`, `quality: standard`,
`currency: USD`, `unit: USD per image`,
`source: https://aws.amazon.com/bedrock/pricing/`.
For Control Sketch, use the corresponding exact profile-key price and matching
us-east-1 endpoint, `deployment_type: us-geographic`, base model, US destinations,
runtime, standard tier and model-card evidence specified in
[configuration](configuration.md#separate-image-generation-resource).
Its only reference input is a locally rendered aggregate chart, not a student
scan or arbitrary upload. Rate-card lookup through the official read-only
`list-foundation-model-agreement-offers` API is an alternative when Price List
catalogs omit Stability. Match ControlSketch and all three US dimensions;
never use another service's rate. Looking up an offer does not accept it.
No guessed rate or arbitrary image editing/model support is implied.
No provisioning or other paid resources are authorized.

## Per-stage consent

**CLI-only paid execution:** preview and repeat a documented
`handwriting-grader` command. Cost consent never authorizes ad hoc inference
scripts, even for blank synthetic diagnostics or when they use Strands.
There is no documented standalone paid model-diagnostic command in this
checkout. If one is needed, stop and disclose the gap rather than invoke
`BedrockClient`/`BedrockModel` from custom code. Read-only AWS pricing,
control-plane checks and offline inspection remain allowed.

1. Reuse valid known configuration, but inspect current stage inputs and approvals.
2. Retrieve/review current official rates yourself using the API-first procedure
   above; do not make pricing research a user prerequisite.
   Preview exact model IDs, region/endpoint, data leaving the machine, request
   estimate/bounds, cache policy and verified rates. Explain uncertainty and retries.
3. Obtain explicit permission to transfer that data and incur those charges.
4. Repeat the intended command with `--confirm-cost`. Verification, model output,
   an earlier stage's consent or a passing test never authorizes a new paid stage.
5. Afterward run `cost-report --exam /private/exam.yaml` (and `--run CHILD` when
   applicable). Disclose partial results, failures, unpriced usage and retry limits.

Resume, retry and child regrade require separate preview/consent. In-flight calls
can be repeated and billed after interruption. Never run blind Python retry loops.
Every metadata-first recovery rechecks all script IDs before answers; current
human-approved parent identity lineage and fresh child review govern child runs.

Embedding grouping additionally requires `--revision EXACT_PREVIEW_REVISION`
from `cluster-answers --preview-embedding --exam /private/exam.yaml
--model-config /private/config.yaml`. Preview exact target/model/request upper
bound and review revision. Precomputed results are immutable and revision/config/
cache bound. `review-grading --confirm-cost` enables lazy optional paid embedding
tools, not eager calls when opening the editor.
`verify-rubric` previews without network; its separately consented paid run is
bounded to one WebAnswer MCP call per rubric question. Queries contain only
rubric/question material (1..30000 characters), no student data.
Preserve all structured answer blocks, citations and source URLs in
DOCX/XLSX/manifest; sources may be missing, so human review is mandatory and
verification cannot approve a rubric.

`advanced-report --infographics --image-model-config /private/image.config.yaml
--report-name reports-illustrated` previews offline without consent or writes;
the paid repeat needs `--confirm-cost` and source/configuration approval rechecks.
Send only aggregate/question analysis, no IDs/names/raw answers. Request budget
`image_options.max_requests` is 1..100 (default 100), one PNG per request, fixed
3:2 aspect ratio and standard pricing quality. Use a unique report name.
Human review must catch inaccurate text/infographics. Standard Word/PPT reports
stay offline without model configuration. Failed/unpriced attempts may charge.

## Accounting is not billing

Reports are offline estimates from recorded usage and reviewed rates, not an
invoice. Unknown historical rates/usage yield **UNPRICED** or JSON `null`, never
zero. Failed responses and individual transport retries may not have complete
token records; successful-call counts are not authoritative billed attempts.
Do not claim actual total spend including every failure/retry.
**AWS billing is authoritative.** Keep journals and reports private.
