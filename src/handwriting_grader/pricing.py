"""Private, manually reviewed AWS pricing bound to each inference attempt."""

import copy
import hashlib
import json
import math
import os
import re
import threading
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

import yaml

from .bedrock_ai import load_target, validate_endpoint
from .discovery import EMBEDDING_MODEL, validate_model_eligibility
from .profiles import (
    KIMI_BASE_MODEL, KIMI_DESTINATIONS, KIMI_MODEL_CARD, KIMI_PROFILE, validate_profile_target,
)
from .image_profiles import (
    IMAGE_MODELS, SKETCH_MODEL, SKETCH_BASE_MODEL, SKETCH_DESTINATIONS, SKETCH_MODEL_CARD, image_target,
)


PRICING_SOURCE = "https://aws.amazon.com/bedrock/pricing/"
AGENTCORE_PRICING_SOURCE = "https://aws.amazon.com/bedrock/agentcore/pricing/"
RATE_KEYS = ("input", "cached", "output", "cache_write", "cache_write_12h", "image")
DEPLOYMENT_TYPES = ("in-region", "us-geographic")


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


# Only mappings established by the reviewed catalog guidance belong here. A supported
# inference model without an established catalog mapping remains explicitly unpriced.
CATALOG_MODELS = {
    "moonshotai.kimi-k2.5": {
        "name": "Kimi K2.5", "provider": "Moonshot AI",
        "usage_pattern": r"(?:^|-)Kimi-?K2\.5-?(?:Input|Output|Cache|Cached)",
    },
}


def _private_lookup_directory(output_dir):
    path = Path(output_dir).expanduser()
    if ".." in path.parts:
        raise ValueError("Pricing output must not contain parent traversal")
    path = path.absolute()
    for ancestor in (path, *path.parents):
        if ancestor.is_symlink():
            raise ValueError("Pricing output must not traverse symlinks")
    # Parents must already exist; do not create or change unrelated directories.
    path.mkdir(mode=0o700)
    return path


def _write_lookup_json(path, value):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        json.dump(value, file, indent=2, default=_lookup_json_value, allow_nan=False)
        file.write("\n")


def _lookup_json_value(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"Unsupported pricing evidence value: {type(value).__name__}")


def _catalog_category(usage, description):
    text = re.sub(r"[^a-z0-9]", "", (usage + " " + description).lower())
    if "cache" in text:
        read = "read" in text or "cached" in text or "cachehit" in text
        write = "write" in text
        if read == write:
            return None
        if read:
            return "cached"
        if "12h" in text or "12hour" in text:
            return "cache_write_12h"
        return "cache_write"
    categories = [key for key in ("input", "output") if key in text]
    return categories[0] if len(categories) == 1 else None


