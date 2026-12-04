import json
import os
import re
from datetime import datetime, timezone

import boto3

bedrock = boto3.client("bedrock-runtime")
ddb = boto3.resource("dynamodb")
s3 = boto3.client("s3")
table = ddb.Table(os.environ["DYNAMODB_TABLE"])

SYSTEM = (
    "You are the ACES coverage-evaluation agent for an auto insurer. "
    "You are given a claim, a vendor record, and retrieved policy clauses. "
    "Decide ONLY: (a) is the incident covered, (b) is an exclusion triggered, "
    "(c) which single clause governs. Rules: cite clause_id values EXACTLY as given; "
    "never invent clauses or dollar amounts; endorsements override their base exclusion; "
    "if evidence is insufficient set covered=false and confidence<=0.5. "
    "Return ONLY a JSON object with keys: covered (bool), exclusion_applied (bool), "
    "applicable_clause_id (string|null), exclusion_clause_id (string|null), "
    "confidence (number 0..1), rationale (string <=600 chars)."
)


def _vendor(vendor_id: str) -> dict:
    item = table.get_item(Key={"vendor_id": vendor_id}).get("Item")
    if item is None:
        return {"vendor_id": vendor_id, "status": "UNKNOWN"}
    return json.loads(json.dumps(item, default=str))  # Decimal-safe


def _llm_decision(payload: dict) -> dict:
    messages = [{"role": "user", "content": [{"text": json.dumps(payload)}]}]
    for attempt in range(2):
        resp = bedrock.converse(
            modelId=os.environ["BEDROCK_MODEL"],
            system=[{"text": SYSTEM}],
            messages=messages,
            inferenceConfig={"maxTokens": 1200, "temperature": 0},
            guardrailConfig={"guardrailIdentifier": os.environ["GUARDRAIL_ID"],
                             "guardrailVersion": os.environ["GUARDRAIL_VERSION"]},
        )
        text = resp["output"]["message"]["content"][0]["text"]
        text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
        try:
            d = json.loads(text)
            assert isinstance(d["covered"], bool) and isinstance(d["exclusion_applied"], bool)
            assert 0.0 <= float(d["confidence"]) <= 1.0
            return d
        except Exception:
            if attempt == 0:
                messages += [
                    {"role": "assistant", "content": [{"text": text}]},
                    {"role": "user", "content": [{"text":
                        "Invalid output. Return ONLY the JSON object with the exact keys specified."}]},
                ]
    return {"covered": False, "exclusion_applied": False, "applicable_clause_id": None,
            "exclusion_clause_id": None, "confidence": 0.0,
            "rationale": "Model failed schema validation twice; routed to human."}


def handler(event, context):
    claim, clauses = event["claim"], event["clauses"]
    vendor = _vendor(claim["vendor_id"])
    by_id = {c["clause_id"]: c for c in clauses}

    d = _llm_decision({"claim": claim, "vendor": vendor, "clauses": clauses})

    # ---- Code-enforced guarantees (never delegated to the model) ----
    flags = []
    app = by_id.get(d.get("applicable_clause_id"))
    exc = by_id.get(d.get("exclusion_clause_id"))
    if d.get("applicable_clause_id") and app is None:
        flags.append("HALLUCINATED_APPLICABLE_CLAUSE")
    if d.get("exclusion_clause_id") and exc is None:
        flags.append("HALLUCINATED_EXCLUSION_CLAUSE")
    if app and app["clause_kind"] not in ("COVERAGE", "ENDORSEMENT"):
        flags.append("APPLICABLE_NOT_A_COVERAGE_CLAUSE")
    if exc and exc["clause_kind"] != "EXCLUSION":
        flags.append("EXCLUSION_NOT_AN_EXCLUSION_CLAUSE")

    claimed = float(claim["claimed_amount"])
    covered = bool(d["covered"]) and not flags
    exclusion = bool(d["exclusion_applied"]) and exc is not None
    payout, limit, ded = 0.0, None, None
    if covered and not exclusion and app:
        limit, ded = float(app["coverage_limit"]), float(app["deductible"])
        payout = round(max(0.0, min(claimed, limit) - ded), 2)

    reasons = list(flags)
    if vendor.get("status") != "APPROVED":
        reasons.append(f"VENDOR_{vendor.get('status')}")
    if claim.get("ocr_low_confidence"):
        reasons.append("OCR_LOW_CONFIDENCE")    
    if payout > float(os.environ["MANUAL_REVIEW_THRESHOLD"]):
        reasons.append("PAYOUT_ABOVE_THRESHOLD")
    if float(d["confidence"]) < float(os.environ["CONFIDENCE_THRESHOLD"]):
        reasons.append("LOW_CONFIDENCE")
    if covered and not exclusion and app is None:
        reasons.append("NO_VALID_APPLICABLE_CLAUSE")

    manual = bool(reasons)
    decision = "MANUAL_REVIEW" if manual else ("DENY" if (exclusion or not covered) else "APPROVE")

    rec = {
        "claim_id": claim["claim_id"], "policy_id": claim["policy_id"],
        "decision": decision, "requires_manual_review": manual,
        "covered": covered, "exclusion_applied": exclusion,
        "claimed_amount": claimed, "coverage_limit_applied": limit,
        "deductible_applied": ded, "payout_amount": payout,
        "cited_clauses": [k for k in (d.get("applicable_clause_id"),
                                      d.get("exclusion_clause_id")) if k],
        "vendor_status": vendor.get("status"),
        "confidence": float(d["confidence"]), "rationale": d.get("rationale", "")[:600],
        "review_reasons": reasons,
        "model_id": os.environ["BEDROCK_MODEL"],
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }

    s3.put_object(
        Bucket=os.environ["BUCKET_NAME"],
        Key=f"audit/{claim['claim_id']}/{context.aws_request_id}.json",
        Body=json.dumps({"input": event, "recommendation": rec}, default=str),
        ContentType="application/json")
    return rec