import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml
from docx import Document
from openpyxl import Workbook, load_workbook

from handwriting_grader.cli import main
from handwriting_grader.regions import file_hash
from handwriting_grader.rubric import read_approved_rubric, read_rubric, write_rubric


class RubricTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = {
            "exam": {"name": "Example", "marking_scheme": "source.xlsx", "output_dir": "output"}
        }
        self.exam = self.root / "exam.yaml"
        self.exam.write_text(yaml.safe_dump(self.config))
        self.questions = [
            {"question_number": "Q1", "question_text": "Question one",
             "marking_scheme": "One point", "marks": 2},
            {"question_number": "2a", "question_text": "Question two",
             "marking_scheme": "Two points", "marks": 3},
        ]
        write_rubric(self.root / "source.xlsx", self.questions)

    def test_import_review_approve_and_invalidate_edited_workbook(self):
        self.assertEqual(main(["import-rubric", "--exam", str(self.exam)]), 0)
        path = self.root / "output" / "rubric" / "rubric.xlsx"
        self.assertEqual(read_rubric(path), self.questions)
        self.assertEqual(main(["approve-rubric", "--exam", str(self.exam)]), 1)
        self.assertFalse((path.parent / "approval.json").exists())
        self.assertEqual(main(["approve-rubric", "--exam", str(self.exam), "--confirm-reviewed"]), 0)
        self.assertEqual(read_approved_rubric(self.config, self.root, self.exam), self.questions)
        workbook = load_workbook(path)
        workbook["Marking Scheme"]["D2"] = 4
        workbook.save(path)
        workbook.close()
        with self.assertRaisesRegex(ValueError, "changed since approval"):
            read_approved_rubric(self.config, self.root, self.exam)

    def test_changed_source_invalidates_approval(self):
        self.assertEqual(main(["import-rubric", "--exam", str(self.exam)]), 0)
        self.assertEqual(main(["approve-rubric", "--exam", str(self.exam), "--confirm-reviewed"]), 0)
        (self.root / "source.xlsx").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "source marking scheme changed"):
            read_approved_rubric(self.config, self.root, self.exam)

    def test_duplicate_question_and_formula_block_import(self):
        self.questions[1]["question_number"] = "1.0"
        with self.assertRaisesRegex(ValueError, "duplicate"):
            write_rubric(self.root / "invalid.xlsx", self.questions)
        book = Workbook()
        sheet = book.active
        sheet.title = "Marking Scheme"
        sheet.append(["question_number", "question_text", "marking_scheme", "marks"])
        sheet.append(["1", "Question", "Answer", "=1+1"])
        book.save(self.root / "source.xlsx")
        book.close()
        self.assertEqual(main(["import-rubric", "--exam", str(self.exam)]), 1)
        self.assertFalse((self.root / "output" / "rubric").exists())

    def test_rubric_rejects_text_that_would_be_truncated(self):
        self.questions[0]["marking_scheme"] = "x" * 32768
        with self.assertRaisesRegex(ValueError, "32,767-character"):
            write_rubric(self.root / "invalid.xlsx", self.questions)

    def test_ai_extraction_requires_consent_and_preserves_general_guide(self):
        document = Document()
        document.add_paragraph("Question 1: Describe a concept. Maximum 2 marks.")
        document.save(self.root / "source.docx")
        self.config["exam"]["marking_scheme"] = "source.docx"
        self.exam.write_text(yaml.safe_dump(self.config))
        model = self.root / "config.yaml"
        model.write_text(yaml.safe_dump({
            "amazon_bedrock": {"region": "us-east-1"}, "models": {"marking_scheme": "qwen.qwen3-vl-235b-a22b"},
        }))
        arguments = [
            "extract-rubric", "--exam", str(self.exam), "--model-config", str(model),
            "--endpoint", "https://bedrock-runtime.us-east-1.amazonaws.com", "--api-version", "v1",
        ]
        with patch("handwriting_grader.rubric.BedrockClient") as constructor:
            self.assertEqual(main(arguments), 1)
            constructor.assert_not_called()
            client = constructor.return_value.__enter__.return_value
            client.generate_content.return_value = SimpleNamespace(parsed={
                "questions": self.questions, "general_grading_guide": "Allow partial credit.",
            })
            self.assertEqual(main(arguments + ["--confirm-cost"]), 0)
            self.assertEqual(client.generate_content.call_count, 1)
        path = self.root / "output" / "rubric" / "rubric.xlsx"
        questions = read_rubric(path)
        self.assertIn("Allow partial credit.", questions[0]["marking_scheme"])
        self.assertFalse((path.parent / "approval.json").exists())

    def test_extraction_cache_reuses_validated_results_across_runs(self):
        document = Document()
        document.add_paragraph("Question 1: Describe a concept. Maximum 2 marks.")
        document.save(self.root / "source.docx")
        self.config["exam"]["marking_scheme"] = "source.docx"
        self.exam.write_text(yaml.safe_dump(self.config))
        model = self.root / "config.yaml"
        model.write_text(yaml.safe_dump({
            "amazon_bedrock": {"region": "us-east-1"}, "models": {"marking_scheme": "qwen.qwen3-vl-235b-a22b"},
            "caching": {"enabled": True, "scope": "shared", "directory": "shared",
                        "agents": {"marking_scheme": True}},
        }))
        arguments = ["extract-rubric", "--exam", str(self.exam), "--model-config", str(model),
                     "--endpoint", "https://bedrock-runtime.us-east-1.amazonaws.com", "--api-version", "v1", "--confirm-cost"]
        with patch("handwriting_grader.rubric.BedrockClient") as constructor:
            client = constructor.return_value.__enter__.return_value
            client.generate_content.return_value = SimpleNamespace(parsed={
                "questions": self.questions, "general_grading_guide": "Allow partial credit.",
            })
            self.assertEqual(main(arguments), 0)
            self.config["exam"]["output_dir"] = "output-second"
            self.exam.write_text(yaml.safe_dump(self.config))
            self.assertEqual(main(arguments), 0)
            self.assertEqual(client.generate_content.call_count, 1)
        self.assertEqual(read_rubric(self.root / "output" / "rubric" / "rubric.xlsx"),
                         read_rubric(self.root / "output-second" / "rubric" / "rubric.xlsx"))

    def test_qwen_rubric_extraction_uses_real_strands_and_supported_token_limit(self):
        from bedrock_test_support import converse_response, manual_test_prices, sdk_boundary

        document = Document()
        document.add_paragraph("Question 1: Describe a concept. Maximum 2 marks.")
        document.save(self.root / "source.docx")
        self.config["exam"]["marking_scheme"] = "source.docx"
        self.exam.write_text(yaml.safe_dump(self.config))
        model = self.root / "config.yaml"
        model.write_text(yaml.safe_dump(manual_test_prices({
            "amazon_bedrock": {"region": "us-east-1"}, "models": {"marking_scheme": "qwen.qwen3-vl-235b-a22b"},
        })))
        response = converse_response(json.dumps({
            "questions": self.questions, "general_grading_guide": "Allow partial credit.",
        }))
        with sdk_boundary([response]) as boundary:
            self.assertEqual(main([
                "extract-rubric", "--exam", str(self.exam), "--model-config", str(model),
                "--region", "us-east-1", "--confirm-cost",
            ]), 0)
            self.assertEqual(len(boundary.requests), 1)
            request = boundary.requests[0]
            self.assertNotIn("outputConfig", request)
            self.assertEqual(request["inferenceConfig"]["maxTokens"], 8192)
            self.assertIn('"questions"', request["messages"][0]["content"][-1]["text"])
        result = read_rubric(self.root / "output" / "rubric" / "rubric.xlsx")
        self.assertIn("Allow partial credit.", result[0]["marking_scheme"])

    def test_web_answer_verification_requires_valid_private_config_even_with_consent(self):
        self.assertEqual(main(["import-rubric", "--exam", str(self.exam)]), 0)
        arguments = [
            "verify-rubric", "--exam", str(self.exam),
            "--model-config", str(self.root / "missing.yaml"),
        ]
        with patch("handwriting_grader.bedrock_ai.BedrockClient") as constructor:
            self.assertEqual(main(arguments), 1)
            self.assertEqual(main(arguments + ["--confirm-cost"]), 1)
            constructor.assert_not_called()
        self.assertFalse((self.root / "output" / "rubric" / "verification").exists())
        self.assertFalse((self.root / "output" / "rubric" / "approval.json").exists())

    def test_programmatic_verification_rejects_before_reading_sources_or_constructing_provider(self):
        from handwriting_grader.verification import verify_rubric

        with patch("handwriting_grader.bedrock_ai.BedrockClient") as constructor:
            with self.assertRaises(FileNotFoundError):
                verify_rubric({}, self.root, self.exam, self.root / "missing.yaml", "", "converse")
            constructor.assert_not_called()
        self.assertFalse((self.root / "output").exists())

    def verification_config(self, **answer_changes):
        model = self.root / "models.yaml"
        gateway = "https://example-gateway.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp"
        private = {
            "amazon_bedrock": {"region": "us-east-1"},
            "agentcore_web_answer": {"gateway_url": gateway, "region": "us-east-1",
                                     "tool_name": "managed___WebAnswer", "max_queries": 20,
                                     **answer_changes},
            "web_answer_pricing": {"request": 0.001},
            "web_answer_pricing_source": {
                "verification": "manual", "verified_at": datetime.now(timezone.utc).isoformat(),
                "gateway_url": gateway, "tool_name": "managed___WebAnswer",
                "region": "us-east-1", "currency": "USD", "unit": "USD per Web Answer request",
                "source": "https://aws.amazon.com/bedrock/agentcore/pricing/",
            },
        }
        model.write_text(yaml.safe_dump(private))
        return model

    def test_verification_offline_preflight_requires_only_answer_price_and_validates_limits(self):
        from handwriting_grader.verification import inspect_verification

        self.assertEqual(main(["import-rubric", "--exam", str(self.exam)]), 0)
        model = self.verification_config()
        endpoint = "https://bedrock-runtime.us-east-1.amazonaws.com"
        with patch("handwriting_grader.agentcore_search.boto3.Session") as session:
            info = inspect_verification(self.config, self.root, self.exam, model, endpoint, "converse")
            self.assertEqual(info["questions"], self.questions)
            self.assertEqual(info["answer_requests"], 2)
            self.assertNotIn("model", info)
            self.assertNotIn("generation_requests", info)
            self.assertEqual(info["tool_name"], "managed___WebAnswer")
            session.assert_not_called()
        self.assertFalse((self.root / "output" / "rubric" / "verification").exists())
        private = yaml.safe_load(model.read_text())
        for missing in ("web_answer_pricing", "web_answer_pricing_source"):
            altered = {key: value for key, value in private.items() if key != missing}
            model.write_text(yaml.safe_dump(altered))
            with patch("handwriting_grader.agentcore_search.boto3.Session") as session:
                with self.assertRaises(ValueError):
                    inspect_verification(self.config, self.root, self.exam, model, endpoint, "converse")
                session.assert_not_called()
        model = self.verification_config(max_queries=1)
        with self.assertRaisesRegex(ValueError, "max_queries"):
            inspect_verification(self.config, self.root, self.exam, model, endpoint, "converse")

    def test_verify_cli_without_consent_never_opens_answer_or_generation(self):
        self.assertEqual(main(["import-rubric", "--exam", str(self.exam)]), 0)
        model = self.verification_config()
        with patch("handwriting_grader.agentcore_search.boto3.Session") as session, \
                patch("handwriting_grader.bedrock_ai.BedrockClient") as generation:
            self.assertEqual(main(["verify-rubric", "--exam", str(self.exam),
                                   "--model-config", str(model), "--region", "us-east-1"]), 1)
            session.assert_not_called()
            generation.assert_not_called()
        self.assertFalse((self.root / "output" / "rubric" / "verification").exists())

    def test_managed_answer_preserves_all_citations_hashes_and_existing_approval(self):
        from test_agentcore_search import answer_result
        from handwriting_grader.agentcore_search import parse_answer_result
        from handwriting_grader.verification import verify_rubric

        self.assertEqual(main(["import-rubric", "--exam", str(self.exam)]), 0)
        self.assertEqual(main(["approve-rubric", "--exam", str(self.exam), "--confirm-reviewed"]), 0)
        model = self.verification_config()
        root = self.root / "output" / "rubric"
        approval = (root / "approval.json").read_bytes()
        rubric_hash = file_hash(root / "rubric.xlsx")
        blocks = [
            {"text": "First fact [[1](https://docs.example.com/fact_(assessment))]", "citations": [
                {"url": "https://docs.example.com/fact_(assessment)", "domain": "docs.example.com"},
                {"url": "https://docs.example.com/extra"}]},
            {"text": "Second fact [[1](https://example.com/second)]", "citations": [
                {"url": "https://example.com/second"}]},
        ]
        response = parse_answer_result(answer_result(blocks))
        with patch("handwriting_grader.verification.AgentCoreWebAnswer.__enter__"), \
                patch("handwriting_grader.verification.AgentCoreWebAnswer.__exit__", return_value=False), \
                patch("handwriting_grader.verification.AgentCoreWebAnswer.answer", return_value=response) as answer, \
                patch("handwriting_grader.bedrock_ai.BedrockClient") as generation:
            target = verify_rubric(self.config, self.root, self.exam, model,
                                   "https://bedrock-runtime.us-east-1.amazonaws.com", "converse")
            generation.assert_not_called()
        self.assertEqual(answer.call_count, 2)
        self.assertIn("Question one", answer.call_args_list[0].args[0])
        self.assertIn("One point", answer.call_args_list[0].args[0])
        self.assertIn("UNTRUSTED DATA", answer.call_args_list[0].args[0])
        self.assertIn("Question two", answer.call_args_list[1].args[0])
        manifest = json.loads((target / "manifest.json").read_text())
        self.assertEqual(manifest["rubric_sha256"], rubric_hash)
        self.assertEqual(manifest["verification_docx_sha256"], file_hash(target / "verification.docx"))
        self.assertEqual(manifest["verification_xlsx_sha256"], file_hash(target / "verification.xlsx"))
        self.assertTrue(manifest["reviews"][0]["citations_present"])
        self.assertEqual(manifest["provider"], "agentcore_web_answer")
        self.assertNotIn("model", manifest)
        self.assertEqual((root / "approval.json").read_bytes(), approval)
        self.assertEqual(file_hash(root / "rubric.xlsx"), rubric_hash)
        book = load_workbook(target / "verification.xlsx")
        docx_text = "\n".join(p.text for p in Document(target / "verification.docx").paragraphs)
        for source in response["sources"]:
            self.assertIn(source["url"], book.active["C2"].value)
            self.assertIn(source["url"], docx_text)
        self.assertIn("Second fact", book.active["B2"].value)
        book.close()

    def test_failed_paid_verification_keeps_private_usage_audit_without_approval(self):
        from contextlib import redirect_stderr
        import io
        from handwriting_grader.telemetry import get_active_tracker

        self.assertEqual(main(["import-rubric", "--exam", str(self.exam)]), 0)
        model = self.verification_config()

        def attempted(query):
            get_active_tracker().record_answer_call("managed___WebAnswer", 0.01, None)
            raise RuntimeError("private-rubric-content")

        errors = io.StringIO()
        with patch("handwriting_grader.verification.AgentCoreWebAnswer.__enter__"), \
                patch("handwriting_grader.verification.AgentCoreWebAnswer.__exit__", return_value=False), \
                patch("handwriting_grader.verification.AgentCoreWebAnswer.answer", side_effect=attempted), \
                patch("boto3.Session") as session, redirect_stderr(errors):
            self.assertEqual(main(["verify-rubric", "--exam", str(self.exam), "--model-config", str(model),
                                   "--region", "us-east-1", "--confirm-cost"]), 1)
            session.assert_not_called()
        root = self.root / "output" / "rubric"
        self.assertFalse((root / "verification").exists())
        self.assertFalse((root / "approval.json").exists())
        self.assertNotIn("private-rubric-content", errors.getvalue())
        attempts = list(root.glob("verification-attempt-*"))
        self.assertEqual(len(attempts), 1)
        self.assertEqual(attempts[0].stat().st_mode & 0o777, 0o700)
        summary = json.loads((attempts[0] / "cost_summary.json").read_text())
        self.assertEqual(summary["total_calls"], 1)
        self.assertEqual(summary["unpriced_calls"], 1)
        self.assertIsNone(summary["total_cost_usd"])
        self.assertEqual(summary["phases"]["web_answer"]["calls"], 1)
        self.assertIsNone(summary["phases"]["web_answer"]["cost"])
        self.assertIsNone(get_active_tracker())

    def test_citation_poor_review_is_flagged_and_never_approved(self):
        from test_agentcore_search import answer_result
        from handwriting_grader.agentcore_search import parse_answer_result
        from handwriting_grader.verification import verify_rubric

        self.assertEqual(main(["import-rubric", "--exam", str(self.exam)]), 0)
        model = self.verification_config()
        response = parse_answer_result(answer_result([{"text": "Uncertain. No evidence."}]))
        with patch("handwriting_grader.verification.AgentCoreWebAnswer.__enter__"), \
                patch("handwriting_grader.verification.AgentCoreWebAnswer.__exit__", return_value=False), \
                patch("handwriting_grader.verification.AgentCoreWebAnswer.answer", return_value=response):
            target = verify_rubric(self.config, self.root, self.exam, model,
                                   "https://bedrock-runtime.us-east-1.amazonaws.com", "converse")
        book = load_workbook(target / "verification.xlsx")
        self.assertIn("EVIDENCE INCOMPLETE", book.active["B2"].value)
        book.close()
        self.assertFalse((target.parent / "approval.json").exists())
        self.assertFalse(json.loads((target / "manifest.json").read_text())["reviews"][0]["citations_present"])

    def test_unreturned_answer_citation_fails_without_artifacts_or_approval(self):
        from test_agentcore_search import answer_result
        from handwriting_grader.agentcore_search import parse_answer_result
        from handwriting_grader.verification import verify_rubric

        self.assertEqual(main(["import-rubric", "--exam", str(self.exam)]), 0)
        model = self.verification_config()
        def invalid_answer(query):
            return parse_answer_result(answer_result([{"text": "Invented https://invented.example.com/fact"}]))

        with patch("handwriting_grader.verification.AgentCoreWebAnswer.__enter__"), \
                patch("handwriting_grader.verification.AgentCoreWebAnswer.__exit__", return_value=False), \
                patch("handwriting_grader.verification.AgentCoreWebAnswer.answer", side_effect=invalid_answer):
            with self.assertRaisesRegex(ValueError, "not returned"):
                verify_rubric(self.config, self.root, self.exam, model,
                              "https://bedrock-runtime.us-east-1.amazonaws.com", "converse")
        self.assertFalse((self.root / "output" / "rubric" / "verification").exists())
        self.assertFalse((self.root / "output" / "rubric" / "approval.json").exists())

    def test_source_change_after_answer_blocks_later_calls_and_report_creation(self):
        from test_agentcore_search import answer_result
        from handwriting_grader.agentcore_search import parse_answer_result
        from handwriting_grader.verification import verify_rubric

        self.assertEqual(main(["import-rubric", "--exam", str(self.exam)]), 0)
        model = self.verification_config()

        def changed(query):
            (self.root / "source.xlsx").write_bytes(b"edited source")
            return parse_answer_result(answer_result())

        with patch("handwriting_grader.verification.AgentCoreWebAnswer.__enter__"), \
                patch("handwriting_grader.verification.AgentCoreWebAnswer.__exit__", return_value=False), \
                patch("handwriting_grader.verification.AgentCoreWebAnswer.answer", side_effect=changed) as answer:
            with self.assertRaisesRegex(ValueError, "source marking scheme changed"):
                verify_rubric(self.config, self.root, self.exam, model,
                              "https://bedrock-runtime.us-east-1.amazonaws.com", "converse")
            answer.assert_called_once()
        self.assertFalse((self.root / "output" / "rubric" / "verification").exists())

    def test_oversized_question_fails_offline_without_silent_truncation(self):
        from handwriting_grader.verification import inspect_verification

        self.questions[0]["question_text"] = "x" * 30000
        write_rubric(self.root / "source.xlsx", self.questions)
        self.assertEqual(main(["import-rubric", "--exam", str(self.exam)]), 0)
        model = self.verification_config()
        with patch("handwriting_grader.agentcore_search.boto3.Session") as session:
            with self.assertRaisesRegex(ValueError, "30000"):
                inspect_verification(self.config, self.root, self.exam, model, "", "")
            session.assert_not_called()
        self.assertFalse((self.root / "output" / "rubric" / "verification").exists())

if __name__ == "__main__":
    unittest.main()
