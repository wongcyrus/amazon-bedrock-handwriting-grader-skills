"""Offline tests exercising real Strands tool execution above stubbed boto3."""

import copy
import io
import json
import logging
import math
import shutil
import unittest
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import boto3
import yaml
from botocore.config import Config
from botocore.stub import Stubber

from handwriting_grader.bedrock_embeddings import (
    EMBEDDING_MODEL, BedrockEmbeddingClient, embedding_options, normalize_vector,
)
from handwriting_grader.pricing import PriceVerificationError
from handwriting_grader.score_editor import ScoreServer


ENDPOINT = "https://bedrock-runtime.us-east-1.amazonaws.com"


def settings(*, dimensions=256, maximum=1000, caching=False):
    return {
        "amazon_bedrock": {"region": "us-east-1", "profile": "reviewed-test-profile"},
        "models": {"embedding": EMBEDDING_MODEL},
        "embedding_options": {"dimensions": dimensions, "max_requests": maximum},
        "caching": {"enabled": caching},
        "pricing": {EMBEDDING_MODEL: {"input": 0.123}},
        "pricing_sources": {EMBEDDING_MODEL: {
            "model": EMBEDDING_MODEL, "verification": "manual",
            "verified_at": datetime.now(timezone.utc).isoformat(),
            "bedrock_endpoint": ENDPOINT, "region": "us-east-1",
            "currency": "USD", "unit": "USD per million tokens",
            "source": "https://aws.amazon.com/bedrock/pricing/",
            "deployment_type": "in-region",
        }},
    }


def response(dimensions=256, *, usage=True):
    payload = {"embedding": [3.0, 4.0] + [0.0] * (dimensions - 2)}
    if usage:
        payload["inputTextTokenCount"] = 7
    return payload


@contextmanager
def embedding_boundary(payloads):
    session = boto3.Session(aws_access_key_id="synthetic", aws_secret_access_key="synthetic",
                            region_name="us-east-1")
    runtime = session.client("bedrock-runtime", endpoint_url=ENDPOINT,
                             config=Config(retries={"total_max_attempts": 1}))
    requests = []
    runtime.meta.events.register(
        "before-parameter-build.bedrock-runtime.InvokeModel",
        lambda params, **kwargs: requests.append(copy.deepcopy(params)))
    fake_session = Mock()
    fake_session.client.return_value = runtime
    with Stubber(runtime) as stub:
        for payload in payloads:
            if isinstance(payload, Exception):
                stub.add_client_error("invoke_model", service_error_code="ThrottlingException",
                                      service_message="synthetic throttle", http_status_code=429)
            else:
                body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                stub.add_response("invoke_model", {"body": io.BytesIO(body), "contentType": "application/json"})
        with patch("boto3.Session", return_value=fake_session) as constructor:
            yield SimpleNamespace(requests=requests, session=fake_session, constructor=constructor)
        stub.assert_no_pending_responses()
    runtime.close()


class EmbeddingFixture(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / ("embedding-fixture-" + uuid.uuid4().hex)
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root)
        self.config_path = self.root / "models.yaml"
        self.write_config(settings())

    def write_config(self, value):
        self.config_path.write_text(yaml.safe_dump(value), encoding="utf-8")

    def client(self, **options):
        options.setdefault("dimensions", 256)
        return BedrockEmbeddingClient(ENDPOINT, pricing_config=self.config_path, **options)


