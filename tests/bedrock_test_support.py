"""Synthetic AWS prices and a real-Strands, no-network botocore boundary."""

import copy
import io
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

import boto3
from botocore.config import Config
from botocore.stub import Stubber
from PIL import Image

from handwriting_grader.pricing import PRICING_SOURCE, AGENTCORE_PRICING_SOURCE, configured_models
from handwriting_grader.discovery import EMBEDDING_MODEL, IMAGE_MODEL
from handwriting_grader.profiles import (
    KIMI_BASE_MODEL, KIMI_DESTINATIONS, KIMI_MODEL_CARD, KIMI_PROFILE, reviewed_routing,
)
from handwriting_grader.image_profiles import (
    IMAGE_MODELS, SKETCH_MODEL, SKETCH_BASE_MODEL, SKETCH_DESTINATIONS, SKETCH_MODEL_CARD,
)


ENDPOINT = "https://bedrock-runtime.us-east-1.amazonaws.com"
MODEL = "moonshotai.kimi-k2.5"


def manual_test_prices(config=None, endpoint=ENDPOINT, *, web_answer=False):
    """Only synthetic fixture rates: never a claim about AWS billing."""
    config = copy.deepcopy(config) if config is not None else {
        "amazon_bedrock": {"region": "us-east-1"}, "models": {"grading": MODEL},
    }
    region = endpoint.split(".")[1]
    config.setdefault("amazon_bedrock", {}).update(region=region, endpoint=endpoint)
    config["pricing_lookup"] = {"region": region, "deployment_type": "in-region"}
    for model in configured_models(config):
        row = config.setdefault("pricing", {}).setdefault(model, {})
        components = ((("image", 0.123),) if model in IMAGE_MODELS else
                      (("input", 2),) if model == EMBEDDING_MODEL else
                      (("input", 2), ("cached", 0.1), ("output", 8)))
        for key, value in components:
            row.setdefault(key, value)
        config.setdefault("pricing_sources", {})[model] = {
            "model": model, "verification": "manual",
            "verified_at": datetime.now(timezone.utc).isoformat(),
            "bedrock_endpoint": endpoint, "region": region,
            "currency": "USD", "unit": "USD per million tokens", "source": PRICING_SOURCE,
        }
        if model in IMAGE_MODELS:
            config["pricing_sources"][model].update(
                kind="image", size="3:2", quality="standard", unit="USD per image")
        if model == SKETCH_MODEL:
            config["pricing_lookup"]["deployment_type"] = "us-geographic"
            config["pricing_sources"][model].update(
                deployment_type="us-geographic", base_model=SKETCH_BASE_MODEL,
                inference_profile=SKETCH_MODEL, destination_regions=list(SKETCH_DESTINATIONS),
                runtime="bedrock-runtime", service_tier="standard", model_card=SKETCH_MODEL_CARD)
    if web_answer:
        target = config["agentcore_web_answer"]
        config["web_answer_pricing"] = {"request": 0.001}
        config["web_answer_pricing_source"] = {
            "verification": "manual", "verified_at": datetime.now(timezone.utc).isoformat(),
            "gateway_url": target["gateway_url"], "tool_name": target["tool_name"], "region": region,
            "currency": "USD", "unit": "USD per Web Answer request", "source": AGENTCORE_PRICING_SOURCE,
        }
    return config


def image_bytes(size=(10, 10), format="PNG"):
    buffer = io.BytesIO()
    Image.new("RGB", size, "white").save(buffer, format=format)
    return buffer.getvalue()


def kimi_profile_test_prices():
    config = manual_test_prices({
        "amazon_bedrock": {"region": "us-east-1", "inference_profile": reviewed_routing()},
        "models": {"annotation": KIMI_PROFILE},
    })
    config["pricing_lookup"]["deployment_type"] = "us-geographic"
    config["pricing"][KIMI_PROFILE]["cache_write"] = 2.5
    config["pricing_sources"][KIMI_PROFILE].update(
        deployment_type="us-geographic", base_model=KIMI_BASE_MODEL,
        inference_profile=KIMI_PROFILE, destination_regions=list(KIMI_DESTINATIONS),
        runtime="bedrock-runtime", service_tier="standard", model_card=KIMI_MODEL_CARD,
        prompt_caching="implicit", cache_write_ttl="30m",
    )
    return config


def kimi_profile_response():
    return {
        "inferenceProfileId": KIMI_PROFILE, "status": "ACTIVE", "type": "SYSTEM_DEFINED",
        "models": [{"modelArn": f"arn:aws:bedrock:{region}::foundation-model/{KIMI_BASE_MODEL}"}
                   for region in KIMI_DESTINATIONS],
    }


def converse_response(text='{"answer":"ok"}', *, stop="end_turn", usage=True, blocks=None):
    response = {
        "output": {"message": {"role": "assistant", "content": blocks or [{"text": text}]}},
        "stopReason": stop, "metrics": {"latencyMs": 1},
    }
    if usage:
        response["usage"] = {"inputTokens": 12, "outputTokens": 4, "totalTokens": 16}
    return response


def responses_body(text, sources=()):
    """Legacy fixture name retained for common tests migrating to Converse."""
    return json.dumps(converse_response(text)).encode()


@contextmanager
def sdk_boundary(responses):
    """Fake below BedrockModel; its formatting, Converse path and events are real."""
    session = boto3.Session(aws_access_key_id="synthetic", aws_secret_access_key="synthetic",
                            region_name="us-east-1")
    runtime = session.client("bedrock-runtime", endpoint_url=ENDPOINT,
                             config=Config(retries={"total_max_attempts": 1}))
    requests = []
    runtime.meta.events.register(
        "before-parameter-build.bedrock-runtime.Converse",
        lambda params, **kwargs: requests.append(copy.deepcopy(params)),
    )
    fake_session = Mock(region_name="us-east-1")
    fake_session.client.return_value = runtime
    with Stubber(runtime) as stub:
        for response in responses:
            if isinstance(response, tuple):
                stub.add_client_error("converse", service_error_code=response[0],
                                      service_message=response[1], http_status_code=400)
            else:
                # Optional usage is absent in this synthetic service response to verify
                # fail-closed accounting; botocore's validator otherwise requires it.
                complete = copy.deepcopy(response)
                missing_usage = "usage" not in complete
                if missing_usage:
                    complete["usage"] = {"inputTokens": 0, "outputTokens": 0, "totalTokens": 0}
                stub.add_response("converse", complete)
                if missing_usage:
                    stub._queue[-1]["response"][1].pop("usage")
        with patch("boto3.Session", return_value=fake_session) as constructor:
            yield SimpleNamespace(requests=requests, session=fake_session, constructor=constructor,
                                  runtime=runtime, stubber=stub)
        stub.assert_no_pending_responses()
