# ACES: Agentic RAG Claims Adjudication System

ACES is a production-grade, multi-agent RAG pipeline that automates auto-insurance claims
adjudication on AWS. Built 100% via AWS CDK (zero console-created resources), it demonstrates
how LLMs can safely operate in regulated financial environments when constrained by
deterministic code.

**Core Design Law:** *The model interprets; the code computes.* The LLM identifies applicable
policy clauses and exclusions, but Python strictly enforces arithmetic, payout limits,
citation grounding, and hallucination checks. The model never invents a dollar figure.

## Architecture

```mermaid
flowchart TD
    S3C["S3: claims/{id}.json"] --> LC["LoadClaim (IngestionFn)<br/>schema + OCR-confidence gate"]
    LC --> RC["RetrieveClauses (RetrieverFn)<br/>Titan v2 embed, hybrid BM25+kNN, RRF top-6"]
    RC --> EC["EvaluateCoverage (AgentFn)<br/>vendor tool, Nova Pro Converse + Guardrails<br/>code validates citations and computes payout"]
    EC --> CH{"requires_manual_review?"}
    CH -->|"no"| FO["FormatOutput: CoverageRecommendation"]
    CH -->|"yes"| WA["WaitForApproval<br/>SNS publish, WAIT_FOR_TASK_TOKEN (1h)"]
    WA --> HR["Human reviewer<br/>email notice + SQS reviewer CLI"]
    HR -->|"approve / deny / timeout"| AD["ApplyDecisionFn<br/>fail-safe merge + audit write"]
    AD --> FO2["Final recommendation"]
    RC -.-> OS[("OpenSearch Serverless: aces-clauses")]
    EC -.-> DDB[("DynamoDB VendorTable")]
    EC -.-> BR[("Bedrock: Nova Pro + Titan v2 + Guardrails")]
    EC -.-> AU[("S3 audit/ immutable trail")]
```

## Tech Stack & Configuration

- **Orchestration:** AWS Step Functions (Standard) with X-Ray tracing.
- **Compute:** 4 AWS Lambda functions in private VPC subnets (NAT egress).
- **Data:** OpenSearch Serverless (VECTORSEARCH), DynamoDB (vendor fraud flags), S3 (KMS-encrypted claims & immutable audit trails).
- **AI/ML:** Amazon Bedrock — Nova Pro for chat, Titan v2 for embeddings, Guardrails for PII anonymization.
- **Security:** Private VPC, PrivateLink endpoints, KMS encryption, least-privilege IAM.

## Deliverables

1. **Infrastructure as Code:** three CDK stacks (Network, Data, Compute); zero console-created resources.
2. **The ACES pipeline:** `claim_id` in, strict `CoverageRecommendation` JSON out.
3. **Human-in-the-loop:** pause on task token; SNS email + SQS reviewer CLI; approve/deny resume; timeouts fail-safe to DENY.
4. **Evaluation harness:** 50 deterministic scenarios, 303 pytest assertions against isolated ground truth.
5. **Architecture & runbook documentation:** this README, with diagram and failure-mode analysis.

## Claim Lifecycle

1. **Ingestion:** hard schema validation + OCR confidence gate (`ocr.confidence < 0.85` or unreadable pages).
2. **Retrieval:** policy-scoped hybrid search (BM25 + kNN) fused via Reciprocal Rank Fusion (top 6 clauses).
3. **Evaluation:** DynamoDB tool queries vendor status; Nova Pro (temp 0) selects clauses; code computes `payout = max(0, min(claimed, limit) - deductible)`.
4. **Risk gate:** payout > $15k, confidence < 0.8, non-APPROVED vendor, or OCR flag triggers `requires_manual_review`.
5. **HITL:** pauses on a task token; SNS emails the reviewer and SQS feeds the CLI; approve/deny resumes execution.
6. **Audit:** writes immutable JSON to `audit/{claim_id}/` for both the agent recommendation and the human decision.

## Baseline Evaluation Metrics

Backed by a deterministic pytest harness (50 claims, 303 assertions) running end-to-end against the live deployment:

| Metric | Result |
|---|---|
| Decision & payout exactness | 50/50 vs independent ground truth |
| Retrieval Recall@6 | ≥ 95% |
| Tool execution accuracy | 100.00% (DynamoDB vendor lookups) |
| Hallucination rate | 0.00% (no invented clauses, flags, or dollar amounts) |

