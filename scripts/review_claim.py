import argparse
import json
import boto3

REGION = "us-east-1"
cfn = boto3.client("cloudformation", region_name=REGION)
outs = {o["OutputKey"]: o["OutputValue"]
        for o in cfn.describe_stacks(StackName="ACES-ComputeStack")["Stacks"][0]["Outputs"]}
sqs = boto3.client("sqs", region_name=REGION)
states = boto3.client("stepfunctions", region_name=REGION)
QUEUE = outs["ReviewQueueUrl"]


def _pending():
    found = []
    for _ in range(4):
        msgs = sqs.receive_message(QueueUrl=QUEUE, MaxNumberOfMessages=10,
                                   WaitTimeSeconds=2, VisibilityTimeout=5).get("Messages", [])
        if not msgs:
            break
        for m in msgs:
            outer = json.loads(m["Body"])
            inner = json.loads(outer["Message"])
            inner = {(k[:-2] if k.endswith(".$") else k): v for k, v in inner.items()}
            if "task_token" not in inner:
                continue  # stale pre-HITL notice
            found.append((m, inner))    
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("claim_id", nargs="?")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--approve", action="store_true")
    ap.add_argument("--deny", action="store_true")
    ap.add_argument("--reviewer", default="ruby")
    ap.add_argument("--comment", default="")
    args = ap.parse_args()

    items = _pending()
    if args.list or not args.claim_id:
        for _, inner in items:
            r = inner.get("recommendation", {})
            print(f"{inner['claim_id']}: {r.get('decision')} payout={r.get('payout_amount')} "
                  f"reasons={r.get('review_reasons')}")
        return

    target = next(((m, i) for m, i in items if i["claim_id"] == args.claim_id), None)
    if not target:
        print(f"No pending approval for {args.claim_id}. Is it paused? Run run_claim.py first.")
        return
    msg, inner = target
    token = inner["task_token"]
    meta = json.dumps({"reviewer": args.reviewer, "comment": args.comment})
    if args.approve:
        states.send_task_success(taskToken=token, output=meta)        
        print(f"{args.claim_id}: APPROVED -> state machine resumes")
    elif args.deny:
        states.send_task_failure(taskToken=token, error="ReviewDenied", cause=meta)
        print(f"{args.claim_id}: DENIED -> state machine resumes with DENY")
    else:
        print("Specify --approve or --deny")
        return
    sqs.delete_message(QueueUrl=QUEUE, ReceiptHandle=msg["ReceiptHandle"])


if __name__ == "__main__":
    main()