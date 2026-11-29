"""Real Strands model invocation with botocore stubbed below the model."""

import asyncio
import io
import json
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import yaml
from pydantic import BaseModel, Field, ValidationError

from handwriting_grader.bedrock_ai import (
    BedrockClient, BedrockIncompleteResponse, GenerationConfig, ImagePart,
    load_target, normalize_usage, validate_endpoint,
)
from handwriting_grader.pricing import PriceVerificationError
from tests.bedrock_test_support import (
    ENDPOINT, MODEL, converse_response, image_bytes, kimi_profile_response,
    kimi_profile_test_prices, manual_test_prices, sdk_boundary,
)
from handwriting_grader.profiles import KIMI_PROFILE


class Answer(BaseModel):
    answer: str


class TestBedrockTransport(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.directory.cleanup)
        self.config = Path(self.directory.name) / "prices.yaml"
        self.config.write_text(yaml.safe_dump(manual_test_prices()), encoding="utf-8")

    def client(self):
        return BedrockClient(ENDPOINT, pricing_config=self.config)

    def test_native_structured_vision_uses_real_strands_and_single_converse(self):
        from strands.models import BedrockModel

        calls = []
        original = BedrockModel.stream

        async def observed(model, messages, *args, **kwargs):
            calls.append(model)
            async for event in original(model, messages, *args, **kwargs):
                yield event

        image = image_bytes()
        with sdk_boundary([converse_response()]) as boundary, \
                patch.object(BedrockModel, "stream", observed):
            with self.client() as client:
                result = client.generate_content(
                    model=MODEL, contents=["Read", ImagePart(image, "image/png")],
                    config=GenerationConfig(max_output_tokens=128, response_schema=Answer),
                )
            request = boundary.requests[0]
            self.assertEqual(len(calls), 1)
            self.assertIsInstance(calls[0], BedrockModel)
            self.assertEqual(request["modelId"], MODEL)
            self.assertEqual(request["messages"][0]["content"][1],
                             {"image": {"format": "png", "source": {"bytes": image}}})
            self.assertEqual(request["inferenceConfig"], {"maxTokens": 128})
            self.assertNotIn("toolConfig", request)
            schema = json.loads(request["outputConfig"]["textFormat"]["structure"]["jsonSchema"]["schema"])
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(schema["required"], ["answer"])
            config = boundary.session.client.call_args.kwargs["config"]
            self.assertEqual(config.retries["total_max_attempts"], 1)
            self.assertIn("strands-agents", config.user_agent_extra)
            self.assertEqual(result.parsed.answer, "ok")
            self.assertEqual(result.usage_metadata.prompt_token_count, 12)
            self.assertEqual(len(client._pricing_verifier.checks), 2)

    def test_calls_are_stateless_without_stdout_or_agent_telemetry(self):
        with sdk_boundary([converse_response(), converse_response()]) as boundary, \
                patch("builtins.print") as output:
            with self.client() as client:
                client.generate_content(model=MODEL, contents="student-one")
                client.generate_content(model=MODEL, contents="student-two")
            self.assertEqual(len(boundary.requests), 2)
            self.assertEqual(boundary.requests[1]["messages"],
                             [{"role": "user", "content": [{"text": "student-two"}]}])
            self.assertEqual(boundary.constructor.call_count, 2)
            output.assert_not_called()

    def test_kimi31_real_strands_is_image_first_stateless_and_accounts_for_implicit_cache(self):
        self.config.write_text(yaml.safe_dump(kimi_profile_test_prices()), encoding="utf-8")
        response = converse_response()
        response["usage"].update(totalTokens=23, cacheReadInputTokens=5, cacheWriteInputTokens=2)
        control = Mock()
        control.get_inference_profile.return_value = kimi_profile_response()
        image = image_bytes()
        with sdk_boundary([response, response]) as boundary:
            boundary.session.client.side_effect = (
                lambda service_name, **kwargs: control if service_name == "bedrock" else boundary.runtime)
            with self.client() as client:
                for prompt in ("first", "second"):
                    result = client.generate_content(
                        model=KIMI_PROFILE, contents=[prompt, ImagePart(image, "image/png")],
                        config=GenerationConfig(response_schema=Answer, max_output_tokens=128),
                    )
            self.assertEqual(len(boundary.requests), 2)
            self.assertEqual(control.get_inference_profile.call_count, 2)
            control.get_inference_profile.assert_called_with(inferenceProfileIdentifier=KIMI_PROFILE)
            self.assertEqual(control.close.call_count, 2)
            for request, prompt in zip(boundary.requests, ("first", "second")):
                self.assertEqual(request["modelId"], KIMI_PROFILE)
                self.assertEqual(request["messages"], [{"role": "user", "content": [
                    {"image": {"format": "png", "source": {"bytes": image}}}, {"text": prompt},
                ]}])
                self.assertEqual(request["inferenceConfig"], {"maxTokens": 128})
                self.assertIn("outputConfig", request)
                self.assertNotIn("toolConfig", request)
                self.assertNotIn("additionalModelRequestFields", request)
            self.assertEqual(result.parsed.answer, "ok")
            usage = result.usage_metadata
            self.assertEqual((usage.prompt_token_count, usage.cached_content_token_count,
                              usage.cache_write_token_count, usage.cache_write_ttl), (19, 5, 2, "30m"))
            from handwriting_grader.telemetry import TelemetryTracker
            tracker = TelemetryTracker()
            tracker.rates_table = {KIMI_PROFILE: client._pricing_verifier.checks[-1]["rates"]}
            trace = tracker.record_call("suggest_regions", "page", KIMI_PROFILE, usage, 1)
            self.assertTrue(trace.cost_known)
            self.assertAlmostEqual(trace.cost_usd, 0.0000615)

    def test_kimi31_changed_live_profile_blocks_before_strands_without_fallback(self):
        self.config.write_text(yaml.safe_dump(kimi_profile_test_prices()), encoding="utf-8")
        changed = kimi_profile_response()
        changed["models"][0]["modelArn"] = changed["models"][0]["modelArn"].replace("us-east-1", "eu-west-1")
        duplicate = kimi_profile_response()
        duplicate["models"][1] = duplicate["models"][0]
        for response in ({}, {**kimi_profile_response(), "status": "INACTIVE"},
                         {**kimi_profile_response(), "inferenceProfileId": "global.moonshotai.kimi-k3.1"},
                         changed, duplicate):
            control = Mock()
            control.get_inference_profile.return_value = response
            with self.subTest(response=response), sdk_boundary([]) as boundary, \
                    patch("strands.models.BedrockModel") as provider:
                boundary.session.client.return_value = control
                with self.assertRaisesRegex(ValueError, "Live Kimi K3.1"):
                    self.client().generate_content(model=KIMI_PROFILE, contents="read")
                provider.assert_not_called()
                self.assertEqual(boundary.requests, [])
                control.close.assert_called_once()

    def test_kimi31_explicit_temperature_is_rejected_before_any_aws_request(self):
        with patch("boto3.Session") as session, patch("strands.models.BedrockModel") as provider:
            with self.assertRaisesRegex(ValueError, "does not support temperature"):
                self.client().generate_content(
                    model=KIMI_PROFILE, contents="read", config=GenerationConfig(temperature=0))
            session.assert_not_called()
            provider.assert_not_called()

    def test_kimi31_missing_cache_usage_is_unknown_and_invalid_json_is_not_repaired(self):
        self.config.write_text(yaml.safe_dump(kimi_profile_test_prices()), encoding="utf-8")
        control = Mock()
        control.get_inference_profile.return_value = kimi_profile_response()
        for missing in ("cacheReadInputTokens", "cacheWriteInputTokens"):
            response = converse_response()
            response["usage"].update(cacheReadInputTokens=0, cacheWriteInputTokens=0)
            response["usage"].pop(missing)
            with self.subTest(missing=missing), sdk_boundary([response]) as boundary:
                boundary.session.client.side_effect = (
                    lambda service_name, **kwargs: control if service_name == "bedrock" else boundary.runtime)
                result = self.client().generate_content(model=KIMI_PROFILE, contents="read")
                self.assertIsNone(result.usage_metadata)
                self.assertEqual(len(boundary.requests), 1)
        with sdk_boundary([converse_response("not json")]) as boundary:
            boundary.session.client.side_effect = (
                lambda service_name, **kwargs: control if service_name == "bedrock" else boundary.runtime)
            with self.assertRaises(ValueError):
                self.client().generate_content(
                    model=KIMI_PROFILE, contents="read", config=GenerationConfig(response_schema=Answer))
            self.assertEqual(len(boundary.requests), 1)

    def test_explicitly_disabled_prompt_cache_needs_no_cache_price_or_cache_points(self):
        from strands.models import BedrockModel

        config = manual_test_prices()
        config["pricing"][MODEL].pop("cached")
        config["pricing_sources"][MODEL]["prompt_caching"] = "disabled"
        self.config.write_text(yaml.safe_dump(config), encoding="utf-8")
        original = BedrockModel.stream
        options = []

        async def observed(model, messages, *args, **kwargs):
            options.append(model.config)
            async for event in original(model, messages, *args, **kwargs):
                yield event

        with sdk_boundary([converse_response()]) as boundary, \
                patch.object(BedrockModel, "stream", observed):
            result = self.client().generate_content(model=MODEL, contents="read")
        self.assertEqual(result.text, '{"answer":"ok"}')
        self.assertEqual(len(boundary.requests), 1)
        self.assertNotIn("cachePoint", json.dumps(boundary.requests[0]))
        for key in ("cache_config", "cache_prompt", "cache_tools"):
            self.assertIsNone(options[0][key])

    def test_debug_sdk_logging_does_not_export_student_prompts_or_answers(self):
        output = io.StringIO()
        handler = logging.StreamHandler(output)
        loggers = [logging.getLogger(name) for name in
                   ("strands.models.bedrock", "botocore.endpoint", "botocore.parsers")]
        previous = [logger.level for logger in loggers]
        for logger in loggers:
            logger.setLevel(logging.DEBUG)
            logger.addHandler(handler)
        try:
            with sdk_boundary([converse_response("sensitive-student-answer")]):
                self.client().generate_content(model=MODEL, contents="sensitive-student-prompt")
        finally:
            for logger, level in zip(loggers, previous):
                logger.removeHandler(handler)
                logger.setLevel(level)
        self.assertNotIn("sensitive-student", output.getvalue())

    def test_qwen_uses_single_schema_prompt_without_native_or_tool_fallback(self):
        model = "qwen.qwen3-vl-235b-a22b"
        self.config.write_text(yaml.safe_dump(manual_test_prices({
            "amazon_bedrock": {"region": "us-east-1"}, "models": {"grading": model},
        })), encoding="utf-8")
        with sdk_boundary([converse_response()]) as boundary:
            result = self.client().generate_content(
                model=model, contents=["read", ImagePart(image_bytes(), "image/png")],
                config=GenerationConfig(response_schema=Answer),
            )
            request = boundary.requests[0]
            self.assertNotIn("outputConfig", request)
            self.assertNotIn("toolConfig", request)
            self.assertIn('"answer"', request["messages"][0]["content"][-1]["text"])
            self.assertEqual(result.parsed.answer, "ok")

    def test_incomplete_filter_refusal_and_tool_response_are_rejected(self):
        for stop in ("max_tokens", "stop_sequence", "content_filtered", "guardrail_intervened",
                     "malformed_model_output", "model_context_window_exceeded", "tool_use"):
            with self.subTest(stop=stop), sdk_boundary([converse_response(stop=stop)]):
                with self.assertRaises(BedrockIncompleteResponse) as error:
                    self.client().generate_content(model=MODEL, contents="read")
                expected = stop if stop in ("content_filtered", "guardrail_intervened") else "incomplete"
                self.assertEqual(error.exception.status, expected)

    def test_invalid_json_and_wrong_schema_never_trigger_repair(self):
        for text in ("not json", '{"answer":3}', '{"refusal":"cannot comply"}'):
            with self.subTest(text=text), sdk_boundary([converse_response(text)]) as boundary:
                with self.assertRaises((ValueError, ValidationError)):
                    self.client().generate_content(model=MODEL, contents="read",
                                                   config=GenerationConfig(response_schema=Answer))
                self.assertEqual(len(boundary.requests), 1)

    def test_native_schema_rejection_does_not_retry_with_tools(self):
        with sdk_boundary([("ValidationException", "Model does not support outputConfig")]) as boundary:
            with self.assertRaises(Exception):
                self.client().generate_content(model=MODEL, contents="read",
                                               config=GenerationConfig(response_schema=Answer))
            self.assertEqual(len(boundary.requests), 1)

    def test_missing_usage_remains_unpriced(self):
        with sdk_boundary([converse_response(usage=False)]):
            result = self.client().generate_content(model=MODEL, contents="read")
        self.assertIsNone(result.usage_metadata)

    def test_usage_includes_cache_reads_in_total_prompt_without_inventing_reasoning(self):
        usage = normalize_usage({"inputTokens": 12, "outputTokens": 4, "totalTokens": 23,
                                 "cacheReadInputTokens": 5, "cacheWriteInputTokens": 2})
        self.assertEqual((usage.prompt_token_count, usage.total_token_count), (19, 23))
        self.assertEqual((usage.cached_content_token_count, usage.cache_write_token_count), (5, 2))
        self.assertEqual(usage.thoughts_token_count, 0)
        included = normalize_usage({"inputTokens": 19, "outputTokens": 4, "totalTokens": 23,
                                    "cacheReadInputTokens": 5, "cacheWriteInputTokens": 2})
        self.assertEqual(included, usage)
        self.assertIsNone(normalize_usage({}))
        self.assertIsNone(normalize_usage({"inputTokens": True, "outputTokens": 4}))
        self.assertIsNone(normalize_usage({"inputTokens": 12, "outputTokens": 4, "totalTokens": 100}))

    def test_native_constraints_are_validated_locally_after_strands_response(self):
        class ConstrainedAnswer(BaseModel):
            score: int = Field(ge=0, le=2)

        with sdk_boundary([converse_response('{"score":3}')]) as boundary:
            with self.assertRaises(ValidationError):
                self.client().generate_content(model=MODEL, contents="read",
                                               config=GenerationConfig(response_schema=ConstrainedAnswer))
            schema = json.loads(boundary.requests[0]["outputConfig"]["textFormat"]["structure"]["jsonSchema"]["schema"])
            self.assertNotIn("minimum", schema["properties"]["score"])
            self.assertIn("Locally validated constraints", schema["properties"]["score"]["description"])

    def test_native_unrepresentable_schemas_fail_before_provider_construction(self):
        class DictionaryAnswer(BaseModel):
            scores: dict[str, int]

        class TupleAnswer(BaseModel):
            pair: tuple[int, str]

        with patch("strands.models.BedrockModel") as provider:
            for schema in (DictionaryAnswer, TupleAnswer):
                with self.subTest(schema=schema), self.assertRaisesRegex(ValueError, "dictionary or tuple"):
                    self.client().generate_content(model=MODEL, contents="read",
                                                   config=GenerationConfig(response_schema=schema))
            provider.assert_not_called()

    def test_missing_prices_block_before_strands_or_aws_construction(self):
        self.config.write_text(yaml.safe_dump({
            "amazon_bedrock": {"region": "us-east-1"}, "models": {"grading": MODEL},
        }), encoding="utf-8")
        with patch("strands.models.BedrockModel") as model, patch("boto3.Session") as session:
            with self.assertRaises(PriceVerificationError):
                self.client().generate_content(model=MODEL, contents="read")
            model.assert_not_called()
            session.assert_not_called()

    def test_glm_and_invalid_image_payloads_fail_before_provider_construction(self):
        image = image_bytes()
        cases = [
            ("zai.glm-5", ["read", ImagePart(image, "image/png")]),
            (MODEL, [ImagePart(b"x" * 3_000_001, "image/png")]),
            (MODEL, [ImagePart(image, "image/jpeg")]),
            (MODEL, [ImagePart(b"not an image", "image/png")]),
            (MODEL, [ImagePart(image, "image/png")] * 21),
            (MODEL, [ImagePart(image_bytes((8001, 1)), "image/png")]),
        ]
        with patch("strands.models.BedrockModel") as provider:
            for model, contents in cases:
                with self.subTest(model=model, count=len(contents)), self.assertRaises(ValueError):
                    self.client().generate_content(model=model, contents=contents)
            provider.assert_not_called()

    def test_sync_api_works_inside_running_event_loop(self):
        async def call():
            return self.client().generate_content(model=MODEL, contents="read")

        with sdk_boundary([converse_response()]):
            self.assertEqual(asyncio.run(call()).text, '{"answer":"ok"}')

    def test_endpoint_and_target_reject_custom_routes_and_region_mismatch(self):
        self.assertEqual(load_target({"amazon_bedrock": {"region": "us-east-1"}}),
                         (ENDPOINT, "converse"))
        self.assertEqual(BedrockClient(ENDPOINT, "v1").api_version, "converse")
        for endpoint in ("https://example.com", ENDPOINT + "/converse", ENDPOINT + "?key=x",
                         "http://bedrock-runtime.us-east-1.amazonaws.com",
                         ENDPOINT.replace("https://", "https://user@"), ENDPOINT + ":443",
                         " " + ENDPOINT, ENDPOINT + "#", ENDPOINT + "?"):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                validate_endpoint(endpoint)
        for config in ({}, {"amazon_bedrock": {"endpoint": ENDPOINT}},
                       {"amazon_bedrock": {"region": "us-west-2", "endpoint": ENDPOINT}}):
            with self.assertRaises(ValueError):
                load_target(config)


if __name__ == "__main__":
    unittest.main()
