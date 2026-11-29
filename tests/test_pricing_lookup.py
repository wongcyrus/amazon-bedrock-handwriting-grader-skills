"""Offline Price List SDK pagination, provenance and fail-closed candidates."""

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import yaml
from botocore.exceptions import ClientError

from handwriting_grader.pricing import fetch_and_report, lookup_pricing


MODEL = "moonshotai.kimi-k2.5"
NOW = datetime(2026, 11, 29, 2, 30, tzinfo=timezone.utc)


def product(category, rate="0.000123456789", *, region="us-east-1",
            suffix="", unit="1K tokens", **attributes):
    usage = f"USE1-Kimi-K2.5-{category}-Token{suffix}"
    return json.dumps({
        "product": {"sku": usage, "attributes": {
            "model": "Kimi K2.5", "regionCode": region,
            "provider": "Moonshot AI", "usagetype": usage, **attributes,
        }},
        "terms": {"OnDemand": {"term": {
            "effectiveDate": "2026-11-01T00:00:00Z",
            "priceDimensions": {"dimension": {
                "rateCode": usage + ".rate", "description": category + " tokens",
                "unit": unit, "beginRange": "0", "endRange": "Inf",
                "pricePerUnit": {"USD": rate},
            }},
        }}},
    })


class FakePaginator:
    def __init__(self, client, operation):
        self.client, self.operation = client, operation

    def paginate(self, **kwargs):
        self.client.calls.append((self.operation, kwargs))
        for page in self.client.pages[self.operation]:
            if isinstance(page, Exception):
                raise page
            self.client.yielded.append((self.operation, page))
            yield page


class FakeClient:
    def __init__(self, products=()):
        self.calls, self.yielded = [], []
        self.pages = {
            "describe_services": [
                {"Services": [{"ServiceCode": "AmazonBedrock", "AttributeNames": ["model"]}],
                 "NextToken": "services-next"},
                {"Services": [{"ServiceCode": "AmazonBedrock",
                               "AttributeNames": ["regionCode", "usagetype"]}]},
            ],
            "get_attribute_values": [
                {"AttributeValues": [{"Value": "Other model"}], "NextToken": "names-next"},
                {"AttributeValues": [{"Value": "Kimi K2.5"}]},
            ],
            "get_products": [{"PriceList": list(products[:1]), "NextToken": "products-next"},
                             {"PriceList": list(products[1:])}],
        }

    def get_paginator(self, operation):
        return FakePaginator(self, operation)


class FakeSession:
    def __init__(self, client):
        self.pricing, self.calls = client, []

    def client(self, service, **kwargs):
        self.calls.append((service, kwargs))
        return self.pricing


class PricingLookupTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.config = self.root / "model.yaml"
        self.settings = {"amazon_bedrock": {"region": "us-east-1", "profile": "existing"},
                         "models": {"grading": MODEL}, "pricing": {}}
        self.save_config()

    def save_config(self):
        self.config.write_text(yaml.safe_dump(self.settings), encoding="utf-8")

    def lookup(self, products=(), *, client=None, output="evidence"):
        self.client = client or FakeClient(products)
        self.session = FakeSession(self.client)
        return lookup_pricing(self.config, self.root / output, session=self.session, now=NOW)

    def test_all_pagination_decimal_rates_raw_evidence_and_source_preserved(self):
        before = self.config.read_bytes()
        result = self.lookup([product("Input"), product("Output", "0.0002"),
                              product("CacheReadInput", "0.00001"),
                              product("CacheWriteInput", "0.0003")])
        self.assertEqual(result["status"], "CANDIDATE_REVIEW_REQUIRED")
        self.assertTrue(result["review_required"])
        self.assertEqual(result["models"][MODEL]["rates"]["input"], "0.123456789000")
        self.assertEqual(result["models"][MODEL]["rates"]["cached"], "0.01000")
        self.assertEqual(result["models"][MODEL]["rates"]["cache_write"], "0.3000")
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(self.session.calls, [("pricing", {"region_name": "us-east-1"})])
        self.assertEqual([op for op, _ in self.client.calls],
                         ["describe_services", "get_attribute_values", "get_products"])
        self.assertEqual(len(self.client.yielded), 6)
        raw = json.loads(Path(result["raw_path"]).read_text())
        self.assertEqual(raw["retrieved_at"], NOW.isoformat())
        self.assertTrue(all(len(query["pages"]) == 2 for query in raw["queries"]))
        self.assertEqual(raw["queries"][-1]["parameters"]["Filters"], [
            {"Type": "TERM_MATCH", "Field": "model", "Value": "Kimi K2.5"},
            {"Type": "TERM_MATCH", "Field": "regionCode", "Value": "us-east-1"},
        ])
        selected = result["models"][MODEL]["candidates"][0]
        for key in ("sku", "rate_code", "effective_date", "currency", "original_unit",
                    "original_rate", "begin_range", "end_range", "attributes"):
            self.assertIn(key, selected)
        self.assertEqual(json.loads(Path(result["report_path"]).read_text()), result)
        self.assertEqual(Path(result["report_path"]).stat().st_mode & 0o777, 0o600)
        self.assertEqual(Path(result["raw_path"]).stat().st_mode & 0o777, 0o600)
        self.assertEqual(Path(result["report_path"]).parent.stat().st_mode & 0o777, 0o700)

    def test_wrong_runtime_tier_and_region_do_not_supply_rates(self):
        result = self.lookup([
            product("Input", suffix="-mantle"), product("Input", suffix="-Priority"),
            product("Input", suffix="-Flex"), product("Input", suffix="-HostedBatch"),
            product("Input", region="us-west-2"), product("Input", runtime="other"),
            product("Input", serviceTier="priority"), product("Output"),
        ])
        row = result["models"][MODEL]
        self.assertEqual(result["status"], "UNPRICED")
        self.assertIsNone(row["rates"]["input"])
        self.assertEqual(len(row["rejected"]), 7)

    def test_missing_cache_read_is_not_zero_or_cache_write(self):
        result = self.lookup([product("Input"), product("Output"), product("CacheWriteInput")])
        row = result["models"][MODEL]
        self.assertEqual(row["status"], "UNPRICED")
        self.assertIsNone(row["rates"]["cached"])
        self.assertIsNotNone(row["rates"]["cache_write"])
        self.assertIn("Missing applicable dimensions: cached", row["reasons"])

    def test_explicit_disabled_cache_yields_only_input_output_candidates(self):
        self.settings["pricing_sources"] = {MODEL: {"prompt_caching": "disabled"}}
        self.save_config()
        result = self.lookup([product("Input"), product("Output")])
        self.assertEqual(result["status"], "CANDIDATE_REVIEW_REQUIRED")
        self.assertIsNone(result["models"][MODEL]["rates"]["cached"])

    def test_unknown_exact_mapping_does_not_query_family_products(self):
        self.settings["models"] = {"moderation": "zai.glm-5"}
        self.save_config()
        result = self.lookup()
        self.assertEqual(result["status"], "UNPRICED")
        self.assertIn("No established exact model-to-catalog mapping",
                      result["models"]["zai.glm-5"]["reasons"])
        self.assertNotIn("get_products", [op for op, _ in self.client.calls])

    def test_access_failure_is_distinct_and_partial_pages_are_preserved(self):
        client = FakeClient()
        client.pages["get_attribute_values"].append(ClientError(
            {"Error": {"Code": "AccessDeniedException", "Message": "Denied"}},
            "GetAttributeValues"))
        result = self.lookup(client=client)
        self.assertEqual(result["status"], "ACCESS_ERROR")
        self.assertEqual(result["error"]["code"], "AccessDeniedException")
        raw = json.loads(Path(result["raw_path"]).read_text())
        self.assertEqual(len(raw["queries"][-1]["pages"]), 2)
        self.assertEqual(result["models"][MODEL]["status"], "UNPRICED")

    def test_catalog_absence_is_explicit_without_fallback(self):
        client = FakeClient()
        client.pages["get_attribute_values"] = [{"AttributeValues": []}]
        result = self.lookup(client=client)
        self.assertEqual(result["status"], "UNPRICED")
        self.assertIn("Exact mapped model absent from public API catalog",
                      result["models"][MODEL]["reasons"])
        self.assertNotIn("get_products", [op for op, _ in self.client.calls])

    def test_usage_family_substring_and_provider_mismatch_are_rejected(self):
        wrong_usage = json.loads(product("Input"))
        wrong_usage["product"]["attributes"]["usagetype"] = "USE1-OtherKimi-K2.5-Input"
        result = self.lookup([json.dumps(wrong_usage), product("Input", provider="Other"),
                              product("Output"), product("CacheRead")])
        self.assertEqual(result["status"], "UNPRICED")
        self.assertIsNone(result["models"][MODEL]["rates"]["input"])
        self.assertEqual(len(result["models"][MODEL]["rejected"]), 2)

    def test_bad_units_ranges_dates_and_ambiguous_dimensions_are_unpriced(self):
        cases = []
        for field, value in (("unit", "requests"), ("beginRange", "1000"),
                             ("endRange", "1000")):
            value_product = json.loads(product("Input"))
            value_product["terms"]["OnDemand"]["term"]["priceDimensions"]["dimension"][field] = value
            cases.append(value_product)
        future = json.loads(product("Input"))
        future["terms"]["OnDemand"]["term"]["effectiveDate"] = "2027-01-01T00:00:00Z"
        cases.append(future)
        cases.append(json.loads(product("InputOutput")))
        cases.append(json.loads(product("Input", unit="1K tokens", rate="NaN")))
        for index, bad in enumerate(cases):
            with self.subTest(index=index):
                result = self.lookup([json.dumps(bad), product("Output"), product("CacheRead")],
                                     output=f"invalid-{index}")
                self.assertEqual(result["status"], "UNPRICED")
                self.assertIsNone(result["models"][MODEL]["rates"]["input"])
                self.assertTrue(result["models"][MODEL]["reasons"])
        result = self.lookup([product("Input"), product("Input", "0.2"),
                              product("Output"), product("CacheRead")], output="ambiguous")
        self.assertEqual(result["status"], "UNPRICED")
        self.assertIsNone(result["models"][MODEL]["rates"]["input"])

    def test_million_and_single_token_units_normalize_with_decimal(self):
        result = self.lookup([product("Input", "0.123456789", unit="1M tokens"),
                              product("Output", "0.0000002", unit="tokens"),
                              product("CacheRead", "0", unit="1M tokens")])
        rates = result["models"][MODEL]["rates"]
        self.assertEqual(rates["input"], "0.123456789")
        self.assertEqual(rates["output"], "0.2000000")
        self.assertEqual(rates["cached"], "0")

    def test_configured_profile_uses_default_sdk_session_without_credentials(self):
        fake_session = FakeSession(FakeClient())
        with patch("boto3.Session", return_value=fake_session) as factory:
            result = fetch_and_report(self.config, self.root / "profile", now=NOW)
        factory.assert_called_once_with(profile_name="existing")
        self.assertEqual(result["status"], "UNPRICED")

    def test_refuses_existing_symlink_and_unsafe_outputs_before_aws(self):
        existing = self.root / "existing"
        existing.mkdir()
        link = self.root / "link"
        link.symlink_to(existing, target_is_directory=True)
        session = FakeSession(FakeClient())
        for path in (existing, link, link / "nested", self.root / ".." / "unsafe"):
            with self.subTest(path=path), self.assertRaises((ValueError, FileExistsError)):
                lookup_pricing(self.config, path, session=session, now=NOW)
        self.assertEqual(session.calls, [])
        self.assertEqual(list(existing.iterdir()), [])

    def test_naive_clock_rejected_before_output_or_aws(self):
        session = FakeSession(FakeClient())
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            lookup_pricing(self.config, self.root / "naive", session=session,
                           now=datetime(2026, 11, 29))
        self.assertFalse((self.root / "naive").exists())
        self.assertEqual(session.calls, [])


if __name__ == "__main__":
    unittest.main()
