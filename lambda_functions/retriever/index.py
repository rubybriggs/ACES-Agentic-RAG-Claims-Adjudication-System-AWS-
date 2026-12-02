import hashlib
import json
import os
import urllib.request
from urllib.parse import urlparse

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

ENDPOINT = "https://" + os.environ["OPENSEARCH_ENDPOINT"].split("://")[-1].rstrip("/")
INDEX = os.environ["INDEX_NAME"]
REGION = os.environ["AWS_REGION"]
HOST = urlparse(ENDPOINT).hostname
SOURCE = ["policy_id", "clause_id", "section", "text",
          "incident_type", "clause_kind", "coverage_limit", "deductible"]

bedrock = boto3.client("bedrock-runtime")
creds = boto3.Session().get_credentials()


def _aoss_post(path: str, body: dict) -> dict:
    data = json.dumps(body).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "host": HOST,
        "x-amz-content-sha256": hashlib.sha256(data).hexdigest(),
    }
    req = AWSRequest(method="POST", url=f"{ENDPOINT}{path}", data=data, headers=headers)
    SigV4Auth(creds.get_frozen_credentials(), "aoss", REGION).add_auth(req)
    http = urllib.request.Request(f"{ENDPOINT}{path}", data=data,
                                  headers=dict(req.headers.items()), method="POST")
    with urllib.request.urlopen(http, timeout=30) as resp:
        return json.loads(resp.read())


def _embed(text: str) -> list:
    resp = bedrock.invoke_model(
        modelId=os.environ["EMBED_MODEL_ID"],
        body=json.dumps({"inputText": text[:6000], "dimensions": 1024, "normalize": True}),
        accept="application/json", contentType="application/json")
    return json.loads(resp["body"].read())["embedding"]


def handler(event, context):
    claim = event["claim"]
    pid = claim["policy_id"]
    query = f"{claim['incident_type']} {claim['incident_narrative']}"[:2000]
    filt = {"term": {"policy_id": pid}}

    bm25 = _aoss_post(f"/{INDEX}/_search", {
        "size": 8, "_source": SOURCE,
        "query": {"bool": {"must": [{"match": {"text": query}}], "filter": [filt]}},
    })["hits"]["hits"]

    degraded = False
    try:
        knn = _aoss_post(f"/{INDEX}/_search", {
            "size": 8, "_source": SOURCE,
            "query": {"knn": {"embedding": {
                "vector": _embed(query), "k": 8, "filter": filt}}},
        })["hits"]["hits"]
    except Exception as exc:  # graceful degradation, never crash the pipeline
        print(f"kNN degraded to BM25-only: {exc}")
        knn, degraded = [], True

    scores, docs = {}, {}
    for hits in (bm25, knn):
        for rank, h in enumerate(hits):
            scores[h["_id"]] = scores.get(h["_id"], 0.0) + 1.0 / (60 + rank + 1)
            docs[h["_id"]] = h["_source"]
    top = sorted(scores, key=scores.get, reverse=True)[:6]
    clauses = [dict(docs[i], rrf_score=round(scores[i], 5)) for i in top]
    return {"clauses": clauses, "query": query, "degraded": degraded}