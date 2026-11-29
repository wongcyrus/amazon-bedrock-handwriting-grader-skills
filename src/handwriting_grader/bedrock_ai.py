"""Stateless, single-attempt Amazon Bedrock inference through Strands only."""

import asyncio
import copy
import io
import json
import logging
import math
import re
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from PIL import Image
from pydantic import BaseModel


_PRIVATE_INFERENCE = ContextVar("bedrock_private_inference", default=False)


class _PrivateInferenceLogs(logging.Filter):
    def filter(self, record):
        return not _PRIVATE_INFERENCE.get()


for _logger_name in ("strands.models.bedrock", "botocore.endpoint", "botocore.parsers"):
    logging.getLogger(_logger_name).addFilter(_PrivateInferenceLogs())


class BedrockIncompleteResponse(ValueError):
    def __init__(self, status, reason=None, request_id=None):
        self.status = status
        self.reason = reason
        self.request_id = request_id
        super().__init__(f"Bedrock response status={status}, reason={reason or 'unknown'}, "
                         f"request_id={request_id or 'unavailable'}")


def validate_region(region):
    if not isinstance(region, str) or not re.fullmatch(r"[a-z]{2}(?:-[a-z]+)+-\d+", region):
        raise ValueError("An explicit AWS region such as us-east-1 is required")
    return region


def validate_endpoint(endpoint):
    if not isinstance(endpoint, str):
        raise ValueError("A canonical regional Bedrock Runtime HTTPS endpoint is required")
    match = re.fullmatch(
        r"https://bedrock-runtime\.([a-z]{2}(?:-[a-z]+)+-\d+)\.amazonaws\.com/?", endpoint)
    if not match:
        raise ValueError("Use https://bedrock-runtime.REGION.amazonaws.com without credentials, "
                         "ports, paths or query parameters; custom endpoints are not supported")
    validate_region(match[1])
    return f"https://bedrock-runtime.{match[1]}.amazonaws.com"


def load_target(settings):
    """Return ``(canonical_endpoint, 'converse')`` from a full model configuration."""
    target = settings.get("amazon_bedrock") if isinstance(settings, dict) else None
    if not isinstance(target, dict):
        raise ValueError("An amazon_bedrock configuration with an explicit region is required")
    region = validate_region(target.get("region"))
    profile = target.get("profile")
    if profile is not None and (not isinstance(profile, str) or not profile.strip()):
        raise ValueError("amazon_bedrock.profile must be a nonempty AWS profile name")
    if target.get("api_version", "converse") not in ("converse", "v1"):
        raise ValueError("Only the Bedrock Converse API through Strands is supported")
    endpoint = validate_endpoint(target.get("endpoint", f"https://bedrock-runtime.{region}.amazonaws.com"))
    if urlsplit(endpoint).hostname != f"bedrock-runtime.{region}.amazonaws.com":
        raise ValueError("Bedrock endpoint and configured region differ")
    return endpoint, "converse"


@dataclass(frozen=True)
class ImagePart:
    data: bytes
    mime_type: str

    def __post_init__(self):
        if self.mime_type not in ("image/png", "image/jpeg", "image/webp"):
            raise ValueError("Unsupported image MIME type")
        if not isinstance(self.data, bytes) or not self.data:
            raise ValueError("Image must be nonempty bytes")


@dataclass(frozen=True)
class ReasoningConfig:
    effort: str = "medium"


@dataclass
class GenerationConfig:
    temperature: float | None = None
    max_output_tokens: int = 8192
    response_mime_type: str | None = None
    response_schema: type[BaseModel] | None = None
    thinking_config: ReasoningConfig | None = None
    tools: list[str] = field(default_factory=list)


@dataclass
class Usage:
    prompt_token_count: int = 0
    candidates_token_count: int = 0
    total_token_count: int = 0
    cached_content_token_count: int = 0
    thoughts_token_count: int = 0
    cache_write_token_count: int | None = None
    cache_write_ttl: str | None = None


@dataclass
class AIResponse:
    text: str | None = None
    parsed: BaseModel | None = None
    usage_metadata: Usage | None = None
    sources: list[dict] = field(default_factory=list)
    image_bytes: bytes | None = None
    embeddings: list = field(default_factory=list)


