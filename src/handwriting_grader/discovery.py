"""Offline, exact-ID Bedrock capability policy; discovery never enables access."""

from pathlib import Path

import yaml

from .bedrock_ai import load_target, validate_endpoint, validate_region
from .profiles import KIMI_PROFILE
from .image_profiles import CORE_MODEL as IMAGE_MODEL, IMAGE_MODELS, SKETCH_MODEL


MODEL_RECOMMENDATIONS_CHECKED = "2026-11-27"
MODEL_CATALOG_URL = "https://docs.aws.amazon.com/bedrock/latest/userguide/models-supported.html"
DEFAULT_MODEL = "moonshotai.kimi-k2.5"
EMBEDDING_MODEL = "amazon.titan-embed-text-v2:0"
MODEL_CAPABILITIES = {
    EMBEDDING_MODEL: {"embedding": True, "vision": False, "native_json": False},
    IMAGE_MODEL: {"image_output": True, "vision": False, "native_json": False},
    SKETCH_MODEL: {"image_output": True, "vision": False, "native_json": False},
    DEFAULT_MODEL: {"vision": True, "native_json": True, "max_output_tokens": 16384,
                    "max_image_bytes": 3_000_000},
    # Conservative application caps, not advertised model maximums.
    KIMI_PROFILE: {"vision": True, "native_json": True, "max_output_tokens": 8192,
                   "max_image_bytes": 3_000_000, "images_first": True,
                   "implicit_prompt_caching": True, "cache_write_ttl": "30m",
                   "temperature_supported": False},
    "qwen.qwen3-vl-235b-a22b": {"vision": True, "native_json": False, "max_output_tokens": 8192,
                               "max_image_bytes": 3_750_000},
    "zai.glm-5": {"vision": False, "native_json": True, "max_output_tokens": 131072},
    "zai.glm-4.7": {"vision": False, "native_json": True, "max_output_tokens": 131072},
}
RECOMMENDED_MODELS = (
    (DEFAULT_MODEL, "TEXT IMAGE", "Pinned default for every core stage; native structured outputs"),
    ("qwen.qwen3-vl-235b-a22b", "TEXT IMAGE", "Reviewed manual override only; prompted, validated JSON"),
    ("zai.glm-5", "TEXT", "Reviewed manual override only; text moderation and analytics"),
    (EMBEDDING_MODEL, "TEXT -> EMBEDDING", "Optional semantic grouping through a bounded Strands tool"),
    (IMAGE_MODEL, "TEXT -> IMAGE", "Opt-in legacy image model, us-west-2; AWS retirement 2027-05-09"),
    (SKETCH_MODEL, "TEXT + AGGREGATE SKETCH -> IMAGE",
     "Opt-in ACTIVE Control Sketch; reviewed US profile, us-east-1 entry"),
)
TEXT_STAGES = frozenset(("moderation", "analytics", "student_feedback"))
VISION_STAGES = frozenset(("annotation", "marking_scheme", "ocr", "batch_metadata_ocr",
                          "grading", "batch_grading", "layout", "metadata", "rubric",
                          "one_pass_grading", "one_pass_metadata_ocr", "metadata_ocr"))
CORE_STAGES = ("annotation", "marking_scheme", "ocr", "batch_metadata_ocr", "grading",
               "batch_grading", "moderation", "analytics", "student_feedback")


def validate_model_eligibility(model, agent=None, *, base_model=None):
    if base_model is not None and base_model != model:
        raise ValueError("Bedrock requires exact model IDs, not deployment aliases")
    if agent == "analytics_image":
        if model not in IMAGE_MODELS:
            raise ValueError("Image generation requires an exact supported image model ID")
        return
    if agent == "embedding":
        if model != EMBEDDING_MODEL:
            raise ValueError(f"Embedding requests require the exact model ID {EMBEDDING_MODEL}")
        return
    if not isinstance(model, str) or model not in MODEL_CAPABILITIES:
        raise ValueError("Unsupported Bedrock model ID; use a documented exact Kimi, Qwen VL or GLM ID")
    if model == KIMI_PROFILE and agent is not None and agent not in ("annotation", "layout"):
        raise ValueError("The reviewed Kimi K3.1 US profile is supported only for annotation/layout")
    if (model == EMBEDDING_MODEL or model in IMAGE_MODELS) and agent is not None:
        raise ValueError("Embedding and image-output models cannot be used for generative or vision stages")
    if agent is not None and agent not in TEXT_STAGES | VISION_STAGES:
        raise ValueError(f"Unknown model stage {agent!r}; its required modality must be reviewed")
    if agent in VISION_STAGES and not MODEL_CAPABILITIES[model]["vision"]:
        raise ValueError(f"{agent} requires image input; {model} is text-only")


def write_model_config(target, endpoint=None, api_version="converse", *, region="us-east-1", profile=None):
    validate_region(region)
    settings = {"amazon_bedrock": {"region": region}}
    if endpoint is not None:
        settings["amazon_bedrock"]["endpoint"] = validate_endpoint(endpoint)
    if profile is not None:
        settings["amazon_bedrock"]["profile"] = profile
    settings["amazon_bedrock"]["api_version"] = api_version
    load_target(settings)
    config = {
        **settings, "models": dict.fromkeys(CORE_STAGES, DEFAULT_MODEL),
        "caching": {"enabled": False, "scope": "run", "agents": {}},
        "pricing": {}, "pricing_sources": {},
    }
    from .pricing import write_new_config
    write_new_config(target, config)
    return config


def discover_and_report(region="us-east-1", write_config=None, *, endpoint=None,
                        api_version="converse", profile=None):
    target = {"region": region, "api_version": api_version}
    if endpoint is not None:
        target["endpoint"] = endpoint
    endpoint, _ = load_target({"amazon_bedrock": target})
    print(f"Offline Bedrock candidates checked {MODEL_RECOMMENDATIONS_CHECKED}; no AWS calls or inference.")
    print(f"Main workflow: region={region}; pinned model={DEFAULT_MODEL}. Default region is us-east-1.")
    print(f"Optional embeddings: {EMBEDDING_MODEL}, using the explicit main configuration region.")
    print(f"Opt-in layout comparison only: {KIMI_PROFILE}, us-east-1 entry with explicitly reviewed "
          "US destinations and implicit-cache pricing; not a new default.")
    print("Cited rubric checks: AgentCore Web Answer in us-east-1; managed processing uses "
          "geographic cross-region inference.")
    print(f"Optional images: {IMAGE_MODEL} in us-west-2 only, with a separate private image configuration. "
          "No automatic model or region fallback.")
    print(f"ACTIVE image option: {SKETCH_MODEL}, us-east-1 entry and reviewed US destinations; "
          "locally rendered aggregate-chart references only.")
    for model, modality, purpose in RECOMMENDED_MODELS:
        print(f"{model} | {modality} | {purpose}")
    print(f"Source: {MODEL_CATALOG_URL}")
    print("Verify regional access explicitly with discover-bedrock; no subscriptions or cross-region routing.")
    print("Rates must be manually reviewed today (UTC) against https://aws.amazon.com/bedrock/pricing/.")
    if write_config is not None:
        return write_model_config(write_config, endpoint, api_version, region=region, profile=profile)
    return {"amazon_bedrock": {"region": region, "endpoint": endpoint}}
