"""Explicit, fail-closed routing for the opt-in Kimi layout comparison."""

KIMI_PROFILE = "us.moonshotai.kimi-k3.1"
KIMI_BASE_MODEL = "moonshotai.kimi-k3.1"
KIMI_ENTRY_REGION = "us-east-1"
KIMI_DESTINATIONS = ("us-east-1", "us-east-2", "us-west-2")
KIMI_MODEL_CARD = (
    "https://docs.aws.amazon.com/bedrock/latest/userguide/"
    "model-card-moonshot-ai-kimi-k3-1-highspeed.html"
)


def reviewed_routing():
    return {"id": KIMI_PROFILE, "destination_regions": list(KIMI_DESTINATIONS)}


def validate_profile_target(config):
    target = config.get("amazon_bedrock", {})
    if (target.get("region") != KIMI_ENTRY_REGION
            or target.get("inference_profile") != reviewed_routing()):
        raise ValueError(
            "Kimi K3.1 requires the exact reviewed US inference_profile and destination_regions "
            "with entry region us-east-1; no global or automatic fallback")


def validate_live_profile(profile):
    models = profile.get("models") if isinstance(profile, dict) else None
    expected = {
        f"arn:aws:bedrock:{region}::foundation-model/{KIMI_BASE_MODEL}"
        for region in KIMI_DESTINATIONS
    }
    if (not isinstance(profile, dict)
            or profile.get("inferenceProfileId") != KIMI_PROFILE
            or profile.get("status") != "ACTIVE"
            or profile.get("type") != "SYSTEM_DEFINED"
            or not isinstance(models, list) or len(models) != len(expected)
            or any(not isinstance(model, dict) or model.get("modelArn") not in expected
                   for model in models)
            or {model["modelArn"] for model in models} != expected):
        raise ValueError(
            "Live Kimi K3.1 inference profile differs from the reviewed active US-only destinations; "
            "no inference or fallback is allowed")
