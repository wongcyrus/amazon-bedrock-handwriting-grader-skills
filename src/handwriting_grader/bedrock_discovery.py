"""Explicit, read-only Bedrock control-plane catalog and access discovery."""

import json

from .bedrock_ai import validate_region
from .discovery import MODEL_CAPABILITIES, validate_model_eligibility, write_model_config


def discover_bedrock(region="us-east-1", *, profile=None, client=None):
    """List foundation models and check availability only for supported exact IDs."""
    validate_region(region)
    owned = client is None
    if owned:
        import boto3
        from botocore.config import Config

        session = boto3.Session(region_name=region, profile_name=profile)
        client = session.client("bedrock", region_name=region,
                                config=Config(retries={"total_max_attempts": 1, "mode": "standard"},
                                              connect_timeout=10, read_timeout=30))
    try:
        listed = client.list_foundation_models()
        summaries = listed.get("modelSummaries")
        if not isinstance(summaries, list):
            raise ValueError("Bedrock returned an invalid foundation-model catalog")
        result = []
        seen = set()
        for item in summaries:
            if not isinstance(item, dict):
                raise ValueError("Bedrock returned an invalid model summary")
            model = item.get("modelId")
            if model not in MODEL_CAPABILITIES or model in seen:
                continue
            seen.add(model)
            validate_model_eligibility(model)
            expected = {"TEXT", "IMAGE"} if MODEL_CAPABILITIES[model]["vision"] else {"TEXT"}
            modalities = item.get("inputModalities", [])
            if not isinstance(modalities, list) or not expected.issubset(modalities):
                raise ValueError(f"Live catalog modalities disagree with reviewed capabilities for {model}")
            if MODEL_CAPABILITIES[model].get("embedding") and "EMBEDDING" not in item.get("outputModalities", []):
                raise ValueError(f"Live catalog output modalities do not identify an embedding model for {model}")
            if MODEL_CAPABILITIES[model].get("image_output") and "IMAGE" not in item.get("outputModalities", []):
                raise ValueError(f"Live catalog output modalities do not identify an image-output model for {model}")
            access = client.get_foundation_model_availability(modelId=model)
            result.append({
                "model_id": model, "input_modalities": modalities,
                "output_modalities": item.get("outputModalities", []),
                "lifecycle": item.get("modelLifecycle", {}),
                "availability": access,
                "usable": (
                    access.get("authorizationStatus") == "AUTHORIZED"
                    and access.get("entitlementAvailability") == "AVAILABLE"
                    and access.get("regionAvailability") == "AVAILABLE"
                    and access.get("agreementAvailability", {}).get("status") == "AVAILABLE"
                ),
            })
        return {"region": region, "endpoint": f"https://bedrock-runtime.{region}.amazonaws.com",
                "models": result}
    finally:
        if owned:
            client.close()


def report_bedrock(region="us-east-1", *, profile=None, write_config=None, client=None):
    report = discover_bedrock(region, profile=profile, client=client)
    print(json.dumps(report, indent=2, default=str))
    print("Read-only catalog/access checks only. No inference, subscription, IAM changes, "
          "model creation, cross-region routing or automatic pricing lookup.")
    if write_config is not None:
        write_model_config(write_config, region=region, profile=profile)
        print("Unpriced template written; availability is not a pricing approval.")
    return report
