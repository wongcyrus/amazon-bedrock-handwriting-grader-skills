import json
import logging
import shutil
import unittest
import uuid
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

import yaml
from botocore.credentials import Credentials
from mcp.client.streamable_http import httpx2

from handwriting_grader.agentcore_search import (
    AgentCoreWebAnswer, _SigningAuth, parse_answer_result, validate_answer_config,
)


def answer_result(blocks=None):
    blocks = blocks if blocks is not None else [{
        "text": "A current fact [[1](https://docs.example.com/fact)]",
        "citations": [{"url": "https://docs.example.com/fact", "domain": "docs.example.com"}],
    }]
    return {"status": "success", "isError": False, "structuredContent": {"answer": blocks},
            "content": [{"text": "\n\n".join(block["text"] for block in blocks)}]}


class AgentCoreWebAnswerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[1] / (".agentcore-test-" + uuid.uuid4().hex)
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root)
        self.path = self.root / "private.yaml"
        self.config = {
            "amazon_bedrock": {"region": "us-east-1", "profile": "reviewed-profile"},
            "agentcore_web_answer": {
                "gateway_url": "https://example-gateway.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp",
                "region": "us-east-1", "tool_name": "managed___WebAnswer", "max_queries": 2,
            },
        }
        self.save()
        self.verifier = Mock(config_path=self.path.resolve(),
                             aws_options={"region_name": "us-east-1", "profile_name": "reviewed-profile"})
        self.verifier.verify_web_answer.return_value = {"request": 0.001}
        self.requests = []

    def save(self):
        self.path.write_text(yaml.safe_dump(self.config))

    def response(self, request):
        self.assertIn("AWS4-HMAC-SHA256", request.headers["authorization"])
        self.assertIn("/us-east-1/bedrock-agentcore/aws4_request", request.headers["authorization"])
        self.assertEqual(request.headers["x-amz-security-token"], "PRIVATE-TOKEN")
        if request.method != "POST":
            return httpx2.Response(405)
        body = json.loads(request.content)
        self.requests.append(body)
        if "id" not in body:
            return httpx2.Response(202)
        method = body["method"]
        if method == "server/discover":
            return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"],
                                            "error": {"code": -32601, "message": "Method not found"}})
        if method == "initialize":
            result = {"protocolVersion": "2025-03-26", "capabilities": {"tools": {}},
                      "serverInfo": {"name": "offline-managed-answer", "version": "1"}}
        elif method == "tools/list":
            result = {"tools": [{
                "name": "x_amz_bedrock_agentcore_search", "inputSchema": {"type": "object"},
            }, {
                "name": getattr(self, "listed_name", "managed___WebAnswer"),
                "inputSchema": getattr(self, "listed_schema", {
                    "type": "object", "required": ["query"],
                    "properties": {"query": {"type": "string"}, "filters": {"type": "object"},
                                   "userLocation": {"type": "object"}},
                }),
            }]}
        elif method == "tools/call":
            self.assertEqual(body["params"]["name"], "managed___WebAnswer")
            self.assertEqual(set(body["params"]["arguments"]), {"query"})
            if getattr(self, "transport_failure", False):
                raise httpx2.ReadError("Authorization: PRIVATE-ACCESS PRIVATE-TOKEN", request=request)
            result = getattr(self, "result", answer_result())
            result = {key: value for key, value in result.items() if key != "status"}
            result["content"] = [{"type": "text", **block} for block in result["content"]]
        else:
            self.fail(f"Unexpected MCP method: {method}")
        return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    @contextmanager
    def boundary(self):
        real_client = httpx2.AsyncClient
        session = Mock()
        session.get_credentials.return_value = Credentials("PRIVATE-ACCESS", "PRIVATE-SECRET", "PRIVATE-TOKEN")

        def client(**kwargs):
            return real_client(**kwargs, transport=httpx2.MockTransport(self.response))

        with patch("handwriting_grader.agentcore_search.boto3.Session", return_value=session) as factory, \
                patch("handwriting_grader.agentcore_search.httpx2.AsyncClient", side_effect=client), \
                patch("handwriting_grader.agentcore_search.get_active_tracker", return_value=None):
            yield factory

    def test_real_strands_mcp_list_call_sigv4_profile_and_budget(self):
        with self.boundary() as factory:
            with AgentCoreWebAnswer(self.path, pricing_verifier=self.verifier) as answer:
                self.assertEqual(answer.answer("public rubric question")["sources"][0]["url"],
                                 "https://docs.example.com/fact")
                answer.answer("x" * 30000)
                with self.assertRaisesRegex(ValueError, "exhausted"):
                    answer.answer("third question")
            factory.assert_called_once_with(region_name="us-east-1", profile_name="reviewed-profile")
        self.assertEqual([r["method"] for r in self.requests].count("tools/call"), 2)
        self.assertEqual(self.verifier.verify_web_answer.call_count, 3)
        call = next(r for r in self.requests if r["method"] == "tools/call")
        self.assertEqual(call["params"]["arguments"], {"query": "public rubric question"})

    def test_config_and_missing_price_fail_before_session(self):
        with patch("handwriting_grader.agentcore_search.boto3.Session") as factory:
            self.verifier.verify_web_answer.side_effect = ValueError("Missing reviewed price")
            with self.assertRaisesRegex(ValueError, "Missing reviewed price"):
                with AgentCoreWebAnswer(self.path, pricing_verifier=self.verifier):
                    pass
            factory.assert_not_called()
        for field, value in (("gateway_url", "https://example.com/mcp"),
                             ("gateway_url", self.config["agentcore_web_answer"]["gateway_url"] + "?x=1"),
                             ("gateway_url", self.config["agentcore_web_answer"]["gateway_url"].replace("/mcp", ":443/mcp")),
                             ("gateway_url", self.config["agentcore_web_answer"]["gateway_url"].replace("https://", "https://user@")),
                             ("region", "us-west-2"), ("max_queries", True),
                             ("tool_name", "other___WebSearch")):
            with self.subTest(field=field, value=value):
                original = self.config["agentcore_web_answer"][field]
                self.config["agentcore_web_answer"][field] = value
                self.save()
                with self.assertRaises(ValueError):
                    validate_answer_config(self.path)
                self.config["agentcore_web_answer"][field] = original
        self.config["agentcore_web_answer"]["maxResults"] = 5
        self.save()
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            validate_answer_config(self.path)

    def test_exact_tool_and_compatible_schema_required(self):
        for name, schema in (
            ("different___WebAnswer", None),
            ("managed___WebSearch", None),
            ("managed___WebAnswer", {"type": "object"}),
            ("managed___WebAnswer", {"type": "object", "required": ["query", "maxResults"],
                                    "properties": {"query": {"type": "string"}}}),
        ):
            self.listed_name = name
            if schema is not None:
                self.listed_schema = schema
            with self.boundary():
                with self.assertRaisesRegex(ValueError, "Cannot initialize"):
                    with AgentCoreWebAnswer(self.path, pricing_verifier=self.verifier):
                        pass
            self.assertFalse(any(r["method"] == "tools/call" for r in self.requests))

    def test_query_only_schema_and_concurrent_budget_are_supported(self):
        self.config["agentcore_web_answer"]["max_queries"] = 1
        self.save()
        self.listed_schema = {"type": "object", "required": ["query"],
                              "properties": {"query": {"type": "string"}}}
        with self.boundary():
            with AgentCoreWebAnswer(self.path, pricing_verifier=self.verifier) as answer:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    calls = [pool.submit(answer.answer, "question") for _ in range(2)]
                outcomes = []
                for call in calls:
                    try:
                        outcomes.append(call.result())
                    except ValueError as exc:
                        self.assertIn("exhausted", str(exc))
                self.assertEqual(len(outcomes), 1)
        self.assertEqual(sum(r["method"] == "tools/call" for r in self.requests), 1)

    def test_recheck_config_and_prices_before_each_query(self):
        with self.boundary():
            with AgentCoreWebAnswer(self.path, pricing_verifier=self.verifier) as answer:
                for query in ("", "x" * 30001, "unsafe\x00control"):
                    with self.assertRaises(ValueError):
                        answer.answer(query)
                self.verifier.verify_web_answer.side_effect = ValueError("Expired price")
                with self.assertRaisesRegex(ValueError, "Expired"):
                    answer.answer("valid")
                self.verifier.verify_web_answer.side_effect = None
                self.config["unrelated_private_setting"] = "changed"
                self.save()
                with self.assertRaisesRegex(ValueError, "configuration changed"):
                    answer.answer("valid")
            self.assertFalse(any(r["method"] == "tools/call" for r in self.requests))

    def test_tool_error_no_retry_private_exposure_or_known_cost(self):
        self.result = {"isError": True, "content": [{"text": "Authorization PRIVATE-TOKEN"}]}
        tracker = Mock()
        with self.boundary():
            with AgentCoreWebAnswer(self.path, pricing_verifier=self.verifier) as answer:
                with patch("handwriting_grader.agentcore_search.get_active_tracker", return_value=tracker):
                    with self.assertRaisesRegex(ValueError, "no automatic retry") as raised:
                        answer.answer("question")
                self.assertNotIn("PRIVATE", str(raised.exception))
        tracker.record_answer_call.assert_called_once()
        self.assertIsNone(tracker.record_answer_call.call_args.kwargs["cost_usd"])
        self.assertEqual(tracker.record_answer_call.call_args.kwargs["tool"], "managed___WebAnswer")
        self.assertEqual(sum(r["method"] == "tools/call" for r in self.requests), 1)

    def test_logs_do_not_expose_signing_headers(self):
        with self.boundary():
            with AgentCoreWebAnswer(self.path, pricing_verifier=self.verifier):
                with self.assertLogs("botocore.auth", level=logging.DEBUG) as captured:
                    logging.getLogger("botocore.auth").debug("Authorization: PRIVATE-ACCESS PRIVATE-TOKEN")
        self.assertNotIn("PRIVATE", "\n".join(captured.output))

    def test_transport_failure_is_not_replayed_exposed_or_reported_as_known_cost(self):
        self.transport_failure = True
        tracker = Mock()
        with self.boundary(), self.assertLogs("strands.tools.mcp", level=logging.ERROR) as captured:
            with AgentCoreWebAnswer(self.path, pricing_verifier=self.verifier) as answer:
                with patch("handwriting_grader.agentcore_search.get_active_tracker", return_value=tracker):
                    with self.assertRaisesRegex(ValueError, "no automatic retry") as raised:
                        answer.answer("question")
        self.assertNotIn("PRIVATE", str(raised.exception))
        self.assertNotIn("PRIVATE", "\n".join(captured.output))
        self.assertEqual(sum(r["method"] == "tools/call" for r in self.requests), 1)
        tracker.record_answer_call.assert_called_once()
        self.assertIsNone(tracker.record_answer_call.call_args.kwargs["cost_usd"])

    def test_all_blocks_local_markers_and_all_sources_preserved(self):
        raw = answer_result([
            {"text": "First [[1](https://example.com/first)]", "citations": [
                {"url": "https://example.com/first"}, {"url": "https://example.com/extra"}]},
            {"text": "Second [[1](https://example.com/second_(part))] "
                     "repeat [[1](https://example.com/second_(part))]", "citations": [
                {"url": "https://example.com/second_(part)"}]},
        ])
        parsed = parse_answer_result(raw)
        self.assertEqual(len(parsed["sources"]), 3)
        self.assertIn("Second", parsed["text"])
        self.assertTrue(parsed["evidence_complete"])
        raw["structuredContent"]["answer"][1]["text"] = "Bad [[1](https://example.com/first)]"
        with self.assertRaisesRegex(ValueError, "block-local"):
            parse_answer_result(raw)

    def test_malformed_unsafe_oversized_and_unreturned_citations_fail_closed(self):
        for text, citations in (
            ("Bad [[2](https://example.com/a)]", [{"url": "https://example.com/a"}]),
            ("Bad [[0](https://example.com/a)]", [{"url": "https://example.com/a"}]),
            ("Bad [[1](https://example.com/invented)]", [{"url": "https://example.com/a"}]),
            ("Bad [[oops]]", []),
            ("Unsafe source", [{"url": "javascript:alert(1)"}]),
            ("Unsafe source", [{"url": "https://user:pass@example.com/"}]),
            ("Unsafe source", [{"url": "http://127.0.0.1/a"}]),
            ("No source URL", [{}]),
            ("Invented https://example.com/invented", []),
            ("Invented HTTPS://example.com/invented", []),
            ("x" * 24001, []),
            ("Unsafe\x00text", []),
        ):
            with self.subTest(text=text[:50]):
                with self.assertRaises(ValueError):
                    parse_answer_result(answer_result([{"text": text, "citations": citations}]))
        for invalid in (
            {"status": "success", "structuredContent": {"answer": {}}},
            answer_result([{"text": "ok"}] * 101),
            answer_result([{"text": "ok", "citations": [{"url": "https://example.com/a"}] * 101}]),
            {"status": "success", "content": [{"text": "x" * 200001}]},
        ):
            with self.assertRaises(ValueError):
                parse_answer_result(invalid)

    def test_citation_poor_and_markdown_only_responses_are_not_claimed_verified(self):
        for raw in (answer_result([{"text": "Uncertain; no evidence."}]),
                    {"status": "success", "content": [{"text": "# Markdown, not JSON\nNo evidence."}]}):
            parsed = parse_answer_result(raw)
            self.assertFalse(parsed["citations_present"])
            self.assertFalse(parsed["evidence_complete"])
        mixed = parse_answer_result(answer_result([
            {"text": "Cited [[1](https://example.com/a)]", "citations": [{"url": "https://example.com/a"}]},
            {"text": "Uncited second block."},
        ]))
        self.assertTrue(mixed["citations_present"])
        self.assertFalse(mixed["evidence_complete"])

    def test_signing_refuses_other_url(self):
        options = validate_answer_config(self.path)
        auth = _SigningAuth(Mock(), options)
        with self.assertRaisesRegex(ValueError, "nonconfigured"):
            next(auth.auth_flow(httpx2.Request("POST", "https://evil.example.com/mcp", content=b"{}")))


if __name__ == "__main__":
    unittest.main()