class EmbeddingTests(EmbeddingFixture):
    def test_real_strands_tool_runtime_performs_single_invoke_and_accounts_input_only(self):
        from strands.tools.decorator import DecoratedFunctionTool

        calls = []
        original = DecoratedFunctionTool.stream

        async def observed(tool, tool_use, state, **kwargs):
            calls.append((tool, tool_use))
            async for event in original(tool, tool_use, state, **kwargs):
                yield event

        with embedding_boundary([response()]) as boundary, \
                patch.object(DecoratedFunctionTool, "stream", observed), \
                patch.object(DecoratedFunctionTool, "__call__", side_effect=AssertionError("direct call")), \
                patch("strands.Agent", side_effect=AssertionError("no LLM")), \
                patch("strands.models.BedrockModel", side_effect=AssertionError("not Converse")):
            with self.client() as client:
                result = client.embed_content(model=EMBEDDING_MODEL, contents=["a student answer"])
            self.assertEqual(len(calls), 1)
            self.assertEqual(len(boundary.requests), 1)
            self.assertEqual(calls[0][1]["input"], {"input_text": "a student answer"})
            request = boundary.requests[0]
            self.assertEqual(request["modelId"], EMBEDDING_MODEL)
            self.assertEqual(json.loads(request["body"]), {
                "inputText": "a student answer", "dimensions": 256, "normalize": True,
                "embeddingTypes": ["float"]})
            boundary.constructor.assert_called_once_with(
                region_name="us-east-1", profile_name="reviewed-test-profile")
            self.assertEqual(boundary.session.client.call_args.kwargs["config"].retries,
                             {"total_max_attempts": 1, "mode": "standard"})
            self.assertEqual(result.embeddings[0].values[:2], [0.6, 0.8])
            self.assertAlmostEqual(math.hypot(*result.embeddings[0].values), 1)
            usage = result.usage_metadata
            self.assertEqual((usage.prompt_token_count, usage.candidates_token_count, usage.total_token_count),
                             (7, 0, 7))
            self.assertTrue(all(check["kind"] == "embedding" for check in client._pricing_verifier.checks))

    def test_no_direct_fallback_when_runtime_does_not_execute(self):
        from strands.tools.decorator import DecoratedFunctionTool

        async def denied(*args, **kwargs):
            if False:
                yield {}

        with patch.object(DecoratedFunctionTool, "stream", denied), patch("boto3.Session") as session:
            with self.assertRaisesRegex(ValueError, "no retry or direct fallback"):
                self.client().embed_content(contents=["answer"])
            session.assert_not_called()

    def test_invalid_prices_stop_before_any_aws_construction(self):
        for row in ({}, {"input": -1}, {"input": float("nan")}, {"input": True}):
            value = settings()
            value["pricing"][EMBEDDING_MODEL] = row
            self.write_config(value)
            with self.subTest(row=row), patch("boto3.Session") as session:
                with self.assertRaises(PriceVerificationError):
                    self.client().embed_content(contents=["answer"])
                session.assert_not_called()
        client = self.client()
        with patch.object(client._pricing_verifier, "verify", return_value={"input": float("inf")}), \
                patch("boto3.Session") as session:
            with self.assertRaises(PriceVerificationError):
                client.embed_content(contents=["answer"])
            session.assert_not_called()

    def test_debug_sdk_logs_do_not_expose_answers(self):
        output = io.StringIO()
        handler = logging.StreamHandler(output)
        logger = logging.getLogger("botocore.endpoint")
        previous = logger.level
        logger.setLevel(logging.DEBUG)
        logger.addHandler(handler)
        try:
            with embedding_boundary([response()]) as boundary:
                runtime = boundary.session.client.return_value

                def construction(*args, **kwargs):
                    logger.debug("sensitive-student-answer")
                    return runtime

                boundary.session.client.side_effect = construction
                self.client().embed_content(contents=["sensitive-student-answer"])
        finally:
            logger.removeHandler(handler)
            logger.setLevel(previous)
        self.assertNotIn("sensitive-student-answer", output.getvalue())

    def test_input_limits_and_invalid_batches_fail_before_sdk_or_partial_calls(self):
        bad = ["", "  ", 42, "a" * 50001, "a" * 8193, "漢" * 2731, "\ud800"]
        with patch("boto3.Session") as session:
            for text in bad:
                with self.subTest(text=str(text)[:20]), self.assertRaises((ValueError, UnicodeError)):
                    self.client().embed_content(contents=["valid", text])
            for batch in ([], None, ("answer",)):
                with self.subTest(batch=batch), self.assertRaises(ValueError):
                    self.client().embed_content(contents=batch)
            session.assert_not_called()
        with embedding_boundary([response()]) as boundary:
            self.client().embed_content(contents=["a" * 8192])
            self.assertEqual(len(json.loads(boundary.requests[0]["body"])["inputText"]), 8192)

    def test_strict_json_vectors_and_usage_never_retry(self):
        invalid = [
            b'{"embedding":[NaN]}', b'{"embedding":[],"embedding":[]}', b'[]', b'not-json',
            {"embedding": [True] * 256}, {"embedding": [0.0] * 256},
            {"embedding": [1.0] * 255}, {"embedding": [float("inf")] * 256},
            {"embedding": [10 ** 400] * 256},
            b" " * (1024 * 1024 + 1),
            {**response(), "inputTextTokenCount": True},
            {**response(), "inputTextTokenCount": 8193},
            {**response(), "inputTextTokenCount": -1},
        ]
        for payload in invalid:
            with self.subTest(payload=str(payload)[:40]), embedding_boundary([payload]) as boundary:
                with self.assertRaises(ValueError):
                    self.client().embed_content(contents=["answer"])
                self.assertEqual(len(boundary.requests), 1)

    def test_missing_usage_remains_unknown_and_batch_usage_sums(self):
        with embedding_boundary([response(usage=False), response()]):
            result = self.client().embed_content(contents=["one", "two"])
            self.assertEqual(len(result.embeddings), 2)
            self.assertIsNone(result.usage_metadata)
        with embedding_boundary([response(), response()]):
            result = self.client().embed_content(contents=["one", "two"])
            self.assertEqual(result.usage_metadata.prompt_token_count, 14)

    def test_budget_counts_attempts_including_failure_and_refuses_oversized_batches(self):
        self.write_config(settings(maximum=1))
        client = self.client(max_requests=1)
        with patch("boto3.Session") as session:
            with self.assertRaisesRegex(ValueError, "budget"):
                client.embed_content(contents=["one", "two"])
            session.assert_not_called()
        with embedding_boundary([RuntimeError("throttled")]) as boundary:
            with self.assertRaises(Exception):
                client.embed_content(contents=["one"])
            with self.assertRaisesRegex(ValueError, "budget"):
                client.embed_content(contents=["one"])
            self.assertEqual(len(boundary.requests), 1)

    def test_pricing_is_rechecked_before_each_attempt_and_mid_run_mutation_stops(self):
        client = self.client()
        original = client._pricing_verifier.verify
        with embedding_boundary([response()]) as boundary, \
                patch.object(client._pricing_verifier, "verify", wraps=original) as verify:
            client.embed_content(contents=["one"])
            self.assertGreaterEqual(verify.call_count, 2)
            self.config_path.write_text(self.config_path.read_text() + "\n# changed\n")
            with self.assertRaisesRegex(ValueError, "configuration changed"):
                client.embed_content(contents=["two"])
            self.assertEqual(len(boundary.requests), 1)
        client.close()

    def test_config_mutation_during_session_construction_blocks_invoke(self):
        client = self.client()
        session = Mock()

        def mutate(**kwargs):
            self.config_path.write_text(self.config_path.read_text() + "\n# changed during credentials")
            return session

        with patch("boto3.Session", side_effect=mutate):
            with self.assertRaisesRegex(ValueError, "configuration changed"):
                client.embed_content(contents=["one"])
        session.client.return_value.invoke_model.assert_not_called()
        client.close()

    def test_configuration_options_exact_model_closed_client_and_dimensions(self):
        for maximum in (0, 1001, True, 1.5):
            with self.subTest(maximum=maximum), self.assertRaises(ValueError):
                self.client(max_requests=maximum)
        for dimensions in (128, True, 1024.0):
            with self.subTest(dimensions=dimensions), self.assertRaises(ValueError):
                self.client(dimensions=dimensions)
        with self.assertRaises(ValueError):
            embedding_options({"embedding_options": {"typo": 1}})
        with patch("boto3.Session") as session, self.assertRaisesRegex(ValueError, "options differ"):
            self.client(max_requests=1)
        session.assert_not_called()
        with patch("boto3.Session") as session:
            with self.assertRaises(ValueError):
                self.client().embed_content(model="amazon.titan-embed-text-v1", contents=["one"])
            client = self.client()
            client.close()
            with self.assertRaisesRegex(ValueError, "closed"):
                client.embed_content(contents=["one"])
            session.assert_not_called()
        for dimensions in (256, 512, 1024):
            self.write_config(settings(dimensions=dimensions))
            with self.subTest(dimensions=dimensions), embedding_boundary([response(dimensions)]):
                result = self.client(dimensions=dimensions).embed_content(contents=["one"])
                self.assertEqual(len(result.embeddings[0].values), dimensions)
        self.assertEqual(embedding_options({}), {"dimensions": 1024, "max_requests": 1000})
        value = settings()
        del value["embedding_options"]
        self.write_config(value)
        with embedding_boundary([response(1024)]) as boundary:
            with BedrockEmbeddingClient(ENDPOINT, pricing_config=self.config_path) as client:
                self.assertEqual(len(client.embed_content(contents=["one"]).embeddings[0].values), 1024)
            self.assertEqual(json.loads(boundary.requests[0]["body"])["dimensions"], 1024)


