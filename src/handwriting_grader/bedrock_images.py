"""Bounded Stable Image Core generation executed by the real Strands tool runtime.

Explicit opt-in only: this model is LEGACY, with scheduled end of life on
2027-05-09 at 08:00 UTC. Existing model access may be required; configuring it
does not establish account access, entitlement or an agreement. There is no
provider or model fallback.

Provider schema:
https://docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-diffusion-stable-image-core-text-image-request-response.html
"""

import base64
import binascii
import hashlib
import io
import json
import struct
import threading
import time
import warnings
import zlib
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from .bedrock_ai import _PRIVATE_INFERENCE, _run, load_target, validate_endpoint
from .bedrock_embeddings import _invalid_constant, _strict_object


IMAGE_MODEL = "stability.stable-image-core-v1:1"
IMAGE_ENDPOINT = "https://bedrock-runtime.us-west-2.amazonaws.com"
IMAGE_END_OF_LIFE = datetime(2027, 5, 9, 8, tzinfo=timezone.utc)
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_RESPONSE_BYTES = 14 * 1024 * 1024
MAX_PIXELS = 1536 * 1536


def image_options(settings):
    if not isinstance(settings, dict):
        raise ValueError("Model configuration must be a mapping")
    options = settings.get("image_options", {})
    if not isinstance(options, dict) or set(options) - {"max_requests"}:
        raise ValueError("image_options supports only max_requests")
    maximum = options.get("max_requests", 100)
    if type(maximum) is not int or not 1 <= maximum <= 100:
        raise ValueError("image max_requests must be an integer from 1 to 100")
    return {"max_requests": maximum}


def validate_prompt(prompt):
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 10000:
        raise ValueError("Image prompt must be nonempty text of at most 10000 characters")
    prompt.encode("utf-8")
    return prompt


def validate_png(data):
    """Check framing, CRCs and bounded dimensions before Pillow decompresses pixels."""
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_IMAGE_BYTES:
        raise ValueError("PNG exceeds the bounded image byte size")
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Image response must be a real PNG")
    position, chunks = 8, 0
    ended = False
    while position < len(data):
        if position + 12 > len(data):
            raise ValueError("Truncated PNG chunk")
        length = struct.unpack(">I", data[position:position + 4])[0]
        kind = data[position + 4:position + 8]
        end = position + 12 + length
        if end > len(data):
            raise ValueError("Truncated PNG chunk")
        content = data[position + 8:position + 8 + length]
        crc = struct.unpack(">I", data[end - 4:end])[0]
        if zlib.crc32(kind + content) & 0xFFFFFFFF != crc:
            raise ValueError("Invalid PNG checksum")
        if chunks == 0:
            if kind != b"IHDR" or length != 13:
                raise ValueError("PNG must start with IHDR")
            width, height = struct.unpack(">II", content[:8])
            if not (640 <= width <= 1536 and 640 <= height <= 1536
                    and width * height <= MAX_PIXELS):
                raise ValueError("PNG dimensions exceed supported image bounds")
        elif kind == b"IHDR":
            raise ValueError("Duplicate PNG header")
        if kind in (b"acTL", b"fcTL", b"fdAT"):
            raise ValueError("Animated PNG responses are unsupported")
        if kind not in (b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"pHYs"):
            raise ValueError("Unexpected PNG metadata; compressed metadata is unsupported")
        if kind == b"IEND":
            if length != 0 or end != len(data):
                raise ValueError("Unexpected data after PNG image")
            ended = True
        position, chunks = end, chunks + 1
    if not ended:
        raise ValueError("Incomplete PNG image")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            with Image.open(io.BytesIO(data)) as image:
                if image.format != "PNG" or getattr(image, "n_frames", 1) != 1:
                    raise ValueError("Only a single-frame PNG is supported")
                image.verify()
            with Image.open(io.BytesIO(data)) as image:
                image.load()
    except (OSError, SyntaxError, Warning) as exc:
        raise ValueError("Invalid PNG image") from exc
    return data