def _catalog_candidates(products, mapping, region, retrieved_at):
    candidates, rejected = [], []
    for entry in products:
        eligible = False
        try:
            product = json.loads(entry, parse_float=Decimal) if isinstance(entry, str) else entry
            item = product["product"]
            attributes = item["attributes"]
            usage = attributes.get("usagetype", "")
            dimensions_text = " ".join(str(value) for value in attributes.values()).lower()
            if (attributes.get("model") != mapping["name"]
                    or attributes.get("regionCode") != region):
                raise ValueError("Exact catalog model or inference region mismatch")
            if any(word in dimensions_text for word in ("mantle", "priority", "flex", "batch")):
                raise ValueError("Wrong runtime or nonstandard/hosted-batch tier")
            if attributes.get("runtime", "bedrock-runtime") != "bedrock-runtime":
                raise ValueError("Wrong runtime")
            if attributes.get("serviceTier", "standard").lower() != "standard":
                raise ValueError("Wrong service tier")
            provider = attributes.get("provider", attributes.get("providerName"))
            if provider is not None and provider != mapping["provider"]:
                raise ValueError("Exact provider mismatch")
            if not re.search(mapping["usage_pattern"], usage, re.IGNORECASE):
                raise ValueError("Usage type does not identify the exact mapped model")
            eligible = True
            terms = product.get("terms", {}).get("OnDemand", {})
            if not terms:
                raise ValueError("No OnDemand terms")
            for term_code, term in terms.items():
                effective = term.get("effectiveDate")
                if not effective:
                    raise ValueError("Missing effective date")
                effective_time = datetime.fromisoformat(effective.replace("Z", "+00:00"))
                if effective_time.tzinfo is None or effective_time > retrieved_at:
                    raise ValueError("Ambiguous or future effective date")
                if not term.get("priceDimensions"):
                    raise ValueError("No price dimensions")
                for dimension_code, dimension in term["priceDimensions"].items():
                    category = _catalog_category(usage, dimension.get("description", ""))
                    if category is None:
                        raise ValueError("Missing or ambiguous token category")
                    if (dimension.get("beginRange") != "0"
                            or dimension.get("endRange") != "Inf"
                            or dimension.get("appliesTo")):
                        raise ValueError("Unsupported ranged or conditional dimension")
                    factors = {"1K tokens": Decimal(1000), "1M tokens": Decimal(1),
                               "tokens": Decimal(1000000)}
                    unit = dimension.get("unit")
                    if unit not in factors:
                        raise ValueError("Unsupported or ambiguous token unit")
                    prices = dimension.get("pricePerUnit", {})
                    if "USD" not in prices or not isinstance(prices["USD"], (str, Decimal)):
                        raise ValueError("Missing exact decimal USD rate")
                    rate = Decimal(prices["USD"])
                    if not rate.is_finite() or rate < 0:
                        raise ValueError("Invalid USD rate")
                    if not item.get("sku") or not dimension.get("rateCode"):
                        raise ValueError("Missing SKU or rate code")
                    with localcontext() as context:
                        context.prec = max(28, len(rate.as_tuple().digits) + 7)
                        normalized = str(rate * factors[unit])
                    candidates.append({
                        "category": category, "rate": normalized,
                        "unit": "USD per million tokens", "original_unit": unit,
                        "original_rate": str(rate), "currency": "USD",
                        "sku": item["sku"], "term_code": term_code,
                        "dimension_code": dimension_code, "rate_code": dimension["rateCode"],
                        "begin_range": dimension["beginRange"], "end_range": dimension["endRange"],
                        "effective_date": effective, "usage_type": usage,
                        "attributes": attributes, "description": dimension.get("description", ""),
                    })
        except (ValueError, KeyError, TypeError, AttributeError, InvalidOperation) as exc:
            rejected.append({"reason": str(exc), "product": entry, "eligible_product": eligible})
    return candidates, rejected


