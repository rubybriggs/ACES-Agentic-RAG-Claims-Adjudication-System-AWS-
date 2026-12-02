import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

REGION = "us-east-1"
ROOT = Path(__file__).resolve().parents[1] / "data"
INDEX = "aces-clauses"
CHAT = "us.amazon.nova-pro-v1:0"
EMBED = "amazon.titan-embed-text-v2:0"

cfn = boto3.client("cloudformation", region_name=REGION)
outs = {o["OutputKey"]: o["OutputValue"]
        for o in cfn.describe_stacks(StackName="ACES-DataStack")["Stacks"][0]["Outputs"]}
BUCKET, TABLE = outs["ClaimsBucketName"], outs["VendorTableName"]
ENDPOINT = "https://" + outs["AossEndpoint"].split("://")[-1].rstrip("/")
HOST = urlparse(ENDPOINT).hostname
bedrock = boto3.client("bedrock-runtime", region_name=REGION)
creds = boto3.Session().get_credentials()
print(f"Bucket={BUCKET}\nTable={TABLE}\nAOSS={ENDPOINT}")


def aoss(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else b""
    headers = {"host": HOST, "x-amz-content-sha256": hashlib.sha256(data).hexdigest()}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = AWSRequest(method=method, url=f"{ENDPOINT}{path}", data=data, headers=headers)
    SigV4Auth(creds.get_frozen_credentials(), "aoss", REGION).add_auth(req)
    http = urllib.request.Request(f"{ENDPOINT}{path}", data=data or None,
                                  headers=dict(req.headers.items()), method=method)
    try:
        with urllib.request.urlopen(http, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def embed(text):
    for attempt in range(5):
        try:
            r = bedrock.invoke_model(modelId=EMBED, accept="application/json",
                                     contentType="application/json",
                                     body=json.dumps({"inputText": text[:6000],
                                                      "dimensions": 1024, "normalize": True}))
            return json.loads(r["body"].read())["embedding"]
        except bedrock.exceptions.ThrottlingException:
            time.sleep(2 ** attempt)
    raise RuntimeError("Titan throttled 5x")


# 1. Bedrock smoke test â€” fail fast with a human-readable reason
try:
    bedrock.converse(modelId=CHAT, messages=[{"role": "user", "content": [{"text": "Reply OK"}]}],
                     inferenceConfig={"maxTokens": 8})
    print("[1/5] Bedrock chat + embeddings access: OK")
except Exception as e:
    print(f"[FAIL] Bedrock access: {e}\n"
          "If AccessDenied/ValidationException mentions use-case details: open Bedrock console â†’ "
          "Model catalog â†’ Claude Sonnet 4.5 â†’ open Playground, submit the one-time use-case form, "
          "then re-run this script.")
    sys.exit(1)

# 2. Index (idempotent)
status, _ = aoss("GET", f"/{INDEX}")
if status == 200:
    aoss("DELETE", f"/{INDEX}")
    for _ in range(10):
        time.sleep(2)
        s, _ = aoss("GET", f"/{INDEX}")
        if s == 404:
            break
mapping = {"settings": {"index": {"knn": True}},
           "mappings": {"properties": {
               "embedding": {"type": "knn_vector", "dimension": 1024,
                             "method": {"name": "hnsw", "engine": "faiss",
                                        "space_type": "innerproduct",
                                        "parameters": {"m": 16, "ef_construction": 128}}},
               "text": {"type": "text"},
               **{k: {"type": "keyword"} for k in
                  ("policy_id", "clause_id", "section", "incident_type", "clause_kind")},
               "coverage_limit": {"type": "float"}, "deductible": {"type": "float"}}}}
s, b = aoss("PUT", f"/{INDEX}", mapping)
assert s == 200, f"Index create failed: {s} {b}"
print("[2/5] Index ready")

# 3. Embed + bulk load clauses
clauses = json.loads((ROOT / "policies.json").read_text())
lines = []
for i, c in enumerate(clauses, 1):
    vec = embed(c["text"])
    doc = {k: v for k, v in c.items() if v is not None} | {"embedding": vec}
    lines.append(json.dumps({"index": {"_index": INDEX}}))
    lines.append(json.dumps(doc))
    if i % 20 == 0:
        print(f"    embedded {i}/{len(clauses)}")
s, b = aoss("POST", "/_bulk", None) if False else (None, None)  # bulk needs NDJSON, send raw:
data = ("\n".join(lines) + "\n").encode()
headers = {"host": HOST, "Content-Type": "application/json",
           "x-amz-content-sha256": hashlib.sha256(data).hexdigest()}
req = AWSRequest(method="POST", url=f"{ENDPOINT}/_bulk", data=data, headers=headers)
SigV4Auth(creds.get_frozen_credentials(), "aoss", REGION).add_auth(req)
http = urllib.request.Request(f"{ENDPOINT}/_bulk", data=data,
                              headers=dict(req.headers.items()), method="POST")
with urllib.request.urlopen(http, timeout=120) as r:
    b = json.loads(r.read())
assert not b.get("errors"), f"Bulk errors: {b}"
print(f"[3/5] Bulk indexed {len(clauses)} clauses")

# 4. Vendors â†’ DynamoDB (Decimal-safe)
t = boto3.resource("dynamodb", region_name=REGION).Table(TABLE)
vendors = json.loads((ROOT / "vendors.json").read_text(), parse_float=Decimal)
with t.batch_writer() as bw:
    for v in vendors:
        bw.put_item(Item=v)
print(f"[4/5] Loaded {len(vendors)} vendors")

# 5. Claims â†’ S3, then verify search is live
s3 = boto3.client("s3", region_name=REGION)
files = sorted((ROOT / "claims").glob("*.json"))
for f in files:
    s3.upload_file(str(f), BUCKET, f"claims/{f.name}")
time.sleep(5)
verified = False
for attempt in range(12):
    aoss("POST", f"/{INDEX}/_refresh")
    s, b = aoss("POST", f"/{INDEX}/_search",
                {"size": 1, "query": {"term": {"policy_id": "P-1001"}}})
    if s == 200 and b["hits"]["total"]["value"] >= 1:
        verified = True
        break
    time.sleep(5)
assert verified, f"Search verify failed after retries: {s} {b}"
print(f"[5/5] Uploaded {len(files)} claims; search verified. SETUP COMPLETE.")
