# **ACES: Agentic RAG Claims Adjudication System**


ACES is a production-grade, multi-agent RAG pipeline that automates auto-insurance claims adjudication. Built entirely via AWS CDK, it demonstrates how LLMs can safely operate in highly regulated financial environments when constrained by deterministic code.

**Core Philosophy**: The model interprets; the code computes. The LLM identifies applicable policy clauses and exclusions, but Python strictly enforces arithmetic, payout limits, and hallucination checks. The model never invents a dollar figure.

**Architecture**
1. **Orchestration**: AWS Step Functions (with WAIT_FOR_TASK_TOKEN callbacks).
2. **Compute**: AWS Lambda (ingestion, hybrid retrieval, agentic evaluation, HITL resolution).
3. **Data**: OpenSearch Serverless (hybrid BM25+kNN via Reciprocal Rank Fusion), DynamoDB (vendor status), S3 (claims & immutable audit trails).
4. **AI/ML**: Amazon Bedrock (Nova Pro for chat, Titan v2 for embeddings) + Bedrock Guardrails (PII anonymization).
5. **Security**: Private VPC, PrivateLink endpoints, KMS encryption, least-privilege IAM.

**The Four Deliverables**
1. **Infrastructure as Code**: Three CDK stacks (Network, Data, Compute). Zero console-created resources.
2. **The ACES Pipeline**: Ingests a claim_id, retrieves policy clauses, queries vendor status, and outputs a strict CoverageRecommendation JSON.
3. **Human-in-the-Loop (HITL)**: High-value (>$15k) or low-confidence claims pause the state machine. Reviewers approve/deny via SNS email or SQS, and the execution resumes. Unknown errors or timeouts fail-safe to DENY.
4. **Evaluation Harness**: A pytest suite of 50 deterministic scenarios (303 assertions) measuring system reliability against an isolated ground-truth dataset.

**Baseline Evaluation Metrics**
1.	 Retrieval Recall@6: ≥ 95% 
2.	 Tool Execution Accuracy: 100% (DynamoDB vendor lookups) 
3.	 Hallucination Rate: 0% (Zero invented clauses or dollar amounts)

# **Quick Start**

 1. Deploy infrastructure
cdk deploy ACES-NetworkStack ACES-DataStack ACES-ComputeStack \
  -c approval_email=your@email.com

 2. Generate deterministic dataset & seed AWS
python scripts/generate_dataset.py
python scripts/setup_aws.py

 3. Run the evaluation harness
pytest tests/ -v -s

 4. Iterate instantly using the local evaluation cache
$env:ACES_EVAL_REUSE="1"; pytest tests/ -q

# **Failure Modes & Mitigations**
Building enterprise AI requires anticipating edge cases. ACES handles:
 1.	**Model Idle-Gating**: Fallback to active inference profiles if a foundation model is deprecated.
 2.	**AOSS No-Op Updates**: Data access policies structured to avoid CloudFormation byte-identical rejection.
 3.	**SQS Visibility Timeouts**: Reviewer scripts normalize .$ JsonPath suffixes and manage receipt handles to prevent token loss.
