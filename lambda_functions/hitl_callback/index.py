import json
import os
from datetime import datetime, timezone

import boto3

s3 = boto3.client("s3")


def handler(event, context):
    di = event["decision_input"]
    rec = dict(di["recommendation"])
    action = di["action"]
    now = datetime.now(timezone.utc).isoformat()

    reviewer, comment = "human", ""
    raw = di.get("approval") or di.get("cause") or ""
    try:
        meta = json.loads(raw) if isinstance(raw, str) else raw
        reviewer = meta.get("reviewer", "human")
        comment = meta.get("comment", "")
    except Exception:
        pass

    if action == "APPROVE":
        rec["decision"] = "APPROVE"
        rec["requires_manual_review"] = False
        rec["human_approval"] = {"approved": True, "reviewer": reviewer, "comment": comment, "at": now}
    elif action == "DENY":
        rec["decision"] = "DENY"
        rec["payout_amount"] = 0.0
        rec["requires_manual_review"] = False
        rec["human_approval"] = {"approved": False, "reviewer": reviewer, "comment": comment, "at": now}
    else:  # EXPIRE / unknown -> fail-safe DENY, never auto-approve
        rec["decision"] = "DENY"
        rec["payout_amount"] = 0.0
        rec["review_reasons"] = rec.get("review_reasons", []) + ["APPROVAL_TIMEOUT"]
        rec["human_approval"] = {"approved": False, "expired": True, "at": now}

    s3.put_object(Bucket=os.environ["BUCKET_NAME"],
                  Key=f"audit/{rec['claim_id']}/decision-{context.aws_request_id}.json",
                  Body=json.dumps({"decision_input": di, "final": rec}, default=str),
                  ContentType="application/json")
    return rec