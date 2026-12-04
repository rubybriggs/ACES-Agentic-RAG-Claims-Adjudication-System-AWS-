# **ACES: Agentic RAG Claims Adjudication System**


ACES is a production-grade, multi-agent RAG pipeline that automates auto-insurance claims adjudication on AWS. Built 100% via AWS CDK (zero console-created resources), it demonstrates how LLMs can safely operate in regulated financial environments when constrained by deterministic code.
Core Design Law: The model interprets; the code computes. The LLM identifies applicable policy clauses and exclusions, but Python strictly enforces arithmetic, payout limits, citation grounding, and hallucination checks. The model never invents a dollar figure.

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

**Tech Stack & Configuration**
1. **Orchestration**: AWS Step Functions (Standard) with X-Ray tracing.
2. **Compute**: 4 AWS Lambda functions in private VPC subnets (NAT egress).
3. **Data**: OpenSearch Serverless (VECTORSEARCH), DynamoDB (vendor fraud flags), S3 (KMS-encrypted claims & immutable audit trails).
4. **AI/ML**: Amazon Bedrock (Nova Pro for chat, Titan v2 for embeddings) + Bedrock Guardrails (PII anonymization).
5. **Security**: Private VPC, PrivateLink endpoints, KMS encryption, least-privilege IAM.

**The Four Deliverables**
1. **Infrastructure as Code**: Three CDK stacks (Network, Data, Compute). Zero console-created resources.
2. **The ACES Pipeline**: Ingests a claim_id, retrieves policy clauses, queries vendor status, and outputs a strict CoverageRecommendation JSON.
3. **Human-in-the-Loop (HITL)**: High-value (>$15k) or low-confidence claims pause the state machine. Reviewers approve/deny via SNS email or SQS, and the execution resumes. Unknown errors or timeouts fail-safe to DENY.
4. **Evaluation Harness**: A pytest suite of 50 deterministic scenarios (303 assertions) measuring system reliability against an isolated ground-truth dataset.

**Claim Lifecycle**
1.	Ingestion: Hard schema validation + OCR confidence gate (ocr.confidence < 0.85 or unreadable pages). 
2.	Retrieval: Policy-scoped hybrid search (BM25 + kNN) fused via Reciprocal Rank Fusion (top 6 clauses). 
3.	Evaluation: DynamoDB tool queries vendor status. Nova Pro (temp 0) selects clauses. Code computes payout = max(0, min(claimed, limit) - deductible). 
4.	Risk Gate: Payout > $15k, confidence < 0.8, non-APPROVED vendor, or OCR flag triggers requires_manual_review. 
5.	HITL: Pauses on a task token. SNS emails reviewer; SQS feeds CLI. Approve/deny resumes execution. 
6.	Audit: Writes immutable JSON to audit/{claim_id}/ for both the agent recommendation and the human decision.

**Baseline Evaluation Metrics**

Backed by a deterministic pytest harness (50 claims, 303 assertions) running end-to-end against the live deployment:
1.	Decision & Payout Exactness: 50/50 (Exact match to independent ground truth)
2.	Retrieval Recall@6: ≥ 95%
3.	Tool Execution Accuracy: 100.00% (DynamoDB vendor lookups)
4.	Hallucination Rate: 0.00% (Zero invented clauses, flags, or dollar amounts)

# **Failure Modes & Mitigations**
Building enterprise AI requires anticipating edge cases. ACES handles:

1.	Bad OCR / Corrupted Extraction 

a.	Detection: Ingestion gate enforces OCR_CONFIDENCE_THRESHOLD=0.85 and checks unreadable_pages. Hard schema validation (CLAIM_SCHEMA_INVALID).

b.	Handling: Low-confidence scans are never adjudicated silently. The claim is tagged OCR_LOW_CONFIDENCE and forced into human review (proven live with CLM-0900). Malformed documents fail loudly; no recommendation is written, signaling quarantine. 

c.	Operator Action: Rescan document, repair JSON, re-run claim ID.

2.	API Throttling (Bedrock / Lambda / OpenSearch)

a.	Step Functions Retries: Every Lambda task retries 3 times (2s interval, 2.0 backoff) on ThrottlingException, Lambda.TooManyRequestsException, and States.Timeout.

b.	Retriever Degradation: If OpenSearch kNN fails, the RetrieverFn falls back to BM25-only (degraded=true) instead of failing the claim. 

c.	Embedding Backoff: The dataset seeder retries Titan embed calls 5x with exponential backoff (1→16s).


4.	LLM Timeouts / Unresponsive Model

a.	Compute Limits: AgentFn Lambda timeout is 120s; Converse maxTokens=1200, temperature=0. 

b.	Fail-Safe Logic: Two-attempt schema self-correction. A second failure yields a fail-safe recommendation (confidence 0.0 → → LOW_CONFIDENCE → → human review). Never a silent wrong answer. 

c.	HITL Timeout: The state machine has a 2h ceiling. The HITL wait expires at exactly 1 hour → → catches States.Timeout → → routes to ExpirePath → → DENY with APPROVAL_TIMEOUT. (A missing human can never cause a payout).


# **Quick Start & Runbook**
 1. Deploy infrastructure
cdk deploy ACES-NetworkStack ACES-DataStack ACES-ComputeStack \
  -c approval_email=your@email.com

 2. Generate deterministic dataset & seed AWS
python scripts/generate_dataset.py
python scripts/setup_aws.py

 3. Run single claim or full regression
python scripts\run_claim.py CLM-0001
python scripts\run_claim.py --all --auto-review

 4. Manage Human-in-the-Loop
python scripts\review_claim.py --list
python scripts\review_claim.py CLM-0002 --approve --comment "verified"
 
 5. Run the evaluation harness
pytest tests/ -v -s
$env:ACES_EVAL_REUSE="1"; pytest tests/ -q

# **Repository Layout**

1. stacks/             # CDK stacks (Network, Data, Compute)
2. lambda_functions/   # ingestion/, retriever/, agent_logic/, hitl_callback/
3. scripts/            # generate_dataset.py, setup_aws.py, run_claim.py, review_claim.py, diagnose.py
4. tests/              # conftest.py, test_pipeline.py, test_retrieval.py, test_tools.py, test_hallucination.py
5. data/               # policies.json, vendors.json, claims/, expected/, eval_cache.json