def decode_image_response(raw):
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("Image response exceeds the bounded JSON size")
    payload = json.loads(raw, object_pairs_hook=_strict_object, parse_constant=_invalid_constant)
    if not isinstance(payload, dict) or set(payload) != {"images", "finish_reasons", "seeds"}:
        raise ValueError("Unexpected image response fields")
    if payload["finish_reasons"] != [None]:
        raise ValueError("Image generation was filtered or failed")
    images, seeds = payload["images"], payload["seeds"]
    if (not isinstance(images, list) or len(images) != 1 or not isinstance(images[0], str)
            or len(images[0]) > 4 * ((MAX_IMAGE_BYTES + 2) // 3)):
        raise ValueError("Image response must contain exactly one bounded image")
    if (not isinstance(seeds, list) or len(seeds) != 1
            or type(seeds[0]) is not int or not 0 <= seeds[0] <= 4294967295):
        raise ValueError("Invalid image seed")
    try:
        data = base64.b64decode(images[0], validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Invalid image base64") from exc
    return validate_png(data)


class BedrockImageClient:
    def __init__(self, endpoint, *, pricing_config=None, pricing_verifier=None,
                 max_requests=100, before_request=None):
        from .pricing import RunPricingVerifier
        import yaml

        self._endpoint = validate_endpoint(endpoint)
        if self._endpoint != IMAGE_ENDPOINT:
            raise ValueError("Stable Image Core is enabled only in the verified us-west-2 region")
        self._maximum = image_options({"image_options": {"max_requests": max_requests}})["max_requests"]
        self._pricing_verifier = pricing_verifier or RunPricingVerifier(pricing_config)
        configured = self._pricing_verifier.config_path
        if configured is None:
            raise ValueError("A separate private image configuration is required")
        self._config_path = Path(configured).expanduser().resolve()
        if pricing_config is not None and Path(pricing_config).expanduser().resolve() != self._config_path:
            raise ValueError("Client and verifier use different image configurations")
        content = self._config_path.read_bytes()
        settings = yaml.safe_load(content)
        if load_target(settings)[0] != self._endpoint:
            raise ValueError("Image endpoint differs from the private configuration")
        if not isinstance(settings.get("models"), dict) or settings["models"].get("analytics_image") != IMAGE_MODEL:
            raise ValueError(f"models.analytics_image must be exactly {IMAGE_MODEL}")
        if image_options(settings)["max_requests"] != self._maximum:
            raise ValueError("Image max_requests differs from the private configuration")
        self._signature = hashlib.sha256(content).hexdigest()
        self._before_request = before_request
        self._requests = 0
        self._client = None
        self._closed = False
        self._lock = threading.RLock()

    def preflight(self, model=IMAGE_MODEL):
        from .pricing import PriceVerificationError, valid_rate

        if self._closed:
            raise ValueError("Image client is closed")
        if datetime.now(timezone.utc) >= IMAGE_END_OF_LIFE:
            raise ValueError("Legacy Stable Image Core has reached its scheduled end of life "
                             "(2027-05-09 08:00 UTC); generation is disabled with no fallback")
        if model != IMAGE_MODEL:
            raise ValueError(f"Only {IMAGE_MODEL} image generation is supported")
        if hashlib.sha256(self._config_path.read_bytes()).hexdigest() != self._signature:
            raise ValueError("Image configuration changed; review it and start a new run")
        rates = self._pricing_verifier.verify(
            self._endpoint, model, kind="image", size="3:2", quality="standard")
        if not isinstance(rates, dict) or set(rates) != {"image"} or not valid_rate(rates["image"]):
            raise PriceVerificationError("Image verification must supply a valid per-image rate")
        return rates

    def _invoke(self, prompt):
        from strands import tool

        image_bytes = None

        @tool
        def stable_image_core(input_prompt: str) -> dict:
            """Generate exactly one PNG with the privately configured Stable Image Core."""
            import boto3
            from botocore.config import Config
            from .telemetry import get_active_tracker

            nonlocal image_bytes
            validate_prompt(input_prompt)
            self.preflight()
            if self._requests >= self._maximum:
                raise ValueError("Image max_requests budget exhausted")
            if self._client is None:
                options = dict(self._pricing_verifier.aws_options)
                if options.get("region_name") != "us-west-2" or set(options) - {"region_name", "profile_name"}:
                    raise ValueError("Image AWS options differ from the private regional configuration")
                self._client = boto3.Session(**options).client(
                    "bedrock-runtime", endpoint_url=self._endpoint,
                    config=Config(retries={"total_max_attempts": 1, "mode": "standard"},
                                  connect_timeout=10, read_timeout=120))
            rates = self.preflight()
            if self._before_request is not None:
                self._before_request()
            self._requests += 1
            started = time.perf_counter()
            cost = None
            try:
                response = self._client.invoke_model(
                    modelId=IMAGE_MODEL, accept="application/json", contentType="application/json",
                    body=json.dumps({"prompt": input_prompt, "aspect_ratio": "3:2",
                                     "output_format": "png"}, allow_nan=False))
                body = response["body"]
                try:
                    if response.get("contentType") != "application/json":
                        raise ValueError("Unexpected image response content type")
                    raw = body.read(MAX_RESPONSE_BYTES + 1)
                finally:
                    body.close()
                image_bytes = decode_image_response(raw)
                cost = float(rates["image"])
                return {"status": "success", "content": [{"json": {"validated_png": True}}]}
            finally:
                tracker = get_active_tracker()
                if tracker is not None:
                    tracker.record_image_call(IMAGE_MODEL, time.perf_counter() - started, cost_usd=cost)

        async def execute():
            result = None
            async for event in stable_image_core.stream(
                    {"toolUseId": "stable-image-core", "name": stable_image_core.tool_name,
                     "input": {"input_prompt": prompt}}, {}):
                if "tool_result" in event:
                    if event.exception is not None:
                        raise event.exception
                    result = event["tool_result"]
            if (result is None or result.get("status") != "success"
                    or result.get("content") != [{"json": {"validated_png": True}}]
                    or image_bytes is None):
                raise ValueError("Strands image tool execution failed; no retry or direct fallback")
            return image_bytes

        token = _PRIVATE_INFERENCE.set(True)
        try:
            return _run(execute())
        finally:
            _PRIVATE_INFERENCE.reset(token)

    def generate_image(self, model=IMAGE_MODEL, prompt=None):
        validate_prompt(prompt)
        with self._lock:
            self.preflight(model)
            if self._requests >= self._maximum:
                raise ValueError("Image max_requests budget exhausted")
            return self._invoke(prompt)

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
