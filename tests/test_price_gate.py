"""Each paid attempt needs same-day private evidence and an unchanged config."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import yaml

from handwriting_grader.bedrock_ai import BedrockClient
from handwriting_grader.discovery import EMBEDDING_MODEL, IMAGE_MODEL
from handwriting_grader.pricing import PriceVerificationError, RunPricingVerifier
from tests.bedrock_test_support import ENDPOINT, MODEL, manual_test_prices


class TestRunPricingGate(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.path = self.root / "private.yaml"
        self.now = datetime.now(timezone.utc)
        self.config = manual_test_prices()
        self.config["pricing_sources"][MODEL]["verified_at"] = self.now.isoformat()
        self.save()

    def save(self):
        self.path.write_text(yaml.safe_dump(self.config), encoding="utf-8")

    def verifier(self, **options):
        return RunPricingVerifier(self.path, now=lambda: self.now, **options)

    def test_every_check_revalidates_day_and_config_without_cached_approvals(self):
        verifier = self.verifier()
        self.assertEqual(verifier.verify(ENDPOINT, MODEL)["input"], 2)
        self.now += timedelta(days=1)
        with self.assertRaisesRegex(PriceVerificationError, "today"):
            verifier.verify(ENDPOINT, MODEL)
        self.assertEqual(len(verifier.checks), 1)

    def test_digest_change_stops_run_even_if_rates_and_timestamps_still_valid(self):
        verifier = self.verifier()
        verifier.verify(ENDPOINT, MODEL)
        with self.path.open("a", encoding="utf-8") as file:
            file.write("\n# changed review context\n")
        with self.assertRaisesRegex(PriceVerificationError, "changed"):
            verifier.verify(ENDPOINT, MODEL)

    def test_config_changed_during_strands_construction_stops_before_request(self):
        verifier = self.verifier()

        def mutate(**kwargs):
            self.path.write_text(self.path.read_text() + "\n# changed\n")
            from unittest.mock import Mock
            return Mock()

        with patch("strands.models.BedrockModel", side_effect=mutate) as provider, \
                patch("boto3.Session"):
            with self.assertRaisesRegex(PriceVerificationError, "changed"):
                BedrockClient(ENDPOINT, pricing_verifier=verifier).generate_content(
                    model=MODEL, contents="read")
            provider.return_value.stream.assert_not_called()

    def test_evidence_binds_endpoint_region_model_currency_units_and_aws_source(self):
        changes = {
            "model": "qwen.qwen3-vl-235b-a22b", "region": "us-west-2",
            "bedrock_endpoint": ENDPOINT.replace("us-east-1", "us-west-2"),
            "currency": "EUR", "unit": "USD per thousand tokens", "verification": "retail",
            "source": "https://aws.amazon.com/bedrock/pricing/?guessed=true",
            "verified_at": self.now.replace(tzinfo=None).isoformat(),
        }
        for key, value in changes.items():
            original = self.config["pricing_sources"][MODEL][key]
            self.config["pricing_sources"][MODEL][key] = value
            self.save()
            with self.subTest(key=key), self.assertRaises(PriceVerificationError):
                self.verifier().verify(ENDPOINT, MODEL)
            self.config["pricing_sources"][MODEL][key] = original

    def test_future_stale_and_non_utc_evidence_block(self):
        for stamp in ((self.now + timedelta(seconds=1)).isoformat(),
                      (self.now - timedelta(days=1)).isoformat(),
                      self.now.astimezone(timezone(timedelta(hours=8))).isoformat()):
            self.config["pricing_sources"][MODEL]["verified_at"] = stamp
            self.save()
            with self.subTest(stamp=stamp), self.assertRaises(PriceVerificationError):
                self.verifier().verify(ENDPOINT, MODEL)

    def test_optional_lookup_profile_must_match_exact_in_region_target(self):
        for profile in ({"region": "us-west-2", "deployment_type": "in-region"},
                        {"region": "us-east-1", "deployment_type": "global-standard"}):
            self.config["pricing_lookup"] = profile
            self.save()
            with self.assertRaises(PriceVerificationError):
                self.verifier().verify(ENDPOINT, MODEL)

    def test_private_evidence_is_persistent_and_flush_does_not_duplicate(self):
        directory = self.root / "logs"
        verifier = self.verifier(log_dir=directory)
        verifier.verify(ENDPOINT, MODEL)
        verifier.verify(ENDPOINT, MODEL)
        verifier.flush(directory)
        evidence = directory / "bedrock_price_checks.jsonl"
        records = [json.loads(line) for line in evidence.read_text().splitlines()]
        self.assertEqual(len(records), 2)
        self.assertEqual(len(records[0]["config_sha256"]), 64)
        self.assertEqual(records[0]["region"], "us-east-1")
        self.assertEqual(records[0]["endpoint"], ENDPOINT)
        self.assertEqual(evidence.stat().st_mode & 0o777, 0o600)
        new_directory = self.root / "other-logs"
        verifier.flush(new_directory)
        self.assertEqual(len((new_directory / evidence.name).read_text().splitlines()), 2)

    def test_missing_prices_or_invalid_rates_never_construct_strands(self):
        for invalid in ({}, {"input": 2, "cached": 0}, {"input": -1, "cached": 0, "output": 8},
                        {"input": 2, "cached": False, "output": 8},
                        {"input": 2, "cached": 0, "output": float("inf")}):
            self.config["pricing"][MODEL] = invalid
            self.save()
            with patch("strands.models.BedrockModel") as provider, \
                    patch("boto3.Session") as session, self.assertRaises(PriceVerificationError):
                BedrockClient(ENDPOINT, pricing_config=self.path).generate_content(model=MODEL, contents="read")
            provider.assert_not_called()
            session.assert_not_called()

    def test_profile_is_passed_only_after_verified_target(self):
        self.config["amazon_bedrock"]["profile"] = "school-grading"
        self.save()
        verifier = self.verifier()
        verifier.verify(ENDPOINT, MODEL)
        self.assertEqual(verifier.aws_options, {"region_name": "us-east-1", "profile_name": "school-grading"})

    def test_embeddings_require_exact_model_input_only_rates_and_operation_kind(self):
        self.config = manual_test_prices({
            "amazon_bedrock": {"region": "us-east-1"}, "models": {"embedding": EMBEDDING_MODEL},
        })
        self.config["pricing_sources"][EMBEDDING_MODEL]["verified_at"] = self.now.isoformat()
        self.save()
        verifier = self.verifier()
        self.assertEqual(verifier.verify(ENDPOINT, EMBEDDING_MODEL, kind="embedding"), {"input": 2})
        self.assertEqual(verifier.checks[-1]["kind"], "embedding")
        for model, kind in ((EMBEDDING_MODEL, "text"), (MODEL, "embedding")):
            with self.subTest(model=model), self.assertRaises(PriceVerificationError):
                self.verifier().verify(ENDPOINT, model, kind=kind)
        self.config["pricing"][EMBEDDING_MODEL]["output"] = 8
        self.save()
        with self.assertRaises(PriceVerificationError):
            self.verifier().verify(ENDPOINT, EMBEDDING_MODEL, kind="embedding")

    def answer_configuration(self):
        gateway = "https://school-search.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp"
        tool = "school___WebAnswer"
        self.config["agentcore_web_answer"] = {"gateway_url": gateway, "tool_name": tool, "region": "us-east-1"}
        self.config = manual_test_prices(self.config, web_answer=True)
        self.config["web_answer_pricing_source"]["verified_at"] = self.now.isoformat()
        self.save()
        return gateway, tool

    def test_answer_prices_bind_gateway_tool_region_units_date_and_digest(self):
        gateway, tool = self.answer_configuration()
        verifier = self.verifier(log_dir=self.root / "search-audit")
        self.assertEqual(verifier.verify_web_answer(gateway, tool), {"request": 0.001})
        self.assertEqual(verifier.checks[-1]["kind"], "web_answer")
        self.assertEqual(verifier.aws_options, {"region_name": "us-east-1"})
        with self.path.open("a") as file:
            file.write("\n# changed target context\n")
        with self.assertRaisesRegex(PriceVerificationError, "changed"):
            verifier.verify_web_answer(gateway, tool)
        for key, value in (
                ("gateway_url", gateway.replace("school-search", "other")),
                ("tool_name", "other___WebAnswer"), ("region", "us-west-2"),
                ("unit", "USD per million tokens"), ("source", "https://example.test/pricing"),
                ("verified_at", (self.now - timedelta(days=1)).isoformat())):
            old = self.config["web_answer_pricing_source"][key]
            self.config["web_answer_pricing_source"][key] = value
            self.save()
            with self.subTest(key=key), self.assertRaises(PriceVerificationError):
                self.verifier().verify_web_answer(gateway, tool)
            self.config["web_answer_pricing_source"][key] = old

    def test_answer_rejects_missing_invalid_or_cross_target_prices(self):
        gateway, tool = self.answer_configuration()
        for rates in ({}, {"request": None}, {"request": True}, {"request": -1},
                      {"request": float("inf")}, {"request": 1, "other": 1}):
            self.config["web_answer_pricing"] = rates
            self.save()
            with self.subTest(rates=rates), self.assertRaises(PriceVerificationError):
                self.verifier().verify_web_answer(gateway, tool)
        self.config["web_answer_pricing"] = {"request": 0.001}
        self.save()
        with self.assertRaises(PriceVerificationError):
            self.verifier().verify_web_answer(gateway.replace("https://", "http://"), tool)
        with self.assertRaises(PriceVerificationError):
            self.verifier().verify_web_answer(gateway, "school___OtherTool")

    def test_managed_answer_needs_no_application_model_or_token_prices(self):
        gateway, tool = self.answer_configuration()
        for key in ("models", "pricing", "pricing_sources"):
            self.config.pop(key)
        self.save()
        self.assertEqual(self.verifier().verify_web_answer(gateway, tool), {"request": 0.001})

    def test_stability_prices_are_per_image_and_bound_to_operation_region_and_output(self):
        endpoint = ENDPOINT.replace("us-east-1", "us-west-2")
        self.config = manual_test_prices({
            "amazon_bedrock": {"region": "us-west-2"}, "models": {"analytics_image": IMAGE_MODEL},
        }, endpoint=endpoint)
        self.config["pricing_sources"][IMAGE_MODEL]["verified_at"] = self.now.isoformat()
        self.save()
        options = {"kind": "image", "size": "3:2", "quality": "standard"}
        self.assertEqual(self.verifier().verify(endpoint, IMAGE_MODEL, **options), {"image": 0.123})
        for key, value in (("unit", "USD per million tokens"), ("size", "1:1"),
                           ("quality", "auto"), ("kind", "text")):
            source = self.config["pricing_sources"][IMAGE_MODEL]
            old = source[key]
            source[key] = value
            self.save()
            with self.subTest(key=key), self.assertRaises(PriceVerificationError):
                self.verifier().verify(endpoint, IMAGE_MODEL, **options)
            source[key] = old
        self.save()
        with self.assertRaises(PriceVerificationError):
            self.verifier().verify(endpoint, IMAGE_MODEL)
        self.config["pricing"][IMAGE_MODEL]["input"] = 2
        self.save()
        with self.assertRaises(PriceVerificationError):
            self.verifier().verify(endpoint, IMAGE_MODEL, **options)

    def test_yaml_native_timestamp_is_validated_and_persisted_as_utc_isoformat(self):
        self.config["pricing_sources"][MODEL]["verified_at"] = self.now
        self.save()
        verifier = self.verifier(log_dir=self.root / "logs")
        verifier.verify(ENDPOINT, MODEL)
        evidence = json.loads((self.root / "logs" / "bedrock_price_checks.jsonl").read_text())
        self.assertEqual(evidence["source"]["verified_at"], self.now.isoformat())
