"""Bounded Stability image generation executed by the real Strands tool runtime.

Explicit opt-in only: ACTIVE US Control Sketch uses bounded local aggregate
references; legacy Core retires on 2027-05-09 at 08:00 UTC. Configuration does
not establish access, entitlement or an agreement. There is no fallback.

Provider schema:
https://docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-diffusion-stable-image-core-text-image-request-response.html
https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-control-sketch.html
"""

import base64
import binascii
import hashlib
import io
import json
import os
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
from .image_profiles import (
    CORE_MODEL as IMAGE_MODEL, SKETCH_MODEL, SKETCH_BASE_MODEL, image_target, validate_sketch_profile,
)


IMAGE_ENDPOINT = "https://bedrock-runtime.us-west-2.amazonaws.com"
IMAGE_END_OF_LIFE = datetime(2027, 5, 9, 8, tzinfo=timezone.utc)
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_RESPONSE_BYTES = 14 * 1024 * 1024
MAX_PIXELS = 1536 * 1536
MAX_METADATA_CHUNK = 256 * 1024
MAX_METADATA_TOTAL = 1024 * 1024


def _metadata_size(kind, content):
    """Bound metadata expansion before Pillow reads text or color profiles."""
    if len(content) > MAX_METADATA_CHUNK:
        raise ValueError("PNG metadata exceeds the bounded chunk size")
    if kind not in (b"zTXt", b"iTXt", b"iCCP"):
        return len(content)
    keyword, separator, rest = content.partition(b"\0")
    if not separator or not 1 <= len(keyword) <= 79:
        raise ValueError("Invalid PNG metadata keyword")
    if kind == b"iTXt":
        if len(rest) < 2 or rest[0] not in (0, 1) or rest[1] != 0:
            raise ValueError("Invalid PNG text compression")
        fields = rest[2:].split(b"\0", 2)
        if len(fields) != 3:
            raise ValueError("Invalid international PNG text")
        if rest[0] == 0:
            return len(content)
        compressed = fields[2]
    else:
        if not rest or rest[0] != 0:
            raise ValueError("Invalid PNG metadata compression")
        compressed = rest[1:]
    try:
        decoder = zlib.decompressobj()
        decoded = decoder.decompress(compressed, MAX_METADATA_CHUNK + 1)
    except zlib.error as exc:
        raise ValueError("Invalid compressed PNG metadata") from exc
    if (len(decoded) > MAX_METADATA_CHUNK or not decoder.eof
            or decoder.unused_data or decoder.unconsumed_tail):
        raise ValueError("Compressed PNG metadata exceeds bounds or is malformed")
    return len(content) + len(decoded)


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
    position, chunks, metadata_size = 8, 0, 0
    ended = False
    while position < len(data):
        if position + 12 > len(data):
            raise ValueError("Truncated PNG chunk")
        length = struct.unpack(">I", data[position:position + 4])[0]
        kind = data[position + 4:position + 8]
        if not kind.isalpha() or kind[2] & 0x20:
            raise ValueError("Invalid PNG chunk type")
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
            if not kind[0] & 0x20:
                raise ValueError("Unsupported critical PNG chunk")
            metadata_size += _metadata_size(kind, content)
            if metadata_size > MAX_METADATA_TOTAL:
                raise ValueError("PNG metadata exceeds the total bounded size")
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


