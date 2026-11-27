"""Titan V2 InvokeModel embeddings executed by the Strands tool runtime.

Titan embeddings do not support Converse or BedrockModel. Limits and schema:
https://docs.aws.amazon.com/bedrock/latest/userguide/titan-embedding-models.html
https://docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-titan-embed-text.html
"""

import hashlib
import json
import math
import threading
from dataclasses import dataclass
from pathlib import Path

from .bedrock_ai import AIResponse, Usage, _PRIVATE_INFERENCE, _run, validate_endpoint


EMBEDDING_MODEL = "amazon.titan-embed-text-v2:0"


def embedding_options(settings):
    if not isinstance(settings, dict):
        raise ValueError("Model configuration must be a mapping")
    options = settings.get("embedding_options", {})
    if not isinstance(options, dict) or set(options) - {"max_requests", "dimensions"}:
        raise ValueError("embedding_options supports only max_requests and dimensions")
    maximum, dimensions = options.get("max_requests", 1000), options.get("dimensions", 1024)
    if type(maximum) is not int or not 1 <= maximum <= 1000:
        raise ValueError("embedding max_requests must be an integer from 1 to 1000")
    if type(dimensions) is not int or dimensions not in (1024, 512, 256):
        raise ValueError("embedding dimensions must be 1024, 512 or 256")
    return {"max_requests": maximum, "dimensions": dimensions}