def lookup_pricing(config_path, output_dir, *, session=None, now=None):
    """Retrieve private catalog candidates only; never approve or modify pricing.

    Decimal rates are JSON strings. Missing rates are null and block candidate
    completeness. AWS access/API failures are persisted separately from omissions.
    """
    content = Path(config_path).expanduser().read_bytes()
    config = yaml.safe_load(content)
    models = configured_models(config)
    endpoint, _ = load_target(config)
    region = config["amazon_bedrock"]["region"]
    clock = now() if callable(now) else now
    clock = clock or datetime.now(timezone.utc)
    if clock.tzinfo is None:
        raise ValueError("Pricing retrieval clock must be timezone-aware")
    clock = clock.astimezone(timezone.utc)
    directory = _private_lookup_directory(output_dir)
    evidence = {"retrieved_at": clock.isoformat(), "queries": []}
    summary = {
        "status": "UNPRICED", "review_required": True,
        "retrieved_at": clock.isoformat(), "source": "AWS Price List Query API",
        "pricing_api_region": "us-east-1", "region": region, "endpoint": endpoint,
        "runtime": "bedrock-runtime", "service_tier": "standard",
        "config_sha256": hashlib.sha256(content).hexdigest(),
        "report_path": str(directory / "pricing-report.json"),
        "raw_path": str(directory / "pricing-raw.json"), "models": {},
    }
    for model in models:
        summary["models"][model] = {
            "status": "UNPRICED", "rates": {key: None for key in RATE_KEYS},
            "candidates": [], "rejected": [], "reasons": [],
        }

    def query(operation, **parameters):
        record = {"operation": operation, "parameters": parameters, "pages": []}
        evidence["queries"].append(record)
        for page in client.get_paginator(operation).paginate(**parameters):
            record["pages"].append(page)
        return record["pages"]

    try:
        if session is None:
            import boto3
            profile = config["amazon_bedrock"].get("profile")
            session = boto3.Session(**({"profile_name": profile} if profile else {}))
        client = session.client("pricing", region_name="us-east-1")
        services = query("describe_services", ServiceCode="AmazonBedrock")
        attributes = set()
        for page in services:
            for service in page.get("Services", []):
                if service.get("ServiceCode") == "AmazonBedrock":
                    attributes.update(service.get("AttributeNames", []))
        if not {"model", "regionCode", "usagetype"} <= attributes:
            raise PriceVerificationError("Public catalog lacks required model/region/usage attributes")
        names = {item["Value"] for page in query(
            "get_attribute_values", ServiceCode="AmazonBedrock", AttributeName="model")
            for item in page.get("AttributeValues", [])}
        for model, row in summary["models"].items():
            mapping = CATALOG_MODELS.get(model)
            if mapping is None:
                row["reasons"].append("No established exact model-to-catalog mapping")
                continue
            row["catalog_model"] = mapping["name"]
            if mapping["name"] not in names:
                row["reasons"].append("Exact mapped model absent from public API catalog")
                continue
            filters = [
                {"Type": "TERM_MATCH", "Field": "model", "Value": mapping["name"]},
                {"Type": "TERM_MATCH", "Field": "regionCode", "Value": region},
            ]
            pages = query("get_products", ServiceCode="AmazonBedrock", Filters=filters)
            products = [entry for page in pages for entry in page.get("PriceList", [])]
            row["candidates"], row["rejected"] = _catalog_candidates(products, mapping, region, clock)
            row["reasons"].extend(item["reason"] for item in row["rejected"]
                                  if item["eligible_product"])
            for key in RATE_KEYS:
                values = [item["rate"] for item in row["candidates"] if item["category"] == key]
                if len(values) == 1:
                    row["rates"][key] = values[0]
                elif values:
                    row["reasons"].append(f"Ambiguous multiple {key} dimensions")
            sources = config.get("pricing_sources")
            source = sources.get(model, {}) if isinstance(sources, dict) else {}
            source = source if isinstance(source, dict) else {}
            required = ("input", "output") if source.get("prompt_caching") == "disabled" else (
                "input", "cached", "output")
            missing = [key for key in required if row["rates"][key] is None]
            if missing:
                row["reasons"].append("Missing applicable dimensions: " + ", ".join(missing))
            if not products:
                row["reasons"].append("No public API products for the exact model/region")
            if not row["reasons"]:
                row["status"] = "CANDIDATE_REVIEW_REQUIRED"
        if all(row["status"] == "CANDIDATE_REVIEW_REQUIRED" for row in summary["models"].values()):
            summary["status"] = "CANDIDATE_REVIEW_REQUIRED"
    except Exception as exc:
        response = getattr(exc, "response", {})
        code = response.get("Error", {}).get("Code", type(exc).__name__)
        access_codes = ("AccessDenied", "AccessDeniedException", "UnauthorizedException",
                        "ExpiredToken", "ExpiredTokenException", "InvalidClientTokenId",
                        "UnrecognizedClientException", "NoCredentialsError", "PartialCredentialsError")
        summary["status"] = ("ACCESS_ERROR" if code in access_codes else
                             "UNPRICED" if isinstance(exc, PriceVerificationError) else "API_ERROR")
        summary["error"] = {"code": code, "message": str(exc)}
        for row in summary["models"].values():
            row["status"] = "UNPRICED"
            row["reasons"].append(f"Catalog retrieval failed: {code}")
    _write_lookup_json(directory / "pricing-raw.json", evidence)
    _write_lookup_json(directory / "pricing-report.json", summary)
    return summary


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

    def verify(self, endpoint, model, *, kind="text", tools=(), image_size=None, size=None, quality=None,
               prompt_caching=None):
        with self._lock:
            try:
                if self._blocked_reason is not None:
                    raise PriceVerificationError(self._blocked_reason)
                if kind not in ("text", "embedding", "image") or tools or image_size is not None:
                    raise PriceVerificationError("Unsupported operation for the bounded Strands clients")
                if (kind == "embedding") != (model == EMBEDDING_MODEL):
                    raise PriceVerificationError("Embedding and generative pricing cannot be interchanged")
                if (kind == "image") != (model in IMAGE_MODELS):
                    raise PriceVerificationError("Image and token pricing cannot be interchanged")
                if ((kind == "image" and (size != "3:2" or quality != "standard"))
                        or (kind != "image" and (size is not None or quality is not None))):
                    raise PriceVerificationError("Image pricing requires the reviewed 3:2 standard output")
                endpoint = validate_endpoint(endpoint)
                config = self._load(endpoint, model)
                region = config["amazon_bedrock"]["region"]
                kimi_profile = model == KIMI_PROFILE
                sketch_profile = model == SKETCH_MODEL
                deployment_type = "us-geographic" if kimi_profile or sketch_profile else "in-region"
                if kimi_profile:
                    validate_profile_target(config)
                if kind == "image":
                    image_target(config, model)
                profile = config.get("pricing_lookup")
                if profile is not None and (not isinstance(profile, dict)
                        or profile.get("region") != region or profile.get("deployment_type") != deployment_type):
                    raise PriceVerificationError("pricing_lookup must match the configured region and deployment mode")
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
                    source.get("deployment_type", "in-region") != deployment_type,
                )):
                    raise PriceVerificationError("Manual AWS evidence must match exact model, endpoint, region, "
                                                 "operation units and the official AWS pricing URL")
                if kimi_profile and any((
                    source.get("base_model") != KIMI_BASE_MODEL,
                    source.get("inference_profile") != KIMI_PROFILE,
                    source.get("destination_regions") != list(KIMI_DESTINATIONS),
                    source.get("runtime") != "bedrock-runtime",
                    source.get("service_tier") != "standard",
                    source.get("model_card") != KIMI_MODEL_CARD,
                    source.get("prompt_caching") != "implicit",
                    source.get("cache_write_ttl") != "30m",
                )):
                    raise PriceVerificationError(
                        "Kimi K3.1 evidence must bind the exact US profile/base model/destinations, "
                        "runtime, standard tier, official model card and implicit 30m cache pricing")
                if kind == "image" and (source.get("kind") != "image" or source.get("size") != size
                                        or source.get("quality") != quality):
                    raise PriceVerificationError("Image evidence must bind kind, aspect ratio and standard quality")
                if sketch_profile and any((
                    source.get("base_model") != SKETCH_BASE_MODEL,
                    source.get("inference_profile") != SKETCH_MODEL,
                    source.get("destination_regions") != list(SKETCH_DESTINATIONS),
                    source.get("runtime") != "bedrock-runtime",
                    source.get("service_tier") != "standard",
                    source.get("model_card") != SKETCH_MODEL_CARD,
                )):
                    raise PriceVerificationError("Control Sketch pricing must bind the exact US profile, "
                                                 "base model, destinations, runtime and standard tier")
                now, verified = self._verified_time(source)
                cache_mode = source.get("prompt_caching")
                if cache_mode is not None and not kimi_profile and (
                        kind != "text" or cache_mode != "disabled" or prompt_caching is not False):
                    raise PriceVerificationError(
                        "Pricing without cache rates requires explicitly disabled native prompt caching")
                table = config.get("pricing")
                row = table.get(model) if isinstance(table, dict) else None
                keys = (("image",) if kind == "image" else
                        ("input",) if kind == "embedding" else
                        ("input", "cached", "output", "cache_write") if kimi_profile else
                        ("input", "output") if cache_mode == "disabled" else ("input", "cached", "output"))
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
