"""Private, manually reviewed AWS pricing bound to each inference attempt."""

import copy
import hashlib
import json
import math
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .bedrock_ai import load_target, validate_endpoint
from .discovery import EMBEDDING_MODEL, IMAGE_MODEL, validate_model_eligibility


PRICING_SOURCE = "https://aws.amazon.com/bedrock/pricing/"
AGENTCORE_PRICING_SOURCE = "https://aws.amazon.com/bedrock/agentcore/pricing/"
RATE_KEYS = ("input", "cached", "output", "cache_write", "cache_write_12h", "image")
DEPLOYMENT_TYPES = ("in-region",)


class PriceVerificationError(ValueError):
    """The operation has no current, matching, manually reviewed price."""


def valid_rate(value):
    if isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value)) and float(value) >= 0
    except (ValueError, TypeError, OverflowError):
        return False


def configured_models(config):
    load_target(config)
    models = config.get("models")
    if not isinstance(models, dict) or not models:
        raise ValueError("models must be a nonempty stage-to-exact-model-ID mapping")
    if config.get("deployment_models"):
        raise ValueError("Bedrock model IDs must be exact; deployment aliases are unsupported")
    result = {}
    for stage, model in models.items():
        validate_model_eligibility(model, agent=stage)
        result[model] = model
    return result


def lookup_pricing(*args, **kwargs):
    raise PriceVerificationError("Automatic AWS pricing lookup is not implemented. Manually review current "
                                 f"in-region AWS rates at {PRICING_SOURCE}; no prices are inferred")


def fetch_and_report(*args, **kwargs):
    return lookup_pricing(*args, **kwargs)