## Failure Modes & Mitigations

Building enterprise AI requires anticipating edge cases. ACES handles:

### 1. Bad OCR / Corrupted Extraction

- **Detection:** ingestion gate enforces `OCR_CONFIDENCE_THRESHOLD=0.85` and checks `unreadable_pages`; hard schema validation (`CLAIM_SCHEMA_INVALID`).
- **Handling:** low-confidence scans are never adjudicated silently — the claim is tagged `OCR_LOW_CONFIDENCE` and forced into human review (proven live with CLM-0900). Malformed documents fail loudly; no recommendation is written, signaling quarantine.
- **Operator action:** rescan the document, repair the JSON, re-run the claim ID.

### 2. API Throttling (Bedrock / Lambda / OpenSearch)

- **Step Functions retries:** every Lambda task retries 3 attempts (2 s interval, 2.0 backoff) on `ThrottlingException`, `Lambda.TooManyRequestsException`, `Lambda.ServiceException`, `Lambda.AWSLambdaException`, `Lambda.SdkClientException`, and `States.Timeout`.
- **Retriever degradation:** if the kNN leg fails, RetrieverFn falls back to BM25-only (`degraded=true`) instead of failing the claim.
- **Embedding backoff:** the dataset seeder retries Titan embed calls 5x with exponential backoff (1→16 s).

### 3. LLM Timeouts / Unresponsive Model

- **Compute limits:** `AgentFn` Lambda timeout is 120 s; Converse `maxTokens=1200`, `temperature=0`.
- **Fail-safe logic:** two-attempt schema self-correction; a second failure yields confidence 0.0 → `LOW_CONFIDENCE` → human review. Never a silent wrong answer.
- **HITL timeout:** the state machine has a 2 h ceiling; the approval wait expires at exactly 1 h → catches `States.Timeout` → routes to `ExpirePath` → **DENY with `APPROVAL_TIMEOUT`**. A missing human can never cause a payout.

### Appendix: Field-Observed Gotchas

| Symptom | Root cause | Shipped fix |
|---|---|---|
| `ResourceNotFoundException … Legacy` | Bedrock provider idle-gated the chat model | Model ID as CDK config; active cross-region inference profile |
| AOSS update 400 "no changes" | CloudFormation diffs bytes; AOSS diffs semantics | Stabilized data-access policy strings |
| `KeyError: task_token` in reviewer CLI | SNS resolves token values but keeps the `.$` key suffix | Reviewer scripts normalize keys |
| Approve finds "no pending" claims | SQS visibility hides + stale pre-HITL messages | 5 s visibility, token-presence filter, documented purge |
| `No module named 'index'` on deploy | Empty Lambda asset directory | Asset verification in deploy checklist |

## Quick Start & Runbook

```powershell
# 1. Deploy infrastructure
cdk deploy ACES-NetworkStack ACES-DataStack ACES-ComputeStack -c approval_email=your@email.com

# 2. Generate deterministic dataset & seed AWS
python scripts\generate_dataset.py
python scripts\setup_aws.py

# 3. Run a single claim or the full regression
python scripts\run_claim.py CLM-0001
python scripts\run_claim.py --all --auto-review

# 4. Manage human-in-the-loop approvals
python scripts\review_claim.py --list
python scripts\review_claim.py CLM-0002 --approve --comment "verified vendor"

# 5. Evaluation harness (live ~12 min; cached instant)
pytest tests/ -v -s
$env:ACES_EVAL_REUSE="1"; pytest tests/ -q
```

Logs: `/aws/lambda/ACES-ComputeStack-{IngestionFn,RetrieverFn,AgentFn,ApplyDecisionFn}`. Traces: X-Ray. Queue hygiene: purge the review queue **only when no claim is paused**.

## Repository Layout

```text
stacks/             # CDK stacks: Network, Data, Compute
lambda_functions/   # ingestion/, retriever/, agent_logic/, hitl_callback/
scripts/            # generate_dataset.py, setup_aws.py, run_claim.py, review_claim.py, diagnose.py
tests/              # conftest.py + 4 metric suites (303 assertions)
data/               # policies.json, vendors.json, claims/, expected/, eval_cache.json
```
