# Amazon Bedrock usage telemetry and cost reporting

Strands `BedrockModel` response usage is adapted into the existing local
`CallTrace` schema: phase, step, exact model ID, token counts, image count,
latency, local-cache status, `cost_usd` and `cost_known`.
Deterministic workflow gates make no separate model-driven orchestration calls.

## Local journal and audit

The append-only `telemetry/bedrock_usage.jsonl` journal preserves recorded calls
across interruptions. Progress is labelled `[Amazon Bedrock Progress]`.
`handwriting-grader cost-report --exam /private/exam.yaml [--run CHILD]`
creates `cost_report.xlsx` and `cost_summary.json` offline, aggregating phase/model
usage and audit entries. Keep journals private: they are local, not tamper-proof.
The historical schema may label a model field `deployment`; its value in this
port is the exact Amazon Bedrock model ID, never a deployment alias.

These are **estimates, not invoices**. Failed responses and individual transport
retries may lack complete token records. Interrupted calls can incur charges
without a recorded successful response; recorded call counts are not authoritative
billed attempts or total spend. **AWS billing is authoritative.**
Always disclose coverage limits and unpriced entries.

## Verified pricing only

Private generative `pricing` is keyed by exact model ID with actual reviewed `input`,
`cached`, `output` rates in **USD per million tokens**. Same-model `pricing_sources` requires
`verification: manual`, an actual timezone-bearing `verified_at` from today in UTC,
matching canonical `bedrock_endpoint` and `region`, `currency: USD`,
`unit: USD per million tokens`, and
`source: https://aws.amazon.com/bedrock/pricing/`.
See [pricing](../.github/skills/handwriting-grading/references/pricing.md).

There is no automated provider retail-price fetch workflow or guessed default.
Missing, invalid, stale or mismatched evidence blocks paid model requests.
Price verification never grants inference consent and does not retroactively
reprice historical usage. An offline accounting cache alone cannot authorize AI.
Never fabricate prices, timestamps, discounts or provider-specific cache-write fees.

Accounting uses returned token categories and applicable reviewed rates. Unknown
rates/usage produce **UNPRICED** and JSON `null`, never a claim of free inference.
Reasoning usage does not imply a separately invented surcharge. Unsupported usage
categories must not silently become zero-cost components.

Before every paid stage, preview model/region/endpoint, data transfer, request
estimate and verified rates, then obtain `--confirm-cost`. Resume/retry/child
runs need separate consent. Offline reports and cache hits do not initiate cloud
inference. Afterward disclose successful usage, estimates, missing pricing and
failures, without claiming total spend including every unlogged retry.

## Optional feature accounting

Exact `amazon.titan-embed-text-v2:0` embeddings use input-only reviewed pricing
in USD per million tokens with the same-day `pricing_sources` contract.
Calls execute through boto3 `InvokeModel` inside actual deterministic bounded
Strands tool execution, not Converse or a direct fallback. Usage estimates must
not invent tokens absent from a response. Offline lexical grouping is the default.

Managed AgentCore Web Answer uses actual Strands `MCPClient` and a pre-existing
IAM-authenticated Gateway WebAnswer target. Top-level `web_answer_pricing.request`
and `web_answer_pricing_source` require manually reviewed same-day per-request USD
pricing with exact Gateway URL/tool/region identity. See
[configuration](model-configuration-and-caching.md#managed-agentcore-web-answer).
Web Answer/Gateway charges are separate; request-price estimates exclude Gateway
infrastructure/transport charges and are not invoices. One MCP call per rubric
question internally manages multiple searches and synthesis; our application
makes no extra synthesis model call and needs no separately priced synthesis model.
No guessed free tier or rate is permitted, and no new paid
or infrastructure resources are authorized.

Optional exact `stability.stable-image-core-v1:1` image generation in us-west-2
uses boto3 `InvokeModel` inside actual bounded Strands `@tool.stream` execution,
one PNG per request, fixed 3:2 aspect ratio and standard pricing quality.
Require actual reviewed `pricing[stability.stable-image-core-v1:1].image` and
same-model `pricing_sources` with today's UTC manual verification, exact
model/endpoint/region, `kind: image`, `size: '3:2'`, `quality: standard`,
USD per image and the official Bedrock pricing source. No direct SDK fallback
is permitted. Failed/unpriced attempts can still charge; do not claim complete
spend from successful image records. Ordinary reports/statistics remain offline.
