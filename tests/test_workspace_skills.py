import json
import re
import unittest
from pathlib import Path
from urllib.parse import urlsplit

import yaml


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / ".github" / "skills" / "handwriting-grading"


class WorkspaceSkillTests(unittest.TestCase):
    def test_core_stages_are_non_skippable_and_only_add_ons_offer_skip(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertLess(text.index("## Mandatory task decisions"), text.index("## Prerequisites"))
        contract = " ".join(text.split("## Mandatory task decisions", 1)[1].split("## ", 1)[0].split())
        for rule in (
            "Core stages are mandatory and cannot be skipped.",
            "Do not offer skip for core stages or applicable safety gates.",
            "declines a required action or its cost, pause or stop",
            "Use grouped add-on menus, not a skip question at every step.",
            "Wait for an explicit menu response; do not preselect proceed",
            "Only an explicit submission has that meaning.",
            "do not ask settled questions again",
            "Unresolved extras do not block unrelated core work",
            "not a skip question",
            "a default, an existing artifact or missing configuration",
            "applies only to listed selectable add-ons, never core stages or applicable gates.",
            "Never skip required identity checks, human approvals or safety gates",
            "Selecting proceed is not paid consent",
            "workflow is paused, not complete",
        ):
            with self.subTest(rule=rule):
                self.assertIn(rule, contract)
        core = text.split("## Non-skippable core stages", 1)[1].split("\n## ", 1)[0]
        core_tasks = set(re.findall(r"^\| ([^|]+?) \|", core, re.M))
        required_core = {
            "Input validation", "Rubric preparation and approval", "Region setup and approval",
            "Metadata identity gate", "Grading", "Human score review and approval",
            "Attendance review and approval", "AI analysis review and approval",
            "Paid-stage preview and cost consent", "Email review and dispatch consent",
            "Cleanup backup and deletion consent",
        }
        self.assertFalse(required_core - core_tasks)
        self.assertNotIn("or skip", core.lower())
        self.assertNotIn("Offering every task and obtaining a proceed-or-skip", text)
        self.assertNotIn("For each unresolved add-on", text)
        self.assertNotIn("Stop for unresolved", text)
        self.assertNotIn("obtain a decision to skip those too", text)
        checklist = text.split("## Required task checklist", 1)[1].split("\n## ", 1)[0]
        tasks = set(re.findall(r"^\| ([^|]+?) \|", checklist, re.M))
        required = {
            "Printable answer sheets", "Reviewed attendance",
            "Cited rubric fact-checking", "Answer grouping",
            "Standard reports", "Statistics and plots", "AI feedback", "Word/PPT reports",
            "Visual infographics", "Moodle/LMS export", "Email distribution", "Retention/archive/cleanup",
        }
        self.assertFalse(required - tasks, f"Missing mandatory task decisions: {required - tasks}")
        self.assertFalse({"Rubric preparation", "Region setup"} & tasks)
        for name in ("workflow.md", "grading.md", "flow-and-parity.md"):
            with self.subTest(reference=name):
                reference = (SKILL / "references" / name).read_text(encoding="utf-8")
                self.assertIn("grouped add-on menus", reference.lower())
                self.assertNotIn("required proceed-or-skip", reference.lower())
                self.assertNotIn("stop for each unresolved", reference.lower())
                if name != "grading.md":
                    self.assertIn("non-skippable", reference)

    def skill_text(self):
        return " ".join(
            (SKILL / "SKILL.md").read_text(encoding="utf-8").split()
        )

    def test_workspace_discovers_skill_without_symlinks(self):
        for directory in (SKILL.parent.parent, SKILL.parent, SKILL):
            with self.subTest(directory=directory):
                self.assertTrue(directory.is_dir())
                self.assertFalse(directory.is_symlink())
        entry_point = SKILL / "SKILL.md"
        self.assertIn(entry_point, list(SKILL.parent.glob("*/SKILL.md")))
        frontmatter = entry_point.read_text(encoding="utf-8").split("---", 2)
        self.assertEqual(frontmatter[0], "")
        metadata = yaml.safe_load(frontmatter[1])
        self.assertEqual(metadata["name"], SKILL.name)
        self.assertIsInstance(metadata["description"], str)
        self.assertTrue(metadata["description"].strip())
        self.assertIn("Amazon Bedrock", metadata["description"])
        self.assertIn("Strands", metadata["description"])
        registry = json.loads((ROOT / ".agents" / "skills.json").read_text(encoding="utf-8"))
        for entry in registry["entries"]:
            registered_path = Path(entry["path"])
            with self.subTest(registered_path=registered_path):
                self.assertFalse(registered_path.is_absolute())
                self.assertTrue(
                    (ROOT / registered_path).resolve().is_relative_to(ROOT.resolve())
                )
        registered_skills = [
            path
            for entry in registry["entries"]
            for path in (ROOT / entry["path"]).glob("*/SKILL.md")
        ]
        self.assertIn(entry_point, registered_skills)

    def test_skill_resources_and_relative_links_survive_workspace_layout(self):
        references = SKILL / "references"
        self.assertTrue(references.is_dir())
        self.assertFalse(references.is_symlink())
        for document in SKILL.rglob("*.md"):
            self.assertFalse(document.is_symlink())
            text = document.read_text(encoding="utf-8")
            for target in re.findall(r"\[[^\]]+\]\(([^)\s]+)\)", text):
                parsed = urlsplit(target)
                if parsed.scheme or not parsed.path:
                    continue
                with self.subTest(document=document, target=target):
                    self.assertTrue((document.parent / parsed.path).is_file())

    def test_amazon_bedrock_skill_requires_actual_strands_model_integration(self):
        text = self.skill_text()
        self.assertIn("Strands `BedrockModel` for generative text/image input", text)
        self.assertIn("not direct SDK calls wrapped by a workflow", text)
        self.assertIn("boto3 `InvokeModel` inside actual deterministic bounded Strands tool execution", text)
        self.assertIn("not Converse or an autonomous agent", text)
        self.assertIn("Managed AgentCore Web Answer uses actual Strands `MCPClient`", text)
        self.assertIn("Stability image generation also uses bounded Strands `@tool.stream` execution", text)
        self.assertIn("Models never approve", text)
        self.assertIn("--model-config /private/config.yaml --region us-east-1", text)
        self.assertIn("--orchestrator strands", text)
        self.assertIn("control-plane only", text)
        self.assertIn("amazon_bedrock", text)
        self.assertIn("AWS_PROFILE", text)
        self.assertIn("Never put access keys in YAML or command history", text)
        self.assertIn("exact Amazon Bedrock model IDs, not deployment aliases", text)
        self.assertIn("moonshotai.kimi-k2.5", text)
        self.assertIn("qwen.qwen3-vl-235b-a22b", text)
        self.assertRegex(text, r"zai\.glm-5.*?\*\*text-only moderation/analytics\*\*")
        self.assertIn("Qwen VL lacks Amazon Bedrock strict JSON support", text)

    def test_skill_only_execution_forbids_ad_hoc_paid_diagnostics_and_wrappers(self):
        text = self.skill_text()
        boundary = text.split("## Mandatory CLI-only paid execution", 1)[1].split(
            "## Scope and availability", 1)[0]
        for requirement in (
            "Every paid model operation must use a documented `handwriting-grader` CLI command",
            "diagnostics, synthetic-image tests, recovery and comparisons",
            "Never write or run an ad hoc inference wrapper",
            "`python -c`", "`runpy`", "direct `BedrockClient`/`BedrockModel` construction",
            "Using Strands inside custom code does not make it a skill/CLI execution",
            "Cost consent does not waive this CLI-only boundary",
            "If no documented CLI command supports the required operation, stop",
            "Do not invent a diagnostic command or send a trial request",
            "skill-only execution is not permission to implement a workaround",
            "Read-only AWS control-plane and Price List API queries remain allowed",
            "Never describe assistant-prepared content as a model result",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, boundary)
        for name in ("workflow.md", "pricing.md", "regions.md"):
            reference = " ".join((SKILL / "references" / name).read_text().split())
            with self.subTest(reference=name):
                self.assertIn("CLI-only paid execution", reference)

    def test_skill_requires_existing_code_before_workflow_or_repair(self):
        contract = self.skill_text().split("## Reuse-first execution contract", 1)[1].split(
            "## Required task checklist", 1)[0]
        for requirement in (
            "running the existing skill, not developing a replacement",
            "workflow requests, not permission to rewrite the implementation",
            "handwriting-grader COMMAND --help",
            "Locate the existing handler",
            "Reuse those commands, validators, editors and report builders",
            "Separate instruction repair from implementation repair",
            "explicit bounded source-change authorization",
            "no standalone OCR-review or paid diagnostic CLI",
            "K3.1 is layout-only",
            "Preserve earlier code changes, original outputs and approvals",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, contract)
        self.assertLess(contract.index("Read its linked reference"), contract.index("Explain the current stage"))

    def test_skill_requires_proactive_plain_language_task_decisions(self):
        choices = self.skill_text().split("## Required task checklist", 1)[1].split(
            "## Mandatory CLI-only paid execution", 1)[0]
        for requirement in (
            "Assume the teacher does not know which options exist",
            "plain language",
            "available structured question tool",
            "After grading, before score review",
            "No grouping; free word-overlap grouping; or paid meaning-based grouping",
            "After score approval",
            "visual infographics",
            "After analysis approval",
            "text-only presentation or visual infographics",
            "Use grouped add-on menus",
            "do not silently skip or enable them",
            "does not mean the user declined embeddings",
            "Word/PPT does not select infographics",
            "`undecided`, `selected`, `skipped`, or `not applicable`",
            "Reuse valid explicit decisions on resume",
            "not a claim that the CLI implements an optional-choice wizard",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, choices)
        for name in ("workflow.md", "grading.md", "flow-and-parity.md"):
            text = " ".join((SKILL / "references" / name).read_text().split())
            with self.subTest(reference=name):
                self.assertIn("meaning-based", text)
                self.assertIn("infographics", text)
        grading = " ".join((SKILL / "references" / "grading.md").read_text().split())
        self.assertIn("Start `review-grading --exam /path/to/exam.yaml` yourself", grading)
        self.assertNotIn("Ask the teacher to run `review-grading", grading)

    def test_index_preserves_workflow_and_decisions_across_resumes(self):
        index = self.skill_text().split("## Teacher output index", 1)[1].split(
            "## Prepare or resume an exam", 1)[0]
        for requirement in (
            "Persistent workflow ledger, not a fresh free-flow plan on every run",
            "Read the existing index before choosing the next step",
            "Keep the same four sections and stage order across refreshes",
            "Current deliverables", "Workflow ledger", "Decisions and next step",
            "Run history and costs",
            "Keep every stage visible",
            "Keep selection, execution, human approval and paid consent separate",
            "Explicitly include embeddings and infographics even before they are ready",
            "A refresh must not reset choices to defaults",
            "Change the agreed plan only after an explicit user decision",
            "Changed inputs or stale approvals block the affected stages",
            "Record the next supported command or human action before pausing",
            "Do not treat an index entry as authorization",
            "leaving unknown choices `undecided`",
            "<!-- handwriting-grading:index:start -->",
            "<!-- handwriting-grading:index:end -->",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, index)
        workflow = " ".join((SKILL / "references" / "workflow.md").read_text().split())
        self.assertIn("Read the existing index before choosing the next step", workflow)
        self.assertIn("Stale evidence changes readiness, not the user's selection", workflow)
        self.assertIn("These helpers add no automatic execution or new approval schema", workflow)
        self.assertIn("build-index --exam", index)
        self.assertIn("workflow-plan --exam", workflow)

    def test_metadata_gate_precedes_answers_and_survives_recovery(self):
        text = self.skill_text()
        gate = text.split("**ALL-script metadata-only identity gate:**", 1)[1]
        gate = gate.split("- Batch means", 1)[0]
        metadata = gate.index("extract every student's ID/CLASS/NAME metadata")
        validation = gate.index("IDs must be complete, nonempty, unique")
        answers = gate.index("Only a pass automatically continues to answers")
        self.assertLess(metadata, validation)
        self.assertLess(validation, answers)
        for requirement in (
            "without scanning or grading any answers",
            "PRESENT roster exactly",
            "Preserve leading zeroes",
            "incomplete metadata checkpoint",
            "no completed review workbook",
            "grading/id-check.json",
            "exact 1-based source PDF page",
            "Every recovery validates the same identity invariant",
            "recheck all IDs before answers",
            "bypassing known-rejected cache entries",
            "current human-approved parent identity lineage",
            "fresh child identity/score review",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, gate.replace("**", ""))
        self.assertIn("bounded offline scanner registration", text)
        self.assertIn("never reorder scans", text)
        self.assertIn("not silent regeneration", text)

    def test_optional_images_are_adapter_limited_and_explicitly_consented(self):
        text = self.skill_text()
        scope = text.split("## Scope and availability", 1)[1].split(
            "## Safety and provider boundary", 1
        )[0]
        for capability in (
            "Embeddings",
            "Optional image generation/infographics",
            "Cited rubric fact-checking",
            "pre-existing IAM-authenticated AgentCore Gateway WebAnswer target",
            "not Browser or third-party search",
            "no provisioning is performed",
            "stability.stable-image-core-v1:1",
            "us-west-2",
            "text-to-image one PNG",
            "fixed 3:2 aspect ratio and standard pricing quality",
            "us.stability.stable-image-control-sketch-v1:0",
            "aggregate-score chart as a reference",
            "Arbitrary image editing/reference images and arbitrary image models are unsupported",
            "LEGACY since 2026-11-09",
            "EOL 2027-05-09T08:00Z",
            "explicit opt-in, never a core-grader default",
            "Existing access may be required",
            "does not establish legacy eligibility",
            "30 days",
            "before every request",
            "No alternative third-party generative provider was verified",
        ):
            with self.subTest(capability=capability):
                self.assertIn(capability, scope)
        self.assertIn("No direct SDK fallback", scope)
        self.assertIn("does not enable other image models/features", scope)
        configuration = " ".join(
            (SKILL / "references" / "configuration.md").read_text(encoding="utf-8").split()
        )
        for requirement in (
            "Ordinary Word/PPT `advanced-report` remains offline and needs no model config",
            "--infographics --image-model-config /private/image.config.yaml --report-name reports-illustrated",
            "previews offline without consent or writes",
            "paid repeat requires `--confirm-cost`",
            "source/configuration approval rechecks",
            "unique report name",
            "amazon_bedrock.region: us-west-2",
            "models.analytics_image: stability.stable-image-core-v1:1",
            "image_options: {max_requests: 100}",
            "max_requests must be an integer 1..100",
            "boto3 `InvokeModel` executes inside actual deterministic bounded Strands `@tool.stream` execution",
            "no student IDs, names or raw answers",
            "Precise text/infographic correctness is not guaranteed",
            "pricing[stability.stable-image-core-v1:1].image",
            "kind: image",
            "size: '3:2'",
            "quality: standard",
            "unit: USD per image",
            "https://bedrock-runtime.us-west-2.amazonaws.com",
            "today's UTC",
            "failed/unpriced attempts can still incur charges",
            "LEGACY since 2026-11-09",
            "EOL 2027-05-09T08:00Z",
            "Existing access may be required",
            "no fallback is authorized",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, configuration)
        self.assertIn("offline lexical", text)
        self.assertIn("separate `send-email --confirm-send`", text)
        self.assertIn("`--confirm-delete`", text)

    def test_embedding_guidance_binds_paid_execution_to_preview_and_review(self):
        text = self.skill_text()
        configuration = " ".join(
            (SKILL / "references" / "configuration.md").read_text(encoding="utf-8").split()
        )
        for requirement in (
            "amazon.titan-embed-text-v2:0",
            "max_requests: 1000",
            "dimensions: 1024",
            "1..1000",
            "1024/512/256",
            "8192 UTF-8 bytes",
            "no tokenizer or silent truncation",
            "input-only reviewed price",
            "same-day",
            "boto3 `InvokeModel` runs inside actual deterministic bounded Strands tool execution",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, configuration)
        for requirement in (
            "offline lexical",
            "--preview-embedding --exam /private/exam.yaml --model-config /private/config.yaml",
            "exact target/model/request upper bound and review revision",
            "--confirm-cost --revision EXACT_PREVIEW_REVISION",
            "precomputed results are immutable",
            "configuration and cache bound",
            "`review-grading --confirm-cost` enables lazy optional paid embedding tools",
            "opening the editor does not call AWS",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, text)

    def test_web_answer_requires_iam_pricing_consent_and_human_review(self):
        configuration = " ".join(
            (SKILL / "references" / "configuration.md").read_text(encoding="utf-8").split()
        )
        for requirement in (
            "agentcore_web_answer",
            "https://GATEWAY.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp",
            "region: us-east-1",
            "tool_name: TARGET___WebAnswer",
            "max_queries: 20",
            "with no `max_results`",
            "region must match Bedrock",
            "us-east-1 only",
            "geographic cross-region inference within the supported geography",
            "not a strictly in-region guarantee",
            "Strands `MCPClient`, SigV4",
            "amazon_bedrock.profile",
            "AWS_PROFILE",
            "no API keys, Browser, third-party search",
            "web_answer_pricing: {request: ...}",
            "web_answer_pricing_source",
            "verification: manual",
            "verified_at",
            "today's UTC",
            "gateway_url",
            "tool_name",
            "currency: USD",
            "unit: USD per Web Answer request",
            "https://aws.amazon.com/bedrock/agentcore/pricing/",
            "Never guess rates",
            "Web Answer/Gateway charges are separate",
            "exclude Gateway infrastructure/transport charges",
            "not invoices",
            "No new paid or infrastructure resources are authorized",
            "`verify-rubric` previews without network",
            "separately consented `--confirm-cost`",
            "one WebAnswer MCP call per rubric question",
            "internally performs multiple searches and model synthesis",
            "no extra `BedrockModel` call",
            "no separately priced synthesis model",
            "1..30000 characters",
            "no student data",
            "Preserve all structured answer blocks, citations and source URLs in DOCX/XLSX/manifest",
            "sources may be missing, so human review is mandatory",
            "cannot approve a rubric",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, configuration)
        self.assertNotIn("agentcore_search", configuration)
        self.assertNotIn("search_pricing", configuration)
        self.assertNotIn("___WebSearch", configuration)

    def test_manual_pricing_does_not_authorize_inference(self):
        pricing = " ".join(
            (SKILL / "references" / "pricing.md").read_text(encoding="utf-8").split()
        )
        for field in (
            "input", "cached", "output", "verification: manual", "verified_at",
            "bedrock_endpoint", "region: us-east-1", "currency: USD",
            "unit: USD per million tokens", "https://aws.amazon.com/bedrock/pricing/",
        ):
            with self.subTest(field=field):
                self.assertIn(field, pricing)
        self.assertIn("timezone-bearing timestamp", pricing)
        self.assertIn("today", pricing)
        self.assertIn("Never invent", pricing)
        self.assertIn("must block paid requests before model invocation", pricing)
        self.assertIn("never authorizes a new paid stage", pricing)
        self.assertIn("AWS billing is authoritative", pricing)

    def test_region_review_requires_live_interactive_editor_not_static_substitute(self):
        skill = self.skill_text()
        regions = " ".join(
            (SKILL / "references" / "regions.md").read_text(encoding="utf-8").split()
        )
        self.assertIn("Start `handwriting-grader review-regions --exam /private/exam.yaml` yourself", skill)
        for requirement in (
            "The assistant starts the interactive editor",
            "not a static HTML export",
            "Verify that the process is running",
            "/api/state",
            "including `/#TOKEN`",
            "Keep the server running across turns",
            "Save and mark reviewed",
            "Approve all regions",
            "Do not substitute static HTML",
            "chat approval form",
            "Previews are supplementary",
            'If the teacher asks "how to review"',
            "Do not claim the editor is ready until its responsiveness has been verified",
            "must not click approval controls",
            "Verify the approval is current",
            "Stop the local `review-regions` server after verified approval or cancellation",
            "explicitly chosen offline/manual alternative",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, regions)

    def test_pricing_guidance_uses_official_api_without_user_rate_research(self):
        skill = self.skill_text()
        pricing = " ".join(
            (SKILL / "references" / "pricing.md").read_text(encoding="utf-8").split()
        )
        self.assertIn("query the official AWS Price List API first", skill)
        self.assertIn("preferring the official Python SDK (`boto3`)", skill)
        for requirement in (
            "Do not ask the user to look up public rates or supply pricing evidence",
            "Prefer the official Python SDK (`boto3`)",
            "Use AWS CLI only when the SDK is unavailable",
            "pricing.get_paginator(\"get_products\")",
            "An IAM denial or missing catalog product is not an SDK limitation",
            "Paid inference still requires the documented grading CLI and Strands integration",
            "aws pricing describe-services",
            "aws pricing get-attribute-values",
            "aws pricing get-products",
            "Field=model,Value=Kimi K2.5",
            "Field=regionCode,Value=us-east-1",
            "Allow full pagination",
            "terms.OnDemand",
            "exclude `-mantle-`, priority, flex and hosted-batch entries",
            "decimal.Decimal",
            "Preserve the raw response",
            "actual retrieval time in UTC",
            "official AWS public Price List Bulk API/catalog",
            "Do not ask the user to supply an unpublished rate",
            "prompt_caching: disabled",
            "prompt_caching=False",
            "Without that declaration, `cached` remains required",
            "Application response caching (`caching.enabled`) is separate",
            "Unexpected reported cache reads without a rate remain UNPRICED/null",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, pricing)
        self.assertNotIn("No automated retail-price fetch is provided", pricing)

    def test_workspace_guidance_does_not_reintroduce_original_provider_commands(self):
        documents = [ROOT / "README.md", *SKILL.rglob("*.md"), *(ROOT / "docs").rglob("*.md")]
        for document in documents:
            text = document.read_text(encoding="utf-8")
            with self.subTest(document=document):
                self.assertNotRegex(
                    text.lower(),
                    r"azure|foundry|microsoft|openai|agent-framework|--api-version v1|"
                    r"--orchestrator python|fetch-pricing|docs/blog-series",
                )
                for target in re.findall(r"\[[^\]]+\]\(([^)\s]+)\)", text):
                    parsed = urlsplit(target)
                    if not parsed.scheme and parsed.path:
                        self.assertTrue((document.parent / parsed.path).is_file(), target)