def decode_image_response(raw, *, sketch=False):
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("Image response exceeds the bounded JSON size")
    payload = json.loads(raw, object_pairs_hook=_strict_object, parse_constant=_invalid_constant)
    expected = {"images", "finish_reasons", "seeds"}
    if (not isinstance(payload, dict) or set(payload) - expected
            or not {"images", "finish_reasons"}.issubset(payload)
            or (not sketch and set(payload) != expected)):
        raise ValueError("Unexpected image response fields")
    if payload["finish_reasons"] != [None]:
        raise ValueError("Image generation was filtered or failed")
    images, seeds = payload["images"], payload.get("seeds")
    if (not isinstance(images, list) or len(images) != 1 or not isinstance(images[0], str)
            or len(images[0]) > 4 * ((MAX_IMAGE_BYTES + 2) // 3)):
        raise ValueError("Image response must contain exactly one bounded image")
    if ("seeds" in payload and (not isinstance(seeds, list) or len(seeds) != 1
            or type(seeds[0]) is not int or not 0 <= seeds[0] <= 4294967295)):
        raise ValueError("Invalid image seed")
    try:
        data = base64.b64decode(images[0], validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Invalid image base64") from exc
    return validate_png(data)


class BedrockImageClient:
    def __init__(self, endpoint, *, pricing_config=None, pricing_verifier=None,
                 max_requests=100, before_request=None, failure_dir=None):
        from .pricing import RunPricingVerifier
        import yaml

        self._endpoint = validate_endpoint(endpoint)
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
        self._target = image_target(settings)
        self._model = self._target["model"]
        if image_options(settings)["max_requests"] != self._maximum:
            raise ValueError("Image max_requests differs from the private configuration")
        self._signature = hashlib.sha256(content).hexdigest()
        self._before_request = before_request
        self._failure_dir = Path(failure_dir) if failure_dir is not None else None
        self._requests = 0
        self._client = None
        self._control = None
        self._closed = False
        self._lock = threading.RLock()

    def preflight(self, model=None):
        from .pricing import PriceVerificationError, valid_rate

        if self._closed:
            raise ValueError("Image client is closed")
        if self._model == IMAGE_MODEL and datetime.now(timezone.utc) >= IMAGE_END_OF_LIFE:
            raise ValueError("Legacy Stable Image Core has reached its scheduled end of life "
                             "(2027-05-09 08:00 UTC); generation is disabled with no fallback")
        if model is not None and model != self._model:
            raise ValueError("Image model differs from the explicitly selected backend; no fallback")
        if hashlib.sha256(self._config_path.read_bytes()).hexdigest() != self._signature:
            raise ValueError("Image configuration changed; review it and start a new run")
        rates = self._pricing_verifier.verify(
            self._endpoint, self._model, kind="image", size="3:2", quality="standard")
        if not isinstance(rates, dict) or set(rates) != {"image"} or not valid_rate(rates["image"]):
            raise PriceVerificationError("Image verification must supply a valid per-image rate")
        return rates

    def _invoke(self, prompt, reference_png=None):
        from strands import tool

        image_bytes = None

        @tool
        def stability_image(input_prompt: str) -> dict:
            """Generate exactly one PNG with the privately selected Stability backend."""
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
                if (options.get("region_name") != self._target["entry_region"]
                        or set(options) - {"region_name", "profile_name"}):
                    raise ValueError("Image AWS options differ from the private regional configuration")
                session = boto3.Session(**options)
                transport = Config(retries={"total_max_attempts": 1, "mode": "standard"},
                                   connect_timeout=10, read_timeout=120)
                self._client = session.client(
                    "bedrock-runtime", endpoint_url=self._endpoint,
                    config=transport)
                if self._model == SKETCH_MODEL:
                    self._control = session.client(
                        "bedrock", endpoint_url=self._endpoint.replace("bedrock-runtime", "bedrock"),
                        config=transport)
            rates = self.preflight()
            if self._model == SKETCH_MODEL:
                validate_sketch_profile(self._control.get_inference_profile(
                    inferenceProfileIdentifier=SKETCH_MODEL))
                details = self._control.get_foundation_model(
                    modelIdentifier=SKETCH_BASE_MODEL)["modelDetails"]
                if (details.get("modelId") != SKETCH_BASE_MODEL
                        or details.get("modelLifecycle", {}).get("status") != "ACTIVE"):
                    raise ValueError("Control Sketch is no longer ACTIVE; no inference or fallback")
                availability = self._control.get_foundation_model_availability(modelId=SKETCH_BASE_MODEL)
                if (availability.get("authorizationStatus") != "AUTHORIZED"
                        or availability.get("entitlementAvailability") != "AVAILABLE"
                        or availability.get("regionAvailability") != "AVAILABLE"):
                    raise ValueError("Control Sketch authorization/entitlement/region is unavailable")
            rates = self.preflight()
            if self._before_request is not None:
                self._before_request()
            self._requests += 1
            started = time.perf_counter()
            cost = None
            raw = None
            try:
                request = {"prompt": input_prompt}
                if self._model == SKETCH_MODEL:
                    request["image"] = base64.b64encode(reference_png).decode("ascii")
                else:
                    request.update(aspect_ratio="3:2", output_format="png")
                response = self._client.invoke_model(
                    modelId=self._model, accept="application/json", contentType="application/json",
                    body=json.dumps(request, allow_nan=False))
                body = response["body"]
                try:
                    if response.get("contentType") != "application/json":
                        raise ValueError("Unexpected image response content type")
                    raw = body.read(MAX_RESPONSE_BYTES + 1)
                finally:
                    body.close()
                image_bytes = decode_image_response(raw, sketch=self._model == SKETCH_MODEL)
                cost = float(rates["image"])
                return {"status": "success", "content": [{"json": {"validated_png": True}}]}
            except Exception as exc:
                if raw is not None and self._failure_dir is not None:
                    try:
                        self._failure_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
                        path = self._failure_dir / f"image-response-{self._requests:06d}.json"
                        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                        with os.fdopen(descriptor, "wb") as file:
                            file.write(raw)
                    except OSError:
                        exc.add_note("The private failed image response could not be saved")
                raise
            finally:
                tracker = get_active_tracker()
                if tracker is not None:
                    tracker.record_image_call(self._model, time.perf_counter() - started, cost_usd=cost)

        async def execute():
            result = None
            async for event in stability_image.stream(
                    {"toolUseId": "stability-image", "name": stability_image.tool_name,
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

    def generate_image(self, model=IMAGE_MODEL, prompt=None, *, reference_png=None):
        validate_prompt(prompt)
        with self._lock:
            if model != self._model:
                raise ValueError("Image model differs from the selected backend; no fallback")
            self.preflight(model)
            if self._model == SKETCH_MODEL:
                validate_png(reference_png)
                with Image.open(io.BytesIO(reference_png)) as image:
                    if image.size != (960, 640):
                        raise ValueError("Control Sketch requires a bounded 960x640 aggregate-chart reference")
            elif reference_png is not None:
                raise ValueError("Legacy Core is text-to-image only; references are unsupported")
            if self._requests >= self._maximum:
                raise ValueError("Image max_requests budget exhausted")
            return self._invoke(prompt, reference_png)

    def close(self):
        with self._lock:
            self._closed = True
            if self._client is not None:
                self._client.close()
                self._client = None
            if self._control is not None:
                self._control.close()
                self._control = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