def normalize_usage(usage, *, cache_write_ttl=None, require_cache_usage=False):
    """Normalize provider cache conventions using the service's reported total."""
    if not isinstance(usage, dict):
        return None
    required = ("inputTokens", "outputTokens", "totalTokens")
    if require_cache_usage:
        required += ("cacheReadInputTokens", "cacheWriteInputTokens")
    keys = (*required, "cacheReadInputTokens", "cacheWriteInputTokens", "totalTokens")
    if any(key not in usage for key in required) or any(
            type(usage[key]) is not int or usage[key] < 0 for key in keys if key in usage):
        return None
    cached = usage.get("cacheReadInputTokens", 0)
    written = usage.get("cacheWriteInputTokens")
    output = usage["outputTokens"]
    total = usage["totalTokens"]
    plain_total = usage["inputTokens"] + output
    if total not in (plain_total, plain_total + cached + (written or 0)):
        return None
    prompt = total - output
    if cached + (written or 0) > prompt:
        return None
    return Usage(prompt, output, total, cached, 0, written, cache_write_ttl)


def strict_schema(model):
    """Constrain native decoding while retaining full Pydantic validation locally."""
    schema = copy.deepcopy(model.model_json_schema())
    unions = 0

    def visit(node, chain=()):
        nonlocal unions
        if not isinstance(node, dict):
            raise ValueError("Unsupported native JSON schema")
        ref = node.get("$ref")
        if ref is not None:
            if not isinstance(ref, str) or not ref.startswith(("#/$defs/", "#/definitions/")) or ref in chain:
                raise ValueError("Native JSON does not support external or recursive schema references")
            try:
                _, container, name = ref.split("/")
                visit(schema[container][name], (*chain, ref))
            except (KeyError, ValueError) as exc:
                raise ValueError("Unsupported native JSON schema reference") from exc
            return {"$ref": ref}
        if ("prefixItems" in node or "patternProperties" in node
                or node.get("additionalProperties") not in (None, False)):
            raise ValueError("Native JSON cannot represent dictionary or tuple fields; use typed object/list fields")
        if not any(key in node for key in ("type", "anyOf", "oneOf", "allOf", "enum", "const")):
            raise ValueError("Native JSON requires typed schema fields, not Any")
        remaining = dict(node)
        converted = {}
        for key in ("$defs", "definitions", "properties"):
            if key in remaining:
                converted[key] = {name: visit(value, chain) for name, value in remaining.pop(key).items()}
        for key in ("anyOf", "oneOf", "allOf"):
            if key in remaining:
                variants = remaining.pop(key)
                converted["anyOf" if key == "oneOf" else key] = [visit(value, chain) for value in variants]
                if key != "allOf":
                    unions += 1
        if "items" in remaining:
            converted["items"] = visit(remaining.pop("items"), chain)
        for key in ("type", "enum", "const", "description", "title", "pattern"):
            if key in remaining:
                converted[key] = remaining.pop(key)
        if "format" in remaining and remaining["format"] in (
                "date-time", "time", "date", "duration", "email", "hostname", "uri", "ipv4", "ipv6", "uuid"):
            converted["format"] = remaining.pop("format")
        pattern = converted.get("pattern")
        if pattern is not None and (not isinstance(pattern, str)
                or any(part in pattern for part in ("(?=", "(?!", "(?<"))
                or re.search(r"\\[1-9]", pattern)):
            raise ValueError("Native JSON does not support lookaround or backreferences in patterns")
        if isinstance(converted.get("type"), list):
            unions += 1
        if converted.get("type") == "object" or "properties" in converted:
            remaining.pop("required", None)
            remaining.pop("additionalProperties", None)
            converted["additionalProperties"] = False
            converted["required"] = list(converted.get("properties", {}))
        if remaining.get("minItems") in (0, 1):
            converted["minItems"] = remaining.pop("minItems")
        remaining.pop("default", None)
        if remaining:
            hint = "Locally validated constraints: " + json.dumps(remaining, ensure_ascii=False)
            converted["description"] = (converted.get("description", "") + "\n" + hint).strip()
        return converted

    converted = visit(schema)
    if unions > 16:
        raise ValueError("Native JSON schema exceeds the 16 union-field limit")
    return converted


def _validate_image(image, capabilities):
    limit = capabilities["max_image_bytes"]
    if len(image.data) > limit:
        raise ValueError(f"Image exceeds this model's {limit}-byte payload limit")
    try:
        with Image.open(io.BytesIO(image.data)) as decoded:
            if decoded.format != {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}[image.mime_type]:
                raise ValueError("Image MIME type does not match its payload")
            if max(decoded.size) > 8000:
                raise ValueError("Bedrock image dimensions must not exceed 8000 pixels")
            decoded.verify()
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Invalid image payload") from exc


