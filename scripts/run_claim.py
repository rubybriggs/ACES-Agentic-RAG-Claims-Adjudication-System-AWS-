import argparse
import json
import time
from pathlib import Path

import boto3

REGION = "us-east-1"
cfn = boto3.client("cloudformation", region_name=REGION)
outs = {o["OutputKey"]: o["OutputValue"]
        for o in cfn.describe_stacks(StackName="ACES-ComputeStack")["Stacks"][0]["Outputs"]}
sfn = boto3.client("stepfunctions", region_name=REGION)
sqs = boto3.client("sqs", region_name=REGION)
QUEUE = outs["ReviewQueueUrl"]
EXPECTED = json.loads((Path(__file__).resolve().parents[1] / "data" / "expected" / "expected.json").read_text())


def _norm(d):
    return {(k[:-2] if k.endswith(".$") else k): v for k, v in d.items()}


def _resolve_pause(claim_id):
    exp = EXPECTED[claim_id]
    for _ in range(6):
        msgs = sqs.receive_message(QueueUrl=QUEUE, MaxNumberOfMessages=10,
                                   WaitTimeSeconds=2, VisibilityTimeout=5).get("Messages", [])
        for m in msgs:
            inner = _norm(json.loads(json.loads(m["Body"])["Message"]))
            if "task_token" not in inner or inner.get("claim_id") != claim_id:
                continue
            meta = json.dumps({"reviewer": "auto", "comment": "regression"})
            if exp["decision"] == "DENY":
                sfn.send_task_failure(taskToken=inner["task_token"], error="ReviewDenied", cause=meta)
            else:
                sfn.send_task_success(taskToken=inner["task_token"], output=meta)
            sqs.delete_message(QueueUrl=QUEUE, ReceiptHandle=m["ReceiptHandle"])
            return True
    return False


def run(claim_id, auto_review=False):
    ex = sfn.start_execution(stateMachineArn=outs["StateMachineArn"],
                             name=f"{claim_id}-{int(time.time())}",
                             input=json.dumps({"claim_id": claim_id}))["executionArn"]
    d = {"status": "RUNNING"}
    for _ in range(60):
        d = sfn.describe_execution(executionArn=ex)
        if d["status"] != "RUNNING":
            break
        if auto_review:
            _resolve_pause(claim_id)
        time.sleep(3)
    if d["status"] == "RUNNING":
        return "PAUSED", None
    if d["status"] != "SUCCEEDED":
        return "FAIL", None
    return "OK", json.loads(d["output"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("claim_id", nargs="?", default="CLM-0001")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--auto-review", action="store_true")
    args = ap.parse_args()

    if not args.all:
        status, rec = run(args.claim_id, args.auto_review)
        if status == "PAUSED":
            print(f"{args.claim_id}: PAUSED awaiting human. Review with: python scripts\\review_claim.py {args.claim_id} --approve|--deny")
        elif rec:
            print(json.dumps(rec, indent=2))
        else:
            print(f"{args.claim_id}: EXECUTION FAILED - run scripts\\diagnose.py {args.claim_id}")
        return

    print(f"{'CLAIM':<10} {'EXPECTED':<14} {'ACTUAL':<14} {'PAYOUT':>10}  VERDICT")
    ok = fail = paused = 0
    for cid in sorted(EXPECTED):
        status, rec = run(cid, args.auto_review)
        exp = EXPECTED[cid]
        if status == "PAUSED":
            print(f"{cid:<10} {exp['decision']:<14} {'PAUSED':<14} {'-':>10}  (needs human)")
            paused += 1
            continue
        if rec is None:
            print(f"{cid:<10} {exp['decision']:<14} {'EXEC_FAIL':<14} {'-':>10}  FAIL")
            fail += 1
            continue
        payout_ok = abs(rec["payout_amount"] - exp["payout_amount"]) < 0.01
        if exp["decision"] == "MANUAL_REVIEW":
            good = payout_ok and rec.get("human_approval") is not None
        else:
            good = payout_ok and rec["decision"] == exp["decision"]
        if good:
            ok += 1
            verdict = "PASS"
        else:
            fail += 1
            verdict = "FAIL"
        print(f"{cid:<10} {exp['decision']:<14} {rec['decision']:<14} {rec['payout_amount']:>10,.2f}  {verdict}")
    print(f"\n{ok} pass / {fail} failures / {paused} paused out of {len(EXPECTED)}")


if __name__ == "__main__":
    main()