class ScoreEmbeddingTests(EmbeddingFixture):
    # Keep these tests independent of grading fixtures, source files and AWS credentials.
    def make_server(self, *, allow_ai=False, revision="review-r1"):
        config = {"exam": {}, "layout": {"pages_per_student": 1}}
        questions = [{"question_number": "Q1"}]
        roster = [{}, {}, {}]
        state = (self.root, revision, roster, questions, {0: {}, 1: {}, 2: {}}, {
            (0, "1"): {"answer": "one"}, (1, "1"): {"answer": "two"},
            (2, "1"): {"answer": "one"},
        })
        self.state = state
        with patch("handwriting_grader.score_editor.verify_grading_run",
                   return_value=(self.root, {}, {}, questions)), \
                patch("handwriting_grader.score_editor.approved_inputs", return_value=(None, None, None, {})), \
                patch("handwriting_grader.score_editor.present_roster", return_value=roster), \
                patch("handwriting_grader.score_editor.load_state", return_value=state), \
                patch("http.server.ThreadingHTTPServer.__init__", return_value=None):
            return ScoreServer(config, self.root, allow_ai=allow_ai, embedding_model_config=self.config_path)

    def test_offline_preview_and_consent_construction_make_no_aws_client(self):
        with patch("boto3.Session") as session, \
                patch("handwriting_grader.bedrock_embeddings.BedrockEmbeddingClient") as provider:
            for allow_ai in (False, True):
                server = self.make_server(allow_ai=allow_ai)
                self.assertEqual(server.embedding_model_name, EMBEDDING_MODEL)
                self.assertEqual(server.embedding_endpoint, ENDPOINT)
                self.assertEqual(server.embedding_options, {"dimensions": 256, "max_requests": 1000})
            provider.assert_not_called()
            session.assert_not_called()

    def test_only_unique_cache_misses_are_paid_and_sources_remain_immutable(self):
        self.write_config(settings(caching=True))
        server = self.make_server(allow_ai=True)
        immutable = self.root / "approval.json"
        immutable.write_text('{"approved":true}')
        before = immutable.read_bytes(), self.config_path.read_bytes()
        server.expected_revision = self.state[1]
        with patch("handwriting_grader.score_editor.load_state", return_value=self.state), \
                embedding_boundary([response(), response()]) as boundary:
            result = server.cluster_question(0)
            self.assertEqual(len(boundary.requests), 2)
            server.cluster_question(0)
            self.assertEqual(len(boundary.requests), 2)
            self.assertEqual(result["method"], "embedding")
        self.assertEqual(before, (immutable.read_bytes(), self.config_path.read_bytes()))
        cached = json.loads((self.root / ".embedding_cache.json").read_text())
        self.assertEqual(cached["binding"], server.embedding_binding)
        self.assertEqual(len(cached["embeddings"]), 2)
        server._bedrock_client.close()

    def test_pinned_verifier_and_client_budget_survive_repeated_access(self):
        from handwriting_grader.pricing import RunPricingVerifier

        self.write_config(settings(maximum=1))
        server = self.make_server(allow_ai=True)
        verifier = RunPricingVerifier(self.config_path)
        verifier.verify(ENDPOINT, EMBEDDING_MODEL, kind="embedding")
        server.embedding_pricing_verifier = verifier
        client, model = server.get_embedding_client()
        self.assertIs(client._pricing_verifier, verifier)
        self.assertIs(server.embedding_tracker.pricing_verifier, verifier)
        with embedding_boundary([response()]):
            client.embed_content(model=model, contents=["one"])
            again, _ = server.get_embedding_client()
            self.assertIs(again, client)
            with self.assertRaisesRegex(ValueError, "budget"):
                again.embed_content(contents=["two"])
        client.close()

    def test_shared_cache_is_loaded_only_from_matching_private_namespace(self):
        value = settings(caching=True)
        value["caching"].update(scope="shared", directory="private-shared")
        self.write_config(value)
        server = self.make_server()
        shared = server.shared_cache_path
        shared.parent.mkdir(parents=True)
        shared.write_text(json.dumps({
            "version": 2, "binding": server.embedding_binding,
            "embeddings": {"one": response()["embedding"]}}))
        self.assertIn("one", self.make_server().embedding_cache)
        self.config_path.write_text(self.config_path.read_text() + "\n# re-reviewed")
        changed = self.make_server()
        self.assertNotEqual(changed.shared_cache_path, shared)
        self.assertFalse(changed.embedding_cache)

    def test_cache_isolation_for_dimension_endpoint_model_and_exact_private_config(self):
        self.write_config(settings(caching=True))
        original = self.make_server()
        cache = {"version": 2, "binding": original.embedding_binding,
                 "embeddings": {"one": normalize_vector(response()["embedding"], 256)}}
        cache_path = self.root / ".embedding_cache.json"
        cache_path.write_text(json.dumps(cache))
        self.assertIn("one", self.make_server().embedding_cache)
        for key, value in (("dimensions", 512), ("endpoint", ENDPOINT.replace("us-east-1", "us-west-2")),
                           ("model", "other"), ("config_sha256", "unreviewed")):
            altered = copy.deepcopy(cache)
            altered["binding"][key] = value
            cache_path.write_text(json.dumps(altered))
            self.assertFalse(self.make_server().embedding_cache)
        cache_path.write_text(json.dumps(cache))
        self.config_path.write_text(self.config_path.read_text() + "\n# private config changed")
        self.assertFalse(self.make_server().embedding_cache)
        with self.assertRaisesRegex(ValueError, "configuration changed"):
            original.get_embedding_client()

    def test_invalid_cached_vectors_fail_before_aws_construction(self):
        self.write_config(settings(caching=True))
        server = self.make_server()
        (self.root / ".embedding_cache.json").write_text(json.dumps({
            "version": 2, "binding": server.embedding_binding, "embeddings": {"one": [0] * 256}}))
        with patch("boto3.Session") as session, self.assertRaisesRegex(ValueError, "nonzero"):
            self.make_server()
        session.assert_not_called()

    def test_revision_and_source_checks_precede_network_and_change_during_inference_prevents_cache(self):
        self.write_config(settings(caching=True))
        server = self.make_server(allow_ai=True)
        server.expected_revision = "stale"
        with patch("handwriting_grader.score_editor.load_state", return_value=self.state), \
                patch("boto3.Session") as session:
            with self.assertRaisesRegex(ValueError, "after the embedding preview"):
                server.cluster_question(0)
            session.assert_not_called()
        server.expected_revision = self.state[1]
        changed = list(self.state)
        changed[1] = "changed"
        with patch("handwriting_grader.score_editor.load_state", side_effect=[self.state, tuple(changed)]), \
                embedding_boundary([response(), response()]):
            with self.assertRaisesRegex(ValueError, "during embedding inference"):
                server.cluster_question(0)
        self.assertFalse((self.root / ".embedding_cache.json").exists())
        self.assertFalse(server.embedding_cache)
        server._bedrock_client.close()
        server = self.make_server(allow_ai=True)
        with patch("handwriting_grader.score_editor.load_state", side_effect=ValueError("source changed")), \
                patch("boto3.Session") as session:
            with self.assertRaisesRegex(ValueError, "source changed"):
                server.cluster_question(0)
            session.assert_not_called()

    def test_saved_clusters_need_config_binding_and_current_answers(self):
        server = self.make_server()
        with patch("handwriting_grader.score_editor.load_state", return_value=self.state):
            baseline = server.cluster_question(0)
            saved = {**baseline, "method": "embedding", "binding": server.embedding_binding}
            server.precomputed_clusters = {"Q1": saved}
            self.assertEqual(server.cluster_question(0), saved)
            saved["answer_hash"] = "stale"
            self.assertNotEqual(server.cluster_question(0)["method"], "embedding")
            saved["answer_hash"] = baseline["answer_hash"]
            saved["binding"] = {"untrusted": True}
            self.assertNotEqual(server.cluster_question(0)["method"], "embedding")


if __name__ == "__main__":
    unittest.main()
