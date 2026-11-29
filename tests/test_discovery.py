"""Offline capability policy and explicitly requested read-only AWS discovery."""

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import boto3
from botocore.stub import Stubber

from handwriting_grader.bedrock_discovery import discover_bedrock, report_bedrock
from handwriting_grader.discovery import (
    EMBEDDING_MODEL, IMAGE_MODEL, discover_and_report, validate_model_eligibility, write_model_config,
)
from tests.bedrock_test_support import ENDPOINT, MODEL
from handwriting_grader.profiles import KIMI_BASE_MODEL, KIMI_PROFILE


class TestBedrockConfiguration(unittest.TestCase):
    def test_kimi31_profile_is_exact_and_layout_only_without_changing_defaults(self):
        for stage in ("annotation", "layout"):
            validate_model_eligibility(KIMI_PROFILE, agent=stage)
        for stage in ("grading", "ocr", "metadata", "rubric", "moderation", "analytics"):
            with self.subTest(stage=stage), self.assertRaisesRegex(ValueError, "only for annotation/layout"):
                validate_model_eligibility(KIMI_PROFILE, agent=stage)
        for model in (KIMI_BASE_MODEL, "global." + KIMI_BASE_MODEL, "in." + KIMI_BASE_MODEL,
                      "us.moonshotai.kimi-k3", "school-kimi31"):
            with self.subTest(model=model), self.assertRaises(ValueError):
                validate_model_eligibility(model, agent="annotation")

    def test_exact_supported_families_and_vision_stages(self):
        for stage in ("grading", "batch_grading", "annotation", "batch_metadata_ocr", "layout"):
            for model in (MODEL, "qwen.qwen3-vl-235b-a22b"):
                validate_model_eligibility(model, agent=stage)
            for model in ("zai.glm-5", "zai.glm-4.7"):
                with self.subTest(stage=stage, model=model), self.assertRaisesRegex(ValueError, "text-only"):
                    validate_model_eligibility(model, agent=stage)
        validate_model_eligibility("zai.glm-5", agent="moderation")
        validate_model_eligibility("zai.glm-5", agent="analytics")
        for model in ("gpt-6.2-sol", "gemini-3-pro", "school-alias", "us." + MODEL, "moonshot.kimi-k3"):
            with self.assertRaises(ValueError):
                validate_model_eligibility(model, agent="grading")
        with self.assertRaisesRegex(ValueError, "aliases"):
            validate_model_eligibility("school-alias", base_model=MODEL)
        with self.assertRaisesRegex(ValueError, "Unknown"):
            validate_model_eligibility("zai.glm-5", agent="unreviewed-stage")
        validate_model_eligibility(EMBEDDING_MODEL, agent="embedding")
        validate_model_eligibility(IMAGE_MODEL, agent="analytics_image")
        for stage in ("grading", "ocr", "analytics"):
            for model in (EMBEDDING_MODEL, IMAGE_MODEL):
                with self.subTest(stage=stage, model=model), self.assertRaises(ValueError):
                    validate_model_eligibility(model, agent=stage)
        with self.assertRaisesRegex(ValueError, "Embedding"):
            validate_model_eligibility(MODEL, agent="embedding")

    def test_template_is_offline_unpriced_and_never_overwrites(self):
        output = io.StringIO()
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory, \
                patch.dict(os.environ, {"AWS_REGION": "us-west-2", "AWS_DEFAULT_REGION": "us-west-2"}), \
                patch("boto3.Session") as session, contextlib.redirect_stdout(output):
            path = Path(directory) / "config.yaml"
            config = discover_and_report(write_config=path)
            self.assertEqual(config["amazon_bedrock"]["region"], "us-east-1")
            self.assertEqual(config["pricing"], {})
            self.assertEqual(config["pricing_sources"], {})
            self.assertNotIn("embedding", config["models"])
            self.assertEqual(set(config["models"].values()), {MODEL})
            with self.assertRaises(FileExistsError):
                write_model_config(path, region="us-east-1")
            session.assert_not_called()
        self.assertIn("Main workflow: region=us-east-1; pinned model=moonshotai.kimi-k2.5", output.getvalue())
        self.assertIn("us-west-2 only, with a separate private image configuration", output.getvalue())
        self.assertIn("No automatic model or region fallback", output.getvalue())


class TestReadOnlyBedrockDiscovery(unittest.TestCase):
    def client(self):
        session = boto3.Session(aws_access_key_id="synthetic", aws_secret_access_key="synthetic",
                                region_name="us-east-1")
        return session.client("bedrock", region_name="us-east-1")

    def summary(self, model=MODEL, modalities=None):
        return {"modelArn": f"arn:aws:bedrock:us-east-1::foundation-model/{model}",
                "modelId": model, "modelName": model, "providerName": "Synthetic",
                "inputModalities": modalities or ["TEXT", "IMAGE"], "outputModalities": ["TEXT"],
                "responseStreamingSupported": True, "customizationsSupported": [],
                "inferenceTypesSupported": ["ON_DEMAND"], "modelLifecycle": {"status": "ACTIVE"}}

    def available(self):
        return {"modelId": MODEL, "authorizationStatus": "AUTHORIZED",
                "entitlementAvailability": "AVAILABLE", "regionAvailability": "AVAILABLE",
                "agreementAvailability": {"status": "AVAILABLE"}}

    def test_only_list_and_get_availability_with_no_inference_or_subscription(self):
        client = self.client()
        with Stubber(client) as stub:
            stub.add_response("list_foundation_models", {"modelSummaries": [
                self.summary(), self.summary("unsupported.other-model"),
            ]}, {})
            stub.add_response("get_foundation_model_availability", self.available(), {"modelId": MODEL})
            report = discover_bedrock("us-east-1", client=client)
            self.assertEqual(report["endpoint"], ENDPOINT)
            self.assertEqual(len(report["models"]), 1)
            self.assertTrue(report["models"][0]["usable"])
            stub.assert_no_pending_responses()

    def test_unavailable_access_is_reported_not_enabled(self):
        client = self.client()
        access = self.available()
        access["authorizationStatus"] = "NOT_AUTHORIZED"
        with Stubber(client) as stub, contextlib.redirect_stdout(io.StringIO()):
            stub.add_response("list_foundation_models", {"modelSummaries": [self.summary()]})
            stub.add_response("get_foundation_model_availability", access)
            report = report_bedrock("us-east-1", client=client)
            self.assertFalse(report["models"][0]["usable"])

    def test_catalog_modality_disagreement_fails_without_access_or_inference(self):
        client = Mock()
        client.list_foundation_models.return_value = {"modelSummaries": [self.summary(modalities=["TEXT"])]}
        with self.assertRaisesRegex(ValueError, "modalities"):
            discover_bedrock(client=client)
        client.get_foundation_model_availability.assert_not_called()