def write_new_config(target, config):
    """Write a private, new configuration without overwriting an existing file."""
    descriptor = os.open(Path(target), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        yaml.safe_dump(config, file, sort_keys=False)


def pricing_client_options(config_path, log_dir):
    from .telemetry import get_active_tracker

    tracker = get_active_tracker()
    verifier = tracker.pricing_verifier if tracker is not None else None
    if verifier is None or verifier.config_path is None:
        verifier = RunPricingVerifier(config_path, log_dir)
    elif config_path is not None and Path(config_path).expanduser().resolve() != verifier.config_path:
        raise PriceVerificationError("Client and run use different pricing configurations")
    return {"pricing_config": config_path, "pricing_verifier": verifier}


class RunPricingVerifier:
    def __init__(self, config_path=None, log_dir=None, *, fetch_page=None, now=None):
        self.config_path = Path(config_path).expanduser().resolve() if config_path else None
        self.log_dir = Path(log_dir) if log_dir else None
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._lock = threading.RLock()
        self._signature = None
        self._config = None
        self._blocked_reason = None
        self._written = 0
        self.checks = []

    @property
    def aws_options(self):
        if self._config is None:
            raise PriceVerificationError("Verify pricing before constructing an AWS session")
        target = self._config["amazon_bedrock"]
        result = {"region_name": target["region"]}
        if target.get("profile") is not None:
            result["profile_name"] = target["profile"]
        return result

    def _load(self, endpoint=None, model=None):
        if self.config_path is None:
            raise PriceVerificationError("A private model configuration is required for price verification")
        content = self.config_path.read_bytes()
        signature = hashlib.sha256(content).hexdigest()
        if self._signature is not None and signature != self._signature:
            raise PriceVerificationError("Model configuration changed; review it and start a new run")
        config = yaml.safe_load(content)
        targets = configured_models(config) if model is not None else {}
        if model is not None and model not in targets:
            raise PriceVerificationError(f"Declare exact model ID {model!r} in the model configuration")
        declared, _ = load_target(config)
        if endpoint is not None and declared != endpoint:
            raise PriceVerificationError("Bedrock endpoint differs from the reviewed pricing configuration")
        self._signature = signature
        self._config = config
        return config

    def _verified_time(self, source):
        now = self._now()
        if now.tzinfo is None:
            raise PriceVerificationError("Price verification clock must be timezone-aware")
        now = now.astimezone(timezone.utc)
        stamp = source.get("verified_at")
        if not isinstance(stamp, (str, datetime)):
            raise PriceVerificationError("Manual AWS prices must be verified today (UTC)")
        verified = (stamp if isinstance(stamp, datetime)
                    else datetime.fromisoformat(stamp.replace("Z", "+00:00")))
        if (verified.tzinfo is None or verified.utcoffset().total_seconds() != 0
                or verified.date() != now.date() or verified > now):
            raise PriceVerificationError("Manual AWS prices must be verified today with a UTC timezone")
        return now, verified

    def verify(self, endpoint, model, *, kind="text", tools=(), image_size=None, size=None, quality=None):
        with self._lock:
            try:
                if self._blocked_reason is not None:
                    raise PriceVerificationError(self._blocked_reason)
                if kind not in ("text", "embedding", "image") or tools or image_size is not None:
                    raise PriceVerificationError("Unsupported operation for the bounded Strands clients")
                if (kind == "embedding") != (model == EMBEDDING_MODEL):
                    raise PriceVerificationError("Embedding and generative pricing cannot be interchanged")
                if (kind == "image") != (model == IMAGE_MODEL):
                    raise PriceVerificationError("Image and token pricing cannot be interchanged")
                if ((kind == "image" and (size != "3:2" or quality != "standard"))
                        or (kind != "image" and (size is not None or quality is not None))):
                    raise PriceVerificationError("Image pricing requires the reviewed 3:2 standard output")
                endpoint = validate_endpoint(endpoint)
                config = self._load(endpoint, model)
                region = config["amazon_bedrock"]["region"]
                if kind == "image" and region != "us-west-2":
                    raise PriceVerificationError("This Stability image adapter is reviewed only for us-west-2")
                profile = config.get("pricing_lookup")
                if profile is not None and (not isinstance(profile, dict)
                        or profile.get("region") != region or profile.get("deployment_type") != "in-region"):
                    raise PriceVerificationError("pricing_lookup must match the configured region and in-region mode")
                sources = config.get("pricing_sources")
                source = sources.get(model) if isinstance(sources, dict) else None
                if not isinstance(source, dict) or any((
                    source.get("model") != model,
                    source.get("verification") != "manual",
                    source.get("bedrock_endpoint") != endpoint,
                    source.get("region") != region,
                    source.get("currency") != "USD",
                    source.get("unit") != ("USD per image" if kind == "image" else "USD per million tokens"),
                    source.get("source") != PRICING_SOURCE,
                    source.get("deployment_type", "in-region") != "in-region",
                )):
                    raise PriceVerificationError("Manual AWS evidence must match exact model, endpoint, region, "
                                                 "operation units and the official AWS pricing URL")
                if kind == "image" and (source.get("kind") != "image" or source.get("size") != size
                                        or source.get("quality") != quality):
                    raise PriceVerificationError("Image evidence must bind kind, aspect ratio and standard quality")
                now, verified = self._verified_time(source)
                table = config.get("pricing")
                row = table.get(model) if isinstance(table, dict) else None
                keys = (("image",) if kind == "image" else
                        ("input",) if kind == "embedding" else ("input", "cached", "output"))
                if not isinstance(row, dict) or any(not valid_rate(row.get(key)) for key in keys):
                    raise PriceVerificationError("Required operation rates are missing or invalid")
                if set(row) - set(keys):
                    raise PriceVerificationError("Unsupported pricing components for this operation")
                rates = {key: float(row[key]) for key in keys}
                evidence = {**copy.deepcopy(source), "verified_at": verified.isoformat()}
                self.checks.append({
                    "checked_at": now.isoformat(), "config_sha256": self._signature,
                    "deployment": model, "model": model, "endpoint": endpoint, "region": region,
                    "kind": kind, "rates": copy.deepcopy(rates), "source": evidence, "tools": {},
                })
                self._persist()
                return rates
            except Exception as exc:
                self._blocked_reason = str(exc)
                raise PriceVerificationError(str(exc)) from exc

    def verify_web_answer(self, gateway_url, tool_name):
        with self._lock:
            try:
                if self._blocked_reason is not None:
                    raise PriceVerificationError(self._blocked_reason)
                config = self._load()
                region = config["amazon_bedrock"]["region"]
                settings = config.get("agentcore_web_answer")
                if (not isinstance(settings, dict) or settings.get("gateway_url") != gateway_url
                        or settings.get("tool_name") != tool_name or settings.get("region") != region
                        or region != "us-east-1"):
                    raise PriceVerificationError("Web Answer requires the configured us-east-1 Gateway")
                if (not isinstance(gateway_url, str) or not re.fullmatch(
                        r"https://[a-z0-9][a-z0-9-]*\.gateway\.bedrock-agentcore\."
                        + re.escape(region) + r"\.amazonaws\.com/mcp", gateway_url)
                        or not isinstance(tool_name, str)
                        or not re.fullmatch(r"[A-Za-z0-9_-]+___WebAnswer", tool_name)):
                    raise PriceVerificationError("Web Answer requires a canonical AgentCore Gateway and exact WebAnswer tool")
                source = config.get("web_answer_pricing_source")
                if not isinstance(source, dict) or any((
                    source.get("verification") != "manual", source.get("gateway_url") != gateway_url,
                    source.get("tool_name") != tool_name, source.get("region") != region,
                    source.get("currency") != "USD", source.get("unit") != "USD per Web Answer request",
                    source.get("source") != AGENTCORE_PRICING_SOURCE,
                )):
                    raise PriceVerificationError("Manual Web Answer evidence must match the Gateway, tool, region and units")
                now, verified = self._verified_time(source)
                rates = config.get("web_answer_pricing")
                if not isinstance(rates, dict) or set(rates) != {"request"} or not valid_rate(rates["request"]):
                    raise PriceVerificationError("A reviewed Web Answer request rate is required")
                rates = {"request": float(rates["request"])}
                self.checks.append({
                    "checked_at": now.isoformat(), "config_sha256": self._signature,
                    "deployment": tool_name, "model": tool_name, "endpoint": gateway_url, "region": region,
                    "kind": "web_answer", "rates": rates,
                    "source": {**copy.deepcopy(source), "verified_at": verified.isoformat()}, "tools": {},
                })
                self._persist()
                return rates
            except Exception as exc:
                self._blocked_reason = str(exc)
                raise PriceVerificationError(str(exc)) from exc

    def _persist(self):
        if self.log_dir is None or self._written == len(self.checks):
            return
        self.log_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = self.log_dir / "bedrock_price_checks.jsonl"
        descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(descriptor, "a", encoding="utf-8") as file:
            for check in self.checks[self._written:]:
                file.write(json.dumps(check, ensure_ascii=False) + "\n")
        self._written = len(self.checks)

    def flush(self, log_dir):
        with self._lock:
            target = Path(log_dir)
            if target != self.log_dir:
                self._written = 0
                self.log_dir = target
            self._persist()
