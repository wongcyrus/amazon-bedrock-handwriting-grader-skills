"""Offline provider-boundary tests: real Strands tools, synthetic AWS responses."""

import base64
import copy
import io
import json
import logging
import shutil
import struct
import unittest
import uuid
import zlib
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import boto3
import yaml
from botocore.config import Config
from botocore.stub import Stubber

from bedrock_test_support import image_bytes, manual_test_prices
from handwriting_grader.bedrock_images import (
    IMAGE_ENDPOINT, IMAGE_END_OF_LIFE, IMAGE_MODEL, BedrockImageClient,
    decode_image_response, image_options, validate_png,
)
from handwriting_grader.pricing import PriceVerificationError
from handwriting_grader.telemetry import TelemetryTracker


def settings(maximum=100):
    return manual_test_prices({
        "amazon_bedrock": {"region": "us-west-2", "profile": "reviewed-image-profile"},
        "models": {"analytics_image": IMAGE_MODEL},
        "image_options": {"max_requests": maximum},
    }, endpoint=IMAGE_ENDPOINT)


def response(data=None):
    return {"images": [base64.b64encode(data or image_bytes((960, 640))).decode()],
            "finish_reasons": [None], "seeds": [123]}


@contextmanager
def image_boundary(payloads):
    session = boto3.Session(aws_access_key_id="synthetic", aws_secret_access_key="synthetic",
                            region_name="us-west-2")
    runtime = session.client("bedrock-runtime", endpoint_url=IMAGE_ENDPOINT,
                             config=Config(retries={"total_max_attempts": 1}))
    requests = []
    runtime.meta.events.register("before-parameter-build.bedrock-runtime.InvokeModel",
                                lambda params, **kwargs: requests.append(copy.deepcopy(params)))
    fake_session = Mock()
    fake_session.client.return_value = runtime
    with Stubber(runtime) as stub:
        for payload in payloads:
            if isinstance(payload, Exception):
                stub.add_client_error("invoke_model", service_error_code="ThrottlingException",
                                      service_message="synthetic failure", http_status_code=429)
            else:
                body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                stub.add_response("invoke_model", {"body": io.BytesIO(body), "contentType": "application/json"})
        with patch("boto3.Session", return_value=fake_session) as constructor:
            yield SimpleNamespace(requests=requests, session=fake_session, constructor=constructor)
        stub.assert_no_pending_responses()
    runtime.close()


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / ("image-fixture-" + uuid.uuid4().hex)
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root)
        self.config = self.root / "image-models.yaml"
        self.write_config(settings())

    def write_config(self, value):
        self.config.write_text(yaml.safe_dump(value), encoding="utf-8")

    def client(self, **kwargs):
        return BedrockImageClient(IMAGE_ENDPOINT, pricing_config=self.config, **kwargs)

    def test_real_tool_runtime_exact_provider_and_priced_success(self):
        from strands.tools.decorator import DecoratedFunctionTool

        calls = []
        original = DecoratedFunctionTool.stream

        async def observed(tool, tool_use, state, **kwargs):
            calls.append(tool_use)
            async for event in original(tool, tool_use, state, **kwargs):
                yield event

        tracker = TelemetryTracker(config_path=self.config)
        with image_boundary([response()]) as boundary, \
                patch.object(DecoratedFunctionTool, "stream", observed), \
                patch.object(DecoratedFunctionTool, "__call__", side_effect=AssertionError("direct call")), \
                patch("strands.Agent", side_effect=AssertionError("no LLM")), \
                patch("strands.models.BedrockModel", side_effect=AssertionError("not Converse")), \
                patch("handwriting_grader.telemetry.get_active_tracker", return_value=tracker):
            with self.client() as client:
                data = client.generate_image(model=IMAGE_MODEL, prompt="Aggregate scores only")
            self.assertEqual(validate_png(data), image_bytes((960, 640)))
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]["input"], {"input_prompt": "Aggregate scores only"})
            self.assertEqual(len(boundary.requests), 1)
            request = boundary.requests[0]
            self.assertEqual(request["modelId"], IMAGE_MODEL)
            self.assertEqual(json.loads(request["body"]), {
                "prompt": "Aggregate scores only", "aspect_ratio": "3:2", "output_format": "png"})
            boundary.constructor.assert_called_once_with(region_name="us-west-2", profile_name="reviewed-image-profile")
            options = boundary.session.client.call_args.kwargs
            self.assertEqual(options["endpoint_url"], IMAGE_ENDPOINT)
            self.assertEqual(options["config"].retries, {"total_max_attempts": 1, "mode": "standard"})
            self.assertEqual(options["config"].connect_timeout, 10)
            self.assertEqual(len(tracker.traces), 1)
            self.assertTrue(tracker.traces[0].cost_known)
            self.assertEqual(tracker.traces[0].cost_usd, 0.123)
            self.assertTrue(all(check["kind"] == "image" for check in client._pricing_verifier.checks))

    def test_no_direct_fallback_when_strands_does_not_execute(self):
        from strands.tools.decorator import DecoratedFunctionTool

        async def denied(*args, **kwargs):
            if False:
                yield {}

        with patch.object(DecoratedFunctionTool, "stream", denied), patch("boto3.Session") as session:
            with self.assertRaisesRegex(ValueError, "no retry or direct fallback"):
                self.client().generate_image(prompt="Aggregate chart")
            session.assert_not_called()

    def test_exact_model_region_stage_and_private_options_required_before_sdk(self):
        with patch("boto3.Session") as session:
            for endpoint in ("https://bedrock-runtime.us-east-1.amazonaws.com", IMAGE_ENDPOINT + "/custom"):
                with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                    BedrockImageClient(endpoint, pricing_config=self.config)
            for key, value in (("models", {"grading": IMAGE_MODEL}),
                               ("models", {"analytics_image": "amazon.titan-image-generator-v2:0"}),
                               ("image_options", {"max_requests": 2})):
                config = settings()
                config[key] = value
                self.write_config(config)
                with self.subTest(value=value), self.assertRaises(ValueError):
                    self.client()
            self.write_config(settings())
            for model in ("amazon.titan-image-generator-v2:0", "stability.stable-image-core-v1:0", None):
                with self.subTest(model=model), self.assertRaises(ValueError):
                    self.client().generate_image(model=model, prompt="chart")
            session.assert_not_called()

    def test_invalid_prices_and_evidence_reject_before_sdk(self):
        for row in ({}, {"image": -1}, {"image": True}, {"image": float("inf")}, {"input": 1}):
            config = settings()
            config["pricing"][IMAGE_MODEL] = row
            self.write_config(config)
            with self.subTest(row=row), patch("boto3.Session") as session:
                with self.assertRaises(PriceVerificationError):
                    self.client().generate_image(prompt="chart")
                session.assert_not_called()
        config = settings()
        config["pricing_sources"][IMAGE_MODEL]["size"] = "1:1"
        self.write_config(config)
        with patch("boto3.Session") as session, self.assertRaises(PriceVerificationError):
            self.client().generate_image(prompt="chart")
        session.assert_not_called()
        self.write_config(settings())
        client = self.client()
        with patch.object(client._pricing_verifier, "verify", return_value={"image": float("nan")}), \
                patch("boto3.Session") as session, self.assertRaises(PriceVerificationError):
            client.generate_image(prompt="chart")
        session.assert_not_called()

    def test_config_immutable_and_closed_client_reject_before_sdk(self):
        client = self.client()
        self.config.write_text(self.config.read_text() + "\n# changed\n")
        with patch("boto3.Session") as session, self.assertRaisesRegex(ValueError, "changed"):
            client.generate_image(prompt="chart")
        session.assert_not_called()
        self.write_config(settings())
        client = self.client()
        client.close()
        with patch("boto3.Session") as session, self.assertRaisesRegex(ValueError, "closed"):
            client.generate_image(prompt="chart")
        session.assert_not_called()

    def test_scheduled_end_of_life_disables_inference_without_fallback(self):
        client = self.client()
        with patch("handwriting_grader.bedrock_images.datetime") as clock, patch("boto3.Session") as session:
            clock.now.return_value = IMAGE_END_OF_LIFE - timedelta(microseconds=1)
            self.assertEqual(client.preflight(), {"image": 0.123})
            for moment in (IMAGE_END_OF_LIFE, IMAGE_END_OF_LIFE + timedelta(days=1)):
                clock.now.return_value = moment
                with self.subTest(moment=moment), self.assertRaisesRegex(ValueError, "end of life"):
                    client.generate_image(prompt="Aggregate chart")
            session.assert_not_called()
        client.close()

    def test_prompt_and_budget_bounds(self):
        with patch("boto3.Session") as session:
            for prompt in ("", " ", "x" * 10001, 123, None, "\ud800"):
                with self.subTest(prompt=str(prompt)[:20]), self.assertRaises((ValueError, UnicodeError)):
                    self.client().generate_image(prompt=prompt)
            for maximum in (0, 101, True, 1.5, None):
                with self.subTest(maximum=maximum), self.assertRaises(ValueError):
                    image_options({"image_options": {"max_requests": maximum}})
            session.assert_not_called()
        self.write_config(settings(1))
        with image_boundary([response()]) as boundary:
            client = self.client(max_requests=1)
            client.generate_image(prompt="x" * 10000)
            with self.assertRaisesRegex(ValueError, "budget"):
                client.generate_image(prompt="chart")
            self.assertEqual(len(boundary.requests), 1)
            client.close()

    def test_failed_attempt_is_not_retried_is_unpriced_and_consumes_budget(self):
        self.write_config(settings(1))
        tracker = TelemetryTracker(config_path=self.config)
        for payload in (RuntimeError("throttle"), {**response(), "finish_reasons": ["Filter reason: prompt"]}):
            with self.subTest(payload=type(payload)), image_boundary([payload]) as boundary, \
                    patch("handwriting_grader.telemetry.get_active_tracker", return_value=tracker):
                with self.client(max_requests=1) as client:
                    with self.assertRaises(Exception):
                        client.generate_image(prompt="chart")
                    with self.assertRaisesRegex(ValueError, "budget"):
                        client.generate_image(prompt="chart")
                self.assertEqual(len(boundary.requests), 1)
        self.assertEqual(len(tracker.traces), 2)
        self.assertTrue(all(not trace.cost_known for trace in tracker.traces))

    def test_malformed_filtered_oversized_and_nonfinite_provider_responses(self):
        valid = response()
        invalid = [
            [], {}, {**valid, "images": []}, {**valid, "images": valid["images"] * 2},
            {**valid, "images": ["not-base64!"]}, {**valid, "seeds": [float("inf")]},
            {**valid, "finish_reasons": [None, None]}, {**valid, "extra": 1},
            {**valid, "images": ["a" * (14 * 1024 * 1024)]},
            b'{"images":[],"images":[],"seeds":[1],"finish_reasons":[null]}',
            b" " * (14 * 1024 * 1024 + 1),
        ]
        for payload in invalid:
            with self.subTest(kind=type(payload)), self.assertRaises((ValueError, TypeError)):
                decode_image_response(payload if isinstance(payload, bytes) else json.dumps(payload).encode())
        with image_boundary([{**valid, "images": ["bad"]}]) as boundary:
            with self.assertRaises(ValueError):
                self.client().generate_image(prompt="chart")
            self.assertEqual(len(boundary.requests), 1)

    def test_png_validation_rejects_wrong_format_size_corruption_animation_and_metadata(self):
        png = image_bytes((960, 640))

        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

        invalid = [image_bytes((960, 640), "JPEG"), image_bytes((639, 640)), image_bytes((1537, 640)),
                   png[:-1], png + b"trailing", png[:45] + b"corrupt" + png[52:],
                   png[:33] + chunk(b"acTL", struct.pack(">II", 1, 0)) + png[33:],
                   png[:33] + chunk(b"zTXt", b"key\x00\x00" + zlib.compress(b"x" * 1000)) + png[33:]]
        for data in invalid:
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                validate_png(data)
        self.assertEqual(validate_png(png), png)

    def test_source_callback_rejects_immediately_before_paid_request(self):
        with image_boundary([]) as boundary:
            client = self.client(before_request=Mock(side_effect=ValueError("source changed")))
            with self.assertRaisesRegex(ValueError, "source changed"):
                client.generate_image(prompt="chart")
            self.assertEqual(boundary.requests, [])
            client.close()

    def test_configuration_mutation_during_client_construction_prevents_invoke(self):
        with image_boundary([]) as boundary:
            runtime = boundary.session.client.return_value

            def construction(*args, **kwargs):
                self.config.write_text(self.config.read_text() + "\n# changed during construction\n")
                return runtime

            boundary.session.client.side_effect = construction
            with self.client() as client, self.assertRaisesRegex(ValueError, "changed"):
                client.generate_image(prompt="chart")
            self.assertEqual(boundary.requests, [])

    def test_sdk_debug_logging_does_not_expose_prompt(self):
        output = io.StringIO()
        handler = logging.StreamHandler(output)
        logger = logging.getLogger("botocore.endpoint")
        previous = logger.level
        logger.setLevel(logging.DEBUG)
        logger.addHandler(handler)
        try:
            with image_boundary([response()]) as boundary:
                runtime = boundary.session.client.return_value

                def construction(*args, **kwargs):
                    logger.debug("private-image-prompt")
                    return runtime

                boundary.session.client.side_effect = construction
                with self.client() as client:
                    client.generate_image(prompt="private-image-prompt")
        finally:
            logger.removeHandler(handler)
            logger.setLevel(previous)
        self.assertNotIn("private-image-prompt", output.getvalue())
