"""Exact, opt-in image backends and fail-closed US routing."""

CORE_MODEL = "stability.stable-image-core-v1:1"
SKETCH_MODEL = "us.stability.stable-image-control-sketch-v1:0"
SKETCH_BASE_MODEL = "stability.stable-image-control-sketch-v1:0"
SKETCH_DESTINATIONS = ("us-east-1", "us-east-2", "us-west-2")
SKETCH_MODEL_CARD = (
    "https://docs.aws.amazon.com/bedrock/latest/userguide/"
    "model-card-stability-ai-stable-image-control-sketch.html"
)
IMAGE_MODELS = frozenset((CORE_MODEL, SKETCH_MODEL))


def sketch_routing():
    return {"id": SKETCH_MODEL, "destination_regions": list(SKETCH_DESTINATIONS)}


def image_target(settings, model=None):
    from .bedrock_ai import load_target

    models = settings.get("models")
    chosen = models.get("analytics_image") if isinstance(models, dict) else None
    if not isinstance(chosen, str) or chosen not in IMAGE_MODELS or (model is not None and model != chosen):
        raise ValueError("analytics_image must select an exact supported image backend; no fallback")
    region = "us-east-1" if chosen == SKETCH_MODEL else "us-west-2"
    endpoint, _ = load_target(settings)
    if endpoint != f"https://bedrock-runtime.{region}.amazonaws.com":
        raise ValueError(f"The selected image backend requires its separate {region} configuration")
    routing = settings["amazon_bedrock"].get("inference_profile")
    if chosen == SKETCH_MODEL and routing != sketch_routing():
        raise ValueError("Control Sketch requires its exact reviewed US inference_profile and destinations")
    if chosen == CORE_MODEL and routing is not None:
        raise ValueError("Legacy Core does not support an inference profile")
    result = {
        "model": chosen, "endpoint": endpoint, "entry_region": region,
        "model_lifecycle": "ACTIVE" if chosen == SKETCH_MODEL else "LEGACY",
        "reference_required": chosen == SKETCH_MODEL,
    }
    if chosen == SKETCH_MODEL:
        result.update(base_model=SKETCH_BASE_MODEL, destination_regions=list(SKETCH_DESTINATIONS))
    else:
        result.update(scheduled_eol="2027-05-09T08:00:00+00:00",
                      requires_existing_model_access=True)
    return result


def validate_sketch_profile(profile):
    expected = {
        f"arn:aws:bedrock:{region}::foundation-model/{SKETCH_BASE_MODEL}"
        for region in SKETCH_DESTINATIONS
    }
    models = profile.get("models") if isinstance(profile, dict) else None
    if (not isinstance(profile, dict)
            or profile.get("inferenceProfileId") != SKETCH_MODEL
            or profile.get("status") != "ACTIVE"
            or profile.get("type") != "SYSTEM_DEFINED"
            or not isinstance(models, list) or len(models) != len(expected)
            or any(not isinstance(item, dict) or item.get("modelArn") not in expected for item in models)
            or {item["modelArn"] for item in models} != expected):
        raise ValueError("Live Control Sketch profile differs from the reviewed ACTIVE US destinations")
