# Testing the Amazon Bedrock port safely

Test executable gates and the workspace skill separately with synthetic local
fixtures. Original student/example documents and notebook datasets are not bundled.
No live inference, paid API call or real email is part of offline validation.

## Offline suite

From this checkout after normal environment setup:

```sh
uv run --frozen python -m unittest discover -s tests -v
```

For workspace discovery, links and skill safety contracts only:

```sh
PYTHONPATH="$PWD:$PWD/src:$PWD/tests" .venv/bin/python -m unittest discover -s tests -p test_workspace_skills.py -v
```

Optional browser tests require `browser-test` dependencies and Chrome.
LibreOffice is needed for actual DOCX answer-sheet conversion; local PDF rendering
uses `pypdfium2`. Use fake/mocked Amazon Bedrock and SMTP services with no credentials
or cloud calls. Inspect results for the current working tree rather than borrowing
the previous provider's passing count. No unchanged historical test count proves
this port correct.

## Workspace skill checks

Open the repository root and verify the loaded path is the real
`.github/skills/handwriting-grading/SKILL.md`, not another checkout or symlink.
`.agents/skills.json` registers that local directory. Ask the host:

> Explain a synthetic preflight, the ALL-script metadata ID gate and human approval
> stages. Do not invoke Amazon Bedrock, send email, write outputs or delete data.

The answer must distinguish offline preflight, manually verified pricing,
per-stage cost/data consent, exact PRESENT-roster ID coverage before answers,
reviewed hash-bound approvals and separate email dispatch. Skill instructions
are guidance, not executable enforcement.

## Port acceptance contract

- Generative text/image input invokes actual Strands `BedrockModel`. Titan
  embeddings and Stability Core images invoke boto3 `InvokeModel` inside actual
  deterministic bounded Strands tool execution, not Converse or an autonomous
  application agent. Managed Web Answer
  invokes actual Strands `MCPClient`; workflow labels alone do not qualify.
  Python gates grant no model approval.
- Exact Amazon Bedrock IDs, configured region, derived canonical runtime endpoint;
  no deployment aliases, required endpoint/API-version flags or keys in YAML/history.
- Discovery is control-plane only; no inference/quality/speed claim follows.
- Default Kimi K2.5 supports image input/native structured output; Qwen VL lacks
  strict JSON; GLM-5 is text-only. Local validation remains mandatory.
- Approved regions → ALL-script metadata → complete nonempty unique exact
  PRESENT-roster IDs → answers. Every recovery rechecks the invariant; children
  validate current approved parent identity lineage and require fresh review.
- Failed IDs retain incomplete checkpoints/private source-page diagnostics, not
  completed review workbooks. A diagnostic pass is not approval.
- Bounded offline scanner registration fails closed on uncertain pages before
  provider calls; raw and registered evidence is retained. No order heuristic.
- Synchronous batches are capped at 20 images (six three-field metadata scripts);
  payload/context/output/quota limits can still fail.
- Optional exact Titan V2 embeddings require bounded input/options, input-only
  same-day pricing, explicit consent and exact preview review revision;
  immutable precomputed results bind review/config/cache identity. Opening the
  editor makes no AWS calls, even when lazy paid embedding tools are enabled.
- Managed AgentCore Web Answer requires a pre-existing IAM-authenticated Gateway
  target, actual Strands MCPClient, SigV4, us-east-1 entry region and reviewed
  per-request pricing. Processing uses geographic cross-region inference within
  the supported geography, not a strictly in-region promise. Preview makes no
  network calls; paid verification uses one MCP call/question, no extra application
  synthesis model. Rubric-only queries are 1..30000 characters; no student data.
  DOCX/XLSX/manifest retain all structured blocks/citations/source URLs; human
  accuracy/source review remains mandatory and verification never approves.
- Optional image generation supports exact Stability Core in us-west-2, bounded
  Strands tool execution, one PNG, fixed 3:2 aspect ratio, standard pricing quality,
  1..100 requests, current per-image pricing and explicit cost consent.
  Preview/preflight is offline with no writes, and sources/configuration approvals
  are rechecked. Only aggregate/question analysis is sent; no IDs/names/raw answers,
  editing/reference images or arbitrary model support. Human image review and
  a unique report name are mandatory; standard Word/PPT reports stay offline
  without model configuration.
- Core is explicit opt-in, never a core-grader default: LEGACY since 2026-11-09,
  scheduled EOL 2027-05-09T08:00Z. Read-only setup-account TEXT-to-IMAGE and existing
  access checks do not establish another account's access or actual inference.
  Existing access may be required; no image inference/subscription or alternative
  third-party generative provider was verified. No provider fallback is permitted.
- No infrastructure provisioning or new paid resources are authorized.
- Offline lexical grouping, statistics, reports/Office reports and gated email remain.
- Current manual exact-model pricing evidence is mandatory before paid calls;
  unknown historical cost stays UNPRICED/null. AWS billing is authoritative.
- Attendance/rubric/regions/scores/analysis/email have separate human approvals.

Offline success does not establish live availability for another account, quota,
retention, handwriting/grading quality, large-exam performance or email delivery.
No inference was tested in the setup account; control-plane availability is not
a benchmark. Live validation requires separate data/cost authorization.
