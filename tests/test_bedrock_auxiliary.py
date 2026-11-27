"""Optional capabilities fail closed, never bypassing Strands."""

import unittest
from unittest.mock import patch
from pathlib import Path

from handwriting_grader.bedrock_ai import BedrockClient, GenerationConfig, ReasoningConfig
from tests.bedrock_test_support import ENDPOINT, MODEL


class TestUnsupportedBedrockCapabilities(unittest.TestCase):
    def test_live_verification_rejects_before_reading_any_student_artifacts(self):
        from handwriting_grader.verification import verify_rubric

        with patch("strands.models.BedrockModel") as provider:
            with self.assertRaises((ValueError, OSError)):
                verify_rubric({}, Path.cwd(), "missing.yaml", "missing-models.yaml", ENDPOINT, "converse")
            provider.assert_not_called()

    def test_optional_report_images_reject_before_approvals_or_artifact_writes(self):
        from handwriting_grader.advanced import create_advanced_report

        with patch("handwriting_grader.advanced.read_approved_analysis") as read, \
                patch("strands.models.BedrockModel") as provider:
            for options in ({"infographics": True}, {"image_model": MODEL},
                            {"image_model_config": "missing.yaml"}):
                with self.subTest(options=options), self.assertRaisesRegex(ValueError, "Configure|require infographics"):
                    create_advanced_report({}, Path.cwd(), "missing.yaml", **options)
            read.assert_not_called()
            provider.assert_not_called()

    def test_editor_requires_embedding_configuration_before_artifact_reads_or_socket_binding(self):
        from handwriting_grader.score_editor import ScoreServer

        with patch("handwriting_grader.score_editor.load_state") as read, \
                patch("strands.models.BedrockModel") as provider:
            with self.assertRaisesRegex(ValueError, "Configure"):
                ScoreServer({"exam": {}, "layout": {"pages_per_student": 1}}, Path.cwd(), allow_ai=True,
                            embedding_model_config=Path.cwd() / "missing-models.yaml")
            read.assert_not_called()
            provider.assert_not_called()

    def test_optional_operations_do_not_construct_sdk_or_verify_prices(self):
        with patch("strands.models.BedrockModel") as model, patch("boto3.Session") as session:
            client = BedrockClient(ENDPOINT)
            operations = [
                lambda: client.embed_content(model=MODEL, contents=["answer"]),
                lambda: client.generate_image(model=MODEL, prompt="chart"),
                lambda: client.generate_content(model=MODEL, contents="search",
                                                 config=GenerationConfig(tools=["web_search"])),
                lambda: client.generate_content(model=MODEL, contents="read",
                                                 config=GenerationConfig(thinking_config=ReasoningConfig())),
            ]
            for operation in operations:
                with self.assertRaisesRegex(ValueError, "unsupported|not supported"):
                    operation()
            model.assert_not_called()
            session.assert_not_called()

    def test_invalid_token_limits_and_options_reject_before_model_construction(self):
        with patch("strands.models.BedrockModel") as provider:
            for limit in (None, True, 0, -1, 16385, 1.5):
                with self.subTest(limit=limit), self.assertRaises(ValueError):
                    BedrockClient(ENDPOINT).generate_content(
                        model=MODEL, contents="read", config=GenerationConfig(max_output_tokens=limit))
            for temperature in (True, float("nan"), -1, 2):
                with self.subTest(temperature=temperature), self.assertRaises(ValueError):
                    BedrockClient(ENDPOINT).generate_content(
                        model=MODEL, contents="read", config=GenerationConfig(temperature=temperature))
            provider.assert_not_called()