def validate_text(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Titan embedding input must be nonempty text")
    if len(text) > 50000:
        raise ValueError("Titan embedding input exceeds 50000 characters; split it explicitly")
    # Titan exposes no local tokenizer. A conservative UTF-8 byte ceiling avoids
    # guessing token counts or silently truncating the official 8192-token input.
    if len(text.encode("utf-8")) > 8192:
        raise ValueError("Embedding input exceeds the conservative 8192 UTF-8 byte token bound; split it explicitly")
    return text


def normalize_vector(values, dimensions):
    if (not isinstance(values, list) or len(values) != dimensions
            or any(type(v) not in (int, float) for v in values)):
        raise ValueError("Embedding vector must have the configured dimensions and finite numeric values")
    try:
        values = [float(v) for v in values]
    except OverflowError as exc:
        raise ValueError("Embedding vector values exceed finite numeric limits") from exc
    if not all(math.isfinite(v) for v in values):
        raise ValueError("Embedding vector must contain finite numeric values")
    norm = math.hypot(*values)
    if not math.isfinite(norm) or norm == 0:
        raise ValueError("Embedding vector must have a finite nonzero norm")
    return [v / norm for v in values]


def _strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate embedding JSON field")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError("Nonfinite embedding JSON number")


@dataclass(frozen=True)
class Embedding:
    values: list[float]


class BedrockEmbeddingClient:
    def __init__(self, endpoint, *, pricing_config=None, pricing_verifier=None,
                 max_requests=1000, dimensions=1024):
        from .pricing import RunPricingVerifier

        self._endpoint = validate_endpoint(endpoint)
        options = embedding_options({"embedding_options": {
            "max_requests": max_requests, "dimensions": dimensions}})
        self._maximum, self._dimensions = options["max_requests"], options["dimensions"]
        self._pricing_verifier = pricing_verifier or RunPricingVerifier(pricing_config)
        configured = self._pricing_verifier.config_path
        if configured is None:
            raise ValueError("A private pricing configuration is required for embeddings")
        self._config_path = Path(configured).expanduser().resolve()
        if pricing_config is not None and Path(pricing_config).expanduser().resolve() != self._config_path:
            raise ValueError("Client and verifier use different pricing configurations")
        self._signature = hashlib.sha256(self._config_path.read_bytes()).hexdigest()
        import yaml

        configured_options = embedding_options(yaml.safe_load(self._config_path.read_bytes()) or {})
        if options != configured_options:
            raise ValueError("Embedding options differ from the private model configuration")
        self._client = None
        self._requests = 0
        self._closed = False
        self._lock = threading.RLock()

    def preflight(self, model=EMBEDDING_MODEL):
        """Check the exact private configuration and prices without constructing AWS clients."""
        from .pricing import PriceVerificationError, valid_rate

        if self._closed:
            raise ValueError("Embedding client is closed")
        if model != EMBEDDING_MODEL:
            raise ValueError(f"Only {EMBEDDING_MODEL} embeddings are supported")
        if hashlib.sha256(self._config_path.read_bytes()).hexdigest() != self._signature:
            raise ValueError("Model configuration changed; review it and start a new run")
        rates = self._pricing_verifier.verify(self._endpoint, model, kind="embedding")
        if not isinstance(rates, dict) or set(rates) != {"input"} or not valid_rate(rates["input"]):
            raise PriceVerificationError("Embedding verification must supply a valid input-only rate")
        return rates

    def _invoke(self, text):
        from strands import tool

        @tool
        def titan_embedding(input_text: str) -> dict:
            """Embed one validated answer with the privately configured Titan model."""
            import boto3
            from botocore.config import Config

            validate_text(input_text)
            self.preflight()
            if self._requests >= self._maximum:
                raise ValueError("Embedding max_requests budget exhausted")
            if self._client is None:
                options = dict(self._pricing_verifier.aws_options)
                region = self._endpoint.split(".")[1]
                if options.get("region_name") != region or set(options) - {"region_name", "profile_name"}:
                    raise ValueError("Embedding AWS options differ from the private regional configuration")
                session = boto3.Session(**options)
                self._client = session.client(
                    "bedrock-runtime", endpoint_url=self._endpoint,
                    config=Config(retries={"total_max_attempts": 1, "mode": "standard"},
                                  connect_timeout=10, read_timeout=60),
                )
            self.preflight()
            self._requests += 1
            response = self._client.invoke_model(
                modelId=EMBEDDING_MODEL, accept="application/json", contentType="application/json",
                body=json.dumps({"inputText": input_text, "dimensions": self._dimensions,
                                 "normalize": True, "embeddingTypes": ["float"]}, allow_nan=False),
            )
            body = response["body"]
            try:
                raw = body.read(1024 * 1024 + 1)
            finally:
                body.close()
            if len(raw) > 1024 * 1024:
                raise ValueError("Embedding response exceeds the bounded JSON size")
            payload = json.loads(raw, object_pairs_hook=_strict_object, parse_constant=_invalid_constant)
            if not isinstance(payload, dict):
                raise ValueError("Embedding response must be a JSON object")
            vector = normalize_vector(payload.get("embedding"), self._dimensions)
            count = payload.get("inputTextTokenCount")
            if count is not None and (type(count) is not int or not 1 <= count <= 8192):
                raise ValueError("Invalid inputTextTokenCount in embedding response")
            return {"status": "success", "content": [{"json": {"values": vector, "tokens": count}}]}

        async def execute():
            result = None
            async for event in titan_embedding.stream(
                    {"toolUseId": "titan-embedding", "name": titan_embedding.tool_name,
                     "input": {"input_text": text}}, {}):
                if "tool_result" in event:
                    if event.exception is not None:
                        raise event.exception
                    result = event["tool_result"]
            if result is None or result.get("status") != "success":
                raise ValueError("Strands embedding tool execution failed; no retry or direct fallback")
            content = result.get("content", [])
            if len(content) != 1 or "json" not in content[0]:
                raise ValueError("Strands embedding tool returned an invalid result")
            return content[0]["json"]

        token = _PRIVATE_INFERENCE.set(True)
        try:
            return _run(execute())
        finally:
            _PRIVATE_INFERENCE.reset(token)

    def embed_content(self, *, model=EMBEDDING_MODEL, contents):
        texts = [contents] if isinstance(contents, str) else contents
        if not isinstance(texts, list) or not texts:
            raise ValueError("Embedding contents must be a nonempty list of text")
        texts = [validate_text(text) for text in texts]
        with self._lock:
            self.preflight(model)
            if len(texts) > self._maximum - self._requests:
                raise ValueError("Embedding max_requests budget exhausted")
            results = [self._invoke(text) for text in texts]
        counts = [item["tokens"] for item in results]
        usage = None if any(count is None for count in counts) else Usage(
            prompt_token_count=sum(counts), candidates_token_count=0, total_token_count=sum(counts))
        return AIResponse(embeddings=[Embedding(item["values"]) for item in results], usage_metadata=usage)

    def close(self):
        with self._lock:
            self._closed = True
            if self._client is not None:
                self._client.close()
                self._client = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
