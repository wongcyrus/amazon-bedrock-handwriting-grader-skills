import json
import re
import unittest
from pathlib import Path
from urllib.parse import urlsplit

import yaml


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / ".github" / "skills" / "handwriting-grading"


class WorkspaceSkillTests(unittest.TestCase):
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
        self.assertIn("never rotate or reorder automatically", text)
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
            "Image editing/reference images and arbitrary image models are unsupported",
            "LEGACY since 2026-11-09",
            "EOL 2027-05-09T08:00Z",
            "explicit opt-in, never a core-grader default",
            "Existing access may be required",
            "does not promise another account's access",
            "No image inference or subscription was made",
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

    def test_workspace_guidance_does_not_reintroduce_original_provider_commands(self):
        documents = [ROOT / "README.md", *SKILL.rglob("*.md"), *(ROOT / "docs").rglob("*.md")]
        for document in documents:
            text = document.read_text(encoding="utf-8")
            with self.subTest(document=document):
                self.assertNotRegex(
                    text.lower(),
                    r"azure|foundry|microsoft|openai|agent-framework|--api-version v1|"
                    r"--orchestrator python|fetch-pricing|assets/branding|docs/blog-series",
                )
                for target in re.findall(r"\[[^\]]+\]\(([^)\s]+)\)", text):
                    parsed = urlsplit(target)
                    if not parsed.scheme and parsed.path:
                        self.assertTrue((document.parent / parsed.path).is_file(), target)
