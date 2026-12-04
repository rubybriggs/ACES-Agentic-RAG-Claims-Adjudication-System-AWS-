from aws_cdk import (
    Stack, CfnOutput, Duration,
    aws_lambda as _lambda, aws_ec2 as ec2, aws_iam as iam,
    aws_stepfunctions as sfn, aws_stepfunctions_tasks as tasks,
    aws_sns as sns, aws_sns_subscriptions as subs, aws_sqs as sqs,
    aws_bedrock as bedrock,
)
from constructs import Construct

CHAT_MODEL_ID = "us.amazon.nova-pro-v1:0"
CHAT_FOUNDATION_ARN = "arn:aws:bedrock:*::foundation-model/amazon.nova-pro-v1:0"
EMBED_MODEL_ID = "amazon.titan-embed-text-v2:0"
INDEX_NAME = "aces-clauses"
PRIVATE_SUBNETS = ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS)


class ComputeStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, vpc, kms_key,
                 claims_bucket, vendor_table, collection, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        review_queue = sqs.Queue(self, "ReviewQueue", retention_period=Duration.days(4))
        self.hitl_topic = sns.Topic(self, "HITLTopic", display_name="ACES Claim Approvals")
        self.hitl_topic.add_subscription(subs.SqsSubscription(review_queue))
        approval_email = self.node.try_get_context("approval_email")
        if approval_email:
            self.hitl_topic.add_subscription(subs.EmailSubscription(approval_email))

        self.guardrail = bedrock.CfnGuardrail(self, "ACESGuardrail",
            name="aces-financial-guardrail",
            blocked_input_messaging="Input blocked by ACES policy guardrail.",
            blocked_outputs_messaging="Output blocked by ACES policy guardrail.",
            content_policy_config={"filtersConfig": [
                {"type": "SEXUAL", "inputStrength": "HIGH", "outputStrength": "HIGH"},
                {"type": "VIOLENCE", "inputStrength": "HIGH", "outputStrength": "HIGH"},
                {"type": "PROMPT_ATTACK", "inputStrength": "HIGH", "outputStrength": "NONE"},
            ]},
            sensitive_information_policy_config={"piiEntitiesConfig": [
                {"type": "US_SOCIAL_SECURITY_NUMBER", "action": "ANONYMIZE"},
                {"type": "US_BANK_ACCOUNT_NUMBER", "action": "ANONYMIZE"},
                {"type": "CREDIT_DEBIT_CARD_NUMBER", "action": "ANONYMIZE"},
                {"type": "DRIVER_ID", "action": "ANONYMIZE"},
            ]},
        )

        ingestion_fn = _lambda.Function(self, "IngestionFn",
            runtime=_lambda.Runtime.PYTHON_3_11, handler="index.handler",
            code=_lambda.Code.from_asset("lambda_functions/ingestion"),
            vpc=vpc, vpc_subnets=PRIVATE_SUBNETS,
            timeout=Duration.seconds(30), memory_size=512,
            environment={"BUCKET_NAME": claims_bucket.bucket_name,
                         "OCR_CONFIDENCE_THRESHOLD": "0.85"})
        claims_bucket.grant_read(ingestion_fn)

        retriever_fn = _lambda.Function(self, "RetrieverFn",
            runtime=_lambda.Runtime.PYTHON_3_11, handler="index.handler",
            code=_lambda.Code.from_asset("lambda_functions/retriever"),
            vpc=vpc, vpc_subnets=PRIVATE_SUBNETS,
            timeout=Duration.seconds(60), memory_size=1024,
            environment={"OPENSEARCH_ENDPOINT": collection.attr_collection_endpoint,
                         "INDEX_NAME": INDEX_NAME, "EMBED_MODEL_ID": EMBED_MODEL_ID})
        retriever_fn.add_to_role_policy(iam.PolicyStatement(
            actions=["aoss:APIAccessAll"], resources=[collection.attr_arn]))
        retriever_fn.add_to_role_policy(iam.PolicyStatement(
            actions=["bedrock:InvokeModel"],
            resources=[f"arn:aws:bedrock:{self.region}::foundation-model/{EMBED_MODEL_ID}"]))

        agent_fn = _lambda.Function(self, "AgentFn",
            runtime=_lambda.Runtime.PYTHON_3_11, handler="index.handler",
            code=_lambda.Code.from_asset("lambda_functions/agent_logic"),
            vpc=vpc, vpc_subnets=PRIVATE_SUBNETS,
            timeout=Duration.seconds(120), memory_size=1024,
            environment={"BUCKET_NAME": claims_bucket.bucket_name,
                         "DYNAMODB_TABLE": vendor_table.table_name,
                         "BEDROCK_MODEL": CHAT_MODEL_ID,
                         "GUARDRAIL_ID": self.guardrail.attr_guardrail_id,
                         "GUARDRAIL_VERSION": "DRAFT",
                         "MANUAL_REVIEW_THRESHOLD": "15000",
                         "CONFIDENCE_THRESHOLD": "0.8"})
        vendor_table.grant_read_data(agent_fn)
        claims_bucket.grant_read_write(agent_fn)
        agent_fn.add_to_role_policy(iam.PolicyStatement(
            actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
            resources=[f"arn:aws:bedrock:{self.region}:{self.account}:inference-profile/{CHAT_MODEL_ID}",
                       CHAT_FOUNDATION_ARN]))
        agent_fn.add_to_role_policy(iam.PolicyStatement(
            actions=["bedrock:ApplyGuardrail"], resources=[self.guardrail.attr_guardrail_arn]))

        # NEW: applies the human decision in Python (fail-safe), writes audit
        apply_fn = _lambda.Function(self, "ApplyDecisionFn",
            runtime=_lambda.Runtime.PYTHON_3_11, handler="index.handler",
            code=_lambda.Code.from_asset("lambda_functions/hitl_callback"),
            vpc=vpc, vpc_subnets=PRIVATE_SUBNETS,
            timeout=Duration.seconds(30), memory_size=512,
            environment={"BUCKET_NAME": claims_bucket.bucket_name})
        claims_bucket.grant_read_write(apply_fn)

        retry = dict(errors=["Lambda.ServiceException", "Lambda.AWSLambdaException",
                             "Lambda.SdkClientException", "Lambda.TooManyRequestsException",
                             "States.Timeout", "ThrottlingException"],
                     interval=Duration.seconds(2), max_attempts=3, backoff_rate=2.0)

        load_claim = tasks.LambdaInvoke(self, "LoadClaim", lambda_function=ingestion_fn,
            payload=sfn.TaskInput.from_object({"claim_id.$": "$.claim_id"}), result_path="$.load")
        load_claim.add_retry(**retry)
        retrieve = tasks.LambdaInvoke(self, "RetrieveClauses", lambda_function=retriever_fn,
            payload=sfn.TaskInput.from_object({"claim.$": "$.load.Payload.claim"}), result_path="$.retrieval")
        retrieve.add_retry(**retry)
        evaluate = tasks.LambdaInvoke(self, "EvaluateCoverage", lambda_function=agent_fn,
            payload=sfn.TaskInput.from_object({"claim.$": "$.load.Payload.claim",
                                               "clauses.$": "$.retrieval.Payload.clauses"}),
            result_path="$.recommendation")
        evaluate.add_retry(**retry)

        # --- HITL callback: pause until a human responds ---------------------
        wait_approval = tasks.SnsPublish(self, "WaitForApproval",
            topic=self.hitl_topic,
            integration_pattern=sfn.IntegrationPattern.WAIT_FOR_TASK_TOKEN,
            message=sfn.TaskInput.from_object({
                "notice": "ACES approval required",
                "claim_id.$": "$.claim_id",
                "task_token.$": sfn.JsonPath.task_token,
                "recommendation.$": "$.recommendation.Payload",
            }),
            result_path="$.approval",
            task_timeout=sfn.Timeout.duration(Duration.hours(1)))

        apply_task = tasks.LambdaInvoke(self, "ApplyDecision",
            lambda_function=apply_fn, output_path="$.Payload")

        approve_pass = sfn.Pass(self, "ApprovePath", parameters={"decision_input": {
            "action": "APPROVE", "recommendation.$": "$.recommendation.Payload",
            "approval.$": "$.approval"}}).next(apply_task)
        deny_pass = sfn.Pass(self, "DenyPath", parameters={"decision_input": {
            "action": "DENY", "recommendation.$": "$.recommendation.Payload",
            "cause.$": "$.approval_error.Cause"}}).next(apply_task)
        expire_pass = sfn.Pass(self, "ExpirePath", parameters={"decision_input": {
            "action": "EXPIRE", "recommendation.$": "$.recommendation.Payload"}}).next(apply_task)

        wait_approval.add_catch(deny_pass, errors=["ReviewDenied"], result_path="$.approval_error")
        wait_approval.add_catch(expire_pass, errors=["States.Timeout"], result_path="$.approval_error")
        wait_approval.add_catch(expire_pass, errors=["States.ALL"], result_path="$.approval_error")
        wait_approval.next(approve_pass)

        final = sfn.Pass(self, "FormatOutput",
            parameters={"recommendation.$": "$.recommendation.Payload"},
            output_path="$.recommendation")

        choice = sfn.Choice(self, "NeedsHumanReview")
        choice.when(sfn.Condition.boolean_equals("$.recommendation.Payload.requires_manual_review", True),
                    wait_approval)
        choice.otherwise(final)

        definition = load_claim.next(retrieve).next(evaluate).next(choice)
        self.state_machine = sfn.StateMachine(self, "ACESStateMachine",
            definition_body=sfn.DefinitionBody.from_chainable(definition),
            timeout=Duration.hours(2), tracing_enabled=True)

        CfnOutput(self, "StateMachineArn", value=self.state_machine.state_machine_arn)
        CfnOutput(self, "ReviewQueueUrl", value=review_queue.queue_url)