async def _collect(model, messages, *, cache_write_ttl=None, require_cache_usage=False):
    text, stop, usage, refused = [], None, None, False
    async for event in model.stream(messages):
        delta = event.get("contentBlockDelta", {}).get("delta", {})
        if "text" in delta:
            text.append(delta["text"])
        if "toolUse" in delta or "toolUse" in event.get("contentBlockStart", {}).get("start", {}):
            refused = True
        if "messageStop" in event:
            stop = event["messageStop"].get("stopReason")
        if "metadata" in event:
            usage = event["metadata"].get("usage")
    if stop != "end_turn" or refused:
        status = stop if stop in ("content_filtered", "guardrail_intervened") else "incomplete"
        raise BedrockIncompleteResponse(status, stop or "missing_stop_reason")
    result = "".join(text)
    if not result.strip():
        raise BedrockIncompleteResponse("incomplete", "empty_or_refused_response")
    return result, normalize_usage(usage, cache_write_ttl=cache_write_ttl,
                                   require_cache_usage=require_cache_usage)


def _run(coroutine):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(copy_context().run, asyncio.run, coroutine).result()


class BedrockClient:
    def __init__(self, endpoint, api_version="converse", *, max_retries=0, timeout=180,
                 pricing_config=None, pricing_verifier=None):
        self.endpoint = validate_endpoint(endpoint)
        if api_version not in ("converse", "v1"):
            raise ValueError("Only the Bedrock Converse API through Strands is supported")
        if max_retries != 0:
            raise ValueError("Automatic inference retries are disabled; retry explicitly after price verification")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("A positive finite timeout is required")
        self.api_version = "converse"
        self._timeout = timeout
        self._pricing_config = pricing_config
        self._pricing_verifier = pricing_verifier
        self._closed = False

    def __enter__(self):
        if self._closed:
            raise ValueError("Bedrock client is closed")
        return self

    def close(self):
        self._closed = True

    def __exit__(self, *exc):
        self.close()

    def _require_prices(self, model):
        from .pricing import PriceVerificationError, RunPricingVerifier
        from .telemetry import get_active_tracker

        tracker = get_active_tracker()
        verifier = self._pricing_verifier
        if verifier is None and tracker is not None and tracker.pricing_verifier.config_path is not None:
            verifier = tracker.pricing_verifier
        if verifier is None:
            verifier = RunPricingVerifier(self._pricing_config)
        if self._pricing_config is not None:
            from pathlib import Path
            if Path(self._pricing_config).expanduser().resolve() != verifier.config_path:
                raise PriceVerificationError("Client and run use different pricing configurations")
        self._pricing_verifier = verifier
        rates = verifier.verify(self.endpoint, model, prompt_caching=False)
        if not isinstance(rates, dict):
            raise PriceVerificationError("Price verifier returned no verified rates")
        if tracker is not None:
            with tracker._lock:
                tracker.rates_table[model] = rates
        return verifier

    def generate_content(self, *, model, contents, config=None):
        from .discovery import MODEL_CAPABILITIES, validate_model_eligibility

        if self._closed:
            raise ValueError("Bedrock client is closed")
        validate_model_eligibility(model)
        capabilities = MODEL_CAPABILITIES[model]
        if capabilities.get("embedding"):
            raise ValueError("Use BedrockEmbeddingClient and its Strands tool for embedding requests")
        if capabilities.get("image_output"):
            raise ValueError("Use BedrockImageClient and its Strands tool for image generation")
        config = config or GenerationConfig()
        if config.tools:
            raise ValueError("Hosted search and tools are unsupported by this bounded Strands adapter")
        if config.thinking_config is not None:
            raise ValueError("Explicit reasoning-effort configuration is not supported by this adapter")
        if (type(config.max_output_tokens) is not int
                or not 1 <= config.max_output_tokens <= capabilities["max_output_tokens"]):
            raise ValueError(f"max_output_tokens must be between 1 and {capabilities['max_output_tokens']}")
        if config.temperature is not None and (
                isinstance(config.temperature, bool) or not isinstance(config.temperature, (int, float))
                or not math.isfinite(config.temperature) or not 0 <= config.temperature <= 1):
            raise ValueError("temperature must be between zero and one")
        if config.temperature is not None and not capabilities.get("temperature_supported", True):
            raise ValueError("Kimi K3.1 Converse does not support temperature; omit the setting")
        if config.response_mime_type not in (None, "text/plain", "application/json"):
            raise ValueError("Unsupported response MIME type")
        if config.response_schema is not None and (
                not isinstance(config.response_schema, type) or not issubclass(config.response_schema, BaseModel)):
            raise ValueError("response_schema must be a Pydantic model class")
        values = [contents] if isinstance(contents, str) else list(contents)
        if not values or any(not isinstance(value, (str, ImagePart)) for value in values):
            raise ValueError("Model contents must be nonempty text or image parts")
        images = [value for value in values if isinstance(value, ImagePart)]
        if images and not capabilities["vision"]:
            raise ValueError(f"{model} is text-only; it cannot receive images")
        if len(images) > 20:
            raise ValueError("At most 20 images are permitted per Bedrock request")
        for image in images:
            _validate_image(image, capabilities)
        if capabilities.get("images_first"):
            values = images + [value for value in values if isinstance(value, str)]
        parts = [{"text": value} if isinstance(value, str) else
                 {"image": {"format": value.mime_type.split("/")[1],
                            "source": {"bytes": value.data}}} for value in values]
        options = {}
        wants_json = config.response_schema is not None or config.response_mime_type == "application/json"
        if wants_json:
            schema = config.response_schema.model_json_schema() if config.response_schema else {
                "type": "object", "additionalProperties": True}
            if capabilities["native_json"] and config.response_schema is not None:
                schema = strict_schema(config.response_schema)
                # Set native outputConfig directly: Strands' automatic structured-output
                # negotiation can retry with tools. This path permits exactly one request.
                options["additional_args"] = {"outputConfig": {"textFormat": {
                    "type": "json_schema", "structure": {"jsonSchema": {
                        "schema": json.dumps(schema), "name": config.response_schema.__name__}}}}}
            else:
                parts.append({"text": "Return exactly one JSON object matching this JSON Schema. "
                              "Do not include Markdown or commentary:\n" + json.dumps(schema)})
        verifier = self._require_prices(model)
        import boto3
        from botocore.config import Config
        from strands.models import BedrockModel

        aws = verifier.aws_options
        session = boto3.Session(**aws)
        client_config = Config(
            retries={"total_max_attempts": 1, "mode": "standard"},
            connect_timeout=min(self._timeout, 10), read_timeout=self._timeout,
        )
        from .profiles import KIMI_PROFILE, validate_live_profile

        if model == KIMI_PROFILE:
            control = session.client("bedrock", region_name=aws["region_name"], config=client_config)
            try:
                validate_live_profile(control.get_inference_profile(inferenceProfileIdentifier=model))
            finally:
                control.close()
        provider = BedrockModel(
            model_id=model, endpoint_url=self.endpoint,
            boto_session=session, streaming=False, max_tokens=config.max_output_tokens,
            cache_config=None, cache_prompt=None, cache_tools=None,
            temperature=config.temperature,
            boto_client_config=client_config, **options,
        )
        try:
            self._require_prices(model)
            token = _PRIVATE_INFERENCE.set(True)
            try:
                text, usage = _run(_collect(
                    provider, [{"role": "user", "content": parts}],
                    cache_write_ttl=capabilities.get("cache_write_ttl"),
                    require_cache_usage=capabilities.get("implicit_prompt_caching", False),
                ))
            finally:
                _PRIVATE_INFERENCE.reset(token)
        finally:
            provider.client.close()
        parsed = None
        if config.response_schema is not None:
            parsed = config.response_schema.model_validate_json(text)
        elif wants_json:
            if not isinstance(json.loads(text), dict):
                raise ValueError("Expected a JSON object")
        return AIResponse(text=text, parsed=parsed, usage_metadata=usage)

    def embed_content(self, *, model, contents):
        raise ValueError("Embeddings are unsupported on the generative adapter; "
                         "use BedrockEmbeddingClient's bounded Strands tool")

    def generate_image(self, *, model, prompt, size="1536x1024"):
        raise ValueError("Image generation is unsupported: this adapter requires bounded typed Strands invocation; "
                         "it never bypasses Strands with direct Bedrock inference")
