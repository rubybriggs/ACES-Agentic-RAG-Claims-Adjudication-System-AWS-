import json
import os
import time
from pathlib import Path

import boto3
import pytest

REGION = "us-east-1"
ROOT = Path(__file__).resolve().parents[1]
CLAIMS = [f"CLM-{i:04d}" for i in range(1, 51)]
CACHE = ROOT / "data" / "eval_cache.json"


def _norm(d):
    return {(k[:-2] if k.endswith(".$") else k): v for k, v in d.items()}


@pytest.fixture(scope="session")
def clients():
    cfn = boto3.client("cloudformation", region_name=REGION)
    comp = {o["OutputKey"]: o["OutputValue"] for o in
            cfn.describe_stacks(StackName="ACES-ComputeStack")["Stacks"][0]["Outputs"]}
    data = {o["OutputKey"]: o["OutputValue"] for o in
            cfn.describe_stacks(StackName="ACES-DataStack")["Stacks"][0]["Outputs"]}
    return {"sfn": boto3.client("stepfunctions", region_name=REGION),
            "sqs": boto3.client("sqs", region_name=REGION),
            "s3": boto3.client("s3", region_name=REGION),
            "sm_arn": comp["StateMachineArn"],
            "queue_url": comp["ReviewQueueUrl"],
            "bucket": data["ClaimsBucketName"]}


@pytest.fixture(scope="session")
def expected():
    return json.loads((ROOT / "data" / "expected" / "expected.json").read_text())


def _resolve_pause(claim_id, clients, expected):
    exp = expected[claim_id]
    for _ in range(6):
        msgs = clients["sqs"].receive_message(
            QueueUrl=clients["queue_url"], MaxNumberOfMessages=10,
            WaitTimeSeconds=2, VisibilityTimeout=5).get("Messages", [])
        for m in msgs:
            inner = _norm(json.loads(json.loads(m["Body"])["Message"]))
            if "task_token" not in inner or inner.get("claim_id") != claim_id:
                continue
            meta = json.dumps({"reviewer": "pytest", "comment": "automated evaluation"})
            if exp["decision"] == "DENY":
                clients["sfn"].send_task_failure(taskToken=inner["task_token"],
                                                  error="ReviewDenied", cause=meta)
            else:
                clients["sfn"].send_task_success(taskToken=inner["task_token"], output=meta)
            clients["sqs"].delete_message(QueueUrl=clients["queue_url"],
                                          ReceiptHandle=m["ReceiptHandle"])
            return True
    return False


def _latest_audit(clients, claim_id):
    keys = clients["s3"].list_objects_v2(
        Bucket=clients["bucket"], Prefix=f"audit/{claim_id}/").get("Contents", [])
    agent = [k for k in keys if not k["Key"].rsplit("/", 1)[-1].startswith("decision-")]
    if not agent:
        return None
    newest = max(agent, key=lambda k: k["LastModified"])
    return json.loads(clients["s3"].get_object(
        Bucket=clients["bucket"], Key=newest["Key"])["Body"].read())


@pytest.fixture(scope="session")
def results(clients, expected):
    if os.environ.get("ACES_EVAL_REUSE") == "1" and CACHE.exists():
        return json.loads(CACHE.read_text())
    out = {}
    for cid in CLAIMS:
        ex = clients["sfn"].start_execution(
            stateMachineArn=clients["sm_arn"],
            name=f"eval-{cid}-{int(time.time())}",
            input=json.dumps({"claim_id": cid}))["executionArn"]
        d = {"status": "RUNNING"}
        for _ in range(80):
            d = clients["sfn"].describe_execution(executionArn=ex)
            if d["status"] != "RUNNING":
                break
            _resolve_pause(cid, clients, expected)
            time.sleep(3)
        rec = json.loads(d["output"]) if d["status"] == "SUCCEEDED" else None
        audit = _latest_audit(clients, cid) or {}
        clauses = audit.get("input", {}).get("clauses", [])
        out[cid] = {"status": d["status"], "rec": rec,
                    "retrieved": [c["clause_id"] for c in clauses]}
    CACHE.write_text(json.dumps(out))
    return out