import sys
import boto3

REGION = "us-east-1"
claim = sys.argv[1] if len(sys.argv) > 1 else "CLM-0002"
cfn = boto3.client("cloudformation", region_name=REGION)
arn = [o["OutputValue"] for o in cfn.describe_stacks(StackName="ACES-ComputeStack")["Stacks"][0]["Outputs"]
       if o["OutputKey"] == "StateMachineArn"][0]
s = boto3.client("stepfunctions", region_name=REGION)
exs = s.list_executions(stateMachineArn=arn, maxResults=20)["executions"]
match = [x for x in exs if x["name"].startswith(claim)]
if not match:
    print("No execution found for", claim)
    sys.exit(0)
d = s.describe_execution(executionArn=match[0]["executionArn"])
print("STATUS:", d["status"])
print("ERROR:", d.get("error"))
print("CAUSE:", d.get("cause"))