# Amazon Bedrock pricing and cost consent

## Manually reviewed private evidence

No rates are guessed or copied from another provider. Review the current
[official Amazon Bedrock pricing page](https://aws.amazon.com/bedrock/pricing/)
for each exact model ID and region. No automated retail-price fetch is provided.
Control-plane discovery is not price verification.

For each used generative model, private configuration requires:

- `pricing.<exact-model-ID>.input`, `.cached`, `.output`: actual reviewed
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

Keep the real file outside version control. Preserve the source configuration
and approvals: create a new private copy for changed rates/model/region settings
and a fresh run when bound inputs change. Do not edit historical evidence to make
an old approval appear current.

## Fail-closed checks

Missing rates, missing generative cached-token rates, invalid/nonfinite/negative values,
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

Optional image generation supports only `stability.stable-image-core-v1:1` in
us-west-2 through actual deterministic bounded Strands `@tool.stream` execution
of boto3 `InvokeModel`, not a direct fallback. Core is **LEGACY since 2026-11-09**,
scheduled **EOL 2027-05-09T08:00Z**, explicit opt-in and never a core-grader default.
Existing access may be required; setup-account availability is not a promise
of another account's access. Pricing/consent cannot establish model availability.
No image inference or subscription was made; no alternative third-party generative
provider was verified. Recheck lifecycle/access and do not add a fallback. Require
`pricing[stability.stable-image-core-v1:1].image`, an actual reviewed USD per image
rate, and same-model `pricing_sources` containing exact `model`,
`verification: manual`, today's UTC timezone-bearing `verified_at`,
`bedrock_endpoint: https://bedrock-runtime.us-west-2.amazonaws.com`,
`region: us-west-2`, `kind: image`, `size: '3:2'`, `quality: standard`,
`currency: USD`, `unit: USD per image`,
`source: https://aws.amazon.com/bedrock/pricing/`.
No guessed rate, editing/reference images or arbitrary model support is implied.
No provisioning or other paid resources are authorized.

## Per-stage consent

1. Reuse valid known configuration, but inspect current stage inputs and approvals.
2. Preview exact model IDs, region/endpoint, data leaving the machine, request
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
