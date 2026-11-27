# Workflow and human gates

The Amazon Bedrock port invokes generative text/image input through actual Strands
`BedrockModel`, Titan embeddings through boto3 `InvokeModel` inside actual
deterministic bounded Strands tool execution, Stability Core images through
bounded Strands `@tool.stream` execution of `InvokeModel`, and managed Web Answer
through actual Strands `MCPClient`. No direct SDK fallback, Converse embeddings
or autonomous application agent is used. Deterministic Python orchestration retains gates.
Models never grant approvals.

1. **Orient:** inspect existing configurations, artifacts and current hash-bound
   approvals; reuse valid known settings and ask only unresolved decisions.
   Offline preparation needs no AWS credentials. Use exact model IDs and
   `amazon_bedrock.region`, optional config `profile`/`AWS_PROFILE`, and AWS role/
   Identity Center credentials. Never write keys into YAML or command history.
   `discover-models --region us-east-1` and
   `discover-bedrock --region us-east-1 [--profile existing]` are control-plane
   only, not inference, pricing, quota tests or permission to send work.
2. **Prepare:** optional answer sheets can precede scans; inspect identities and
   pagination. `preflight` is offline/read-only. Review complete attendance and
   approve separately if configured. Confirm shared layout, scan order and paths.
   No scan-marker stage, heuristic orientation/order check or automatic alignment.
   Preserve images byte-for-byte; never automatically rotate/reorder or regenerate
   evidence. Source corrections need fresh preparation/review/approvals in a new
   output directory.
3. **Rubric:** import XLSX or preview/consent to paid DOCX extraction. Teacher
   checks all questions/criteria/maxima then explicitly approves. Optional
   `verify-rubric` previews without network; separately consented `--confirm-cost`
   permits one WebAnswer MCP call per rubric question. The service internally
   manages multiple searches and model synthesis; no extra application
   `BedrockModel` synthesis call. Queries (1..30000 characters) contain no student
   data. Preserve all structured answer blocks/citations/source URLs in
   DOCX/XLSX/manifest; human accuracy/source review is mandatory.
   Verification cannot approve a rubric.
4. **Regions:** render pages offline, optionally preview/consent to Strands layout
   proposals, then manually inspect every box/page, save and approve.
5. **Grading:** preview `grade --exam /private/exam.yaml --model-config
   /private/config.yaml --region us-east-1` (`--orchestrator strands` is the only
   supported selector). `workflow-grade` preserves the same gates.
   The endpoint is derived; normal use needs no endpoint/API-version flags.
   Require current manual exact-model pricing evidence and separate data/cost
   consent before `--confirm-cost`.
6. **ALL metadata before any answers:** approved regions → extract every script's
   ID/CLASS/NAME metadata → require complete, nonempty, unique IDs and exact
   **PRESENT-roster coverage** → only then process answers. Preserve leading zeroes;
   roster order is not required. Failure stops with private source PDF page/script
   diagnostics in `grading/id-check.json`, incomplete metadata checkpoint and no
   completed review workbook. The diagnostic is never approval or proof of correct
   identity/page interpretation.
   Every recovery rechecks the invariant. Metadata-first original resumes can
   separately consent to re-extract missing/invalid saved metadata, bypass known-
   rejected caches and check all IDs before answers. Children validate current
   human-approved parent identity lineage and need fresh child identity/score review.
7. **Modes/recovery:** batch is synchronous image groups, not hosted asynchronous
   batch. Application cap is 20 images (six scripts with three metadata fields);
   model/payload/context/output/quota limits still apply. Group comparisons do not
   guarantee whole-cohort consistency. Item mode text moderation cannot re-inspect
   diagrams. Roster assistance and blank filtering are fallible.
   Disclose failures and offer manual marking, quota investigation or separately
   previewed/consented targeted resume/retry/regrade; never blind retry loops.
8. **Grouping/review:** lexical grouping is offline. Inspect every identity,
   transcription, image, reasoning, flag and mark. Corrected/failed/flagged answers
   need manual marks. Saved edits and similarity suggestions are not approval.
   Review all rows, then explicitly approve; hash changes invalidate approval.
   Optional exact Titan V2 clustering requires `--preview-embedding` with exam
   and model configuration, then `--confirm-cost --revision EXACT_PREVIEW_REVISION`.
   Preview exact target/model/request upper bound and review revision. Precomputed
   results are immutable and review/config/cache bound.
   `review-grading --confirm-cost` enables lazy optional paid embedding tools;
   opening the editor does not call AWS.
9. **Post-approval options:** proactively offer offline reports/statistics/export;
   separately consented `ai-analysis`, teacher review/approval and offline
   `advanced-report` DOCX/PPTX; optional email preview/review/approval and separate
   dispatch. Optional `advanced-report --infographics --image-model-config
   /private/image.config.yaml --report-name reports-illustrated` previews offline
   without consent/writes; a separately consented `--confirm-cost` repeat uses
   exact Stability Core in us-west-2, reviewed per-image pricing and rechecked
   source/configuration approvals. Aggregate/question analysis only, no student
   IDs/names/raw answers. Review generated images and use a unique report name;
   precise text/infographic correctness is not guaranteed. Standard Word/PPT
   reports need no model configuration.
10. **Retention:** offer exact cleanup preview; preserve history and verified
    backups. Never delete without explicit authorization. Refresh the private
    teacher HTML index after each stage, failure and confirmed cleanup.

Image support is adapter-specific: only `stability.stable-image-core-v1:1`,
one PNG, fixed 3:2 aspect ratio, standard pricing quality, 1..100 requests.
No editing/reference images, arbitrary image models or direct fallback.
Optional Web Answer needs a pre-existing IAM-authenticated AgentCore Gateway
WebAnswer target, not Browser or third-party search, with SigV4, matching region
and current reviewed per-request pricing. Only us-east-1 entry region is currently
supported; processing uses geographic cross-region inference within the supported
geography, not a strictly in-region guarantee.
No new paid or infrastructure resources are authorized or provisioned.
See [configuration](configuration.md) for embedding bounds and Web Answer/image settings.
Offline lexical grouping, statistics, Office reports and gated email remain.

Native strict JSON is model-dependent: default `moonshotai.kimi-k2.5` supports it,
optional vision `qwen.qwen3-vl-235b-a22b` does not; `zai.glm-5` is text-only.
Local schema/range checks and human review remain mandatory.
See [pricing](pricing.md): never fabricate rates; unknown historical cost stays
UNPRICED/null, and AWS billing is authoritative. Control-plane availability,
passing tests or model decisions establish neither accuracy/speed nor approval.
