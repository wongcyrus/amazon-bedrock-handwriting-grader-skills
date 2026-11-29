"""AWS pricing has no guessed rates or inherited Microsoft retail semantics."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import yaml

from handwriting_grader.pricing import (
    configured_models, fetch_and_report, lookup_pricing,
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

    def test_catalog_lookup_and_alias_leave_missing_prices_unapproved_offline(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            config = root / "model.yaml"
            write_new_config(config, {
                "amazon_bedrock": {"region": "us-east-1"},
                "models": {"grading": MODEL}, "pricing": {},
            })
            before = config.read_bytes()
            with patch("boto3.Session") as default_session:
                for index, function in enumerate((lookup_pricing, fetch_and_report)):
                    session = Mock()
                    session.client.return_value.get_paginator.return_value.paginate.side_effect = [
                        [{"Services": [{"ServiceCode": "AmazonBedrock",
                                        "AttributeNames": ["model", "regionCode", "usagetype"]}]}],
                        [{"AttributeValues": []}],
                    ]
                    result = function(config, root / f"lookup-{index}", session=session)
                    self.assertEqual(result["status"], "UNPRICED")
                    self.assertTrue(result["review_required"])
                    self.assertEqual(result["models"][MODEL]["status"], "UNPRICED")
                    self.assertTrue(all(rate is None
                                        for rate in result["models"][MODEL]["rates"].values()))
                    self.assertTrue(Path(result["report_path"]).is_file())
                    session.client.assert_called_once_with("pricing", region_name="us-east-1")
                default_session.assert_not_called()
            self.assertEqual(config.read_bytes(), before)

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
