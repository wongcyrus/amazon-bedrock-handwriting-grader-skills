"""AWS pricing has no guessed rates or inherited Microsoft retail semantics."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from handwriting_grader.pricing import (
    PriceVerificationError, configured_models, fetch_and_report, lookup_pricing,
    valid_rate, write_new_config,
)
from tests.bedrock_test_support import MODEL


class TestPrivateAWSPricing(unittest.TestCase):
    def test_configured_models_are_exact_and_stage_modality_is_enforced(self):
        config = {"amazon_bedrock": {"region": "us-east-1"}, "models": {"grading": MODEL}}
        self.assertEqual(configured_models(config), {MODEL: MODEL})
        config["models"]["moderation"] = "zai.glm-5"
        self.assertIn("zai.glm-5", configured_models(config))
        config["models"]["grading"] = "zai.glm-5"
        with self.assertRaisesRegex(ValueError, "text-only"):
            configured_models(config)

    def test_valid_rates_accept_explicit_zero_but_reject_invalid_values(self):
        for value in (0, 0.0, 1, 0.5, "0.5"):
            self.assertTrue(valid_rate(value))
        for value in (None, True, False, -1, float("nan"), float("inf"), {}, "not a price"):
            self.assertFalse(valid_rate(value))

    def test_automatic_pricing_lookup_explicitly_fails_without_network(self):
        with patch("urllib.request.urlopen") as network:
            for function in (lookup_pricing, fetch_and_report):
                with self.assertRaisesRegex(PriceVerificationError, "not implemented"):
                    function("us-east-1", "in-region")
            network.assert_not_called()

    def test_private_writer_never_overwrites_or_follows_existing_symlink(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            target = Path(directory) / "private.yaml"
            write_new_config(target, {"pricing": {}})
            self.assertEqual(yaml.safe_load(target.read_text()), {"pricing": {}})
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                write_new_config(target, {"changed": True})
            alias = Path(directory) / "alias.yaml"
            alias.symlink_to(target)
            with self.assertRaises(FileExistsError):
                write_new_config(alias, {})
