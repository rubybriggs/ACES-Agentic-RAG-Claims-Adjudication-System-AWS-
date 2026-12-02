import json
import os

import boto3

s3 = boto3.client("s3")
REQUIRED = ["claim_id", "policy_id", "vendor_id", "incident_type",
            "incident_narrative", "claimed_amount", "line_items"]


def handler(event, context):
    claim_id = event["claim_id"]
    key = f"claims/{claim_id}.json"
    try:
        obj = s3.get_object(Bucket=os.environ["BUCKET_NAME"], Key=key)
    except s3.exceptions.NoSuchKey:
        raise ValueError(f"CLAIM_NOT_FOUND: {key}")

    claim = json.loads(obj["Body"].read())
    missing = [k for k in REQUIRED if k not in claim]
    if missing:
        raise ValueError(f"CLAIM_SCHEMA_INVALID: missing {missing}")
    if claim["claim_id"] != claim_id:
        raise ValueError("CLAIM_ID_MISMATCH")
    return {"claim": claim}