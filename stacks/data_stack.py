from aws_cdk import (
    Stack,
    CfnOutput,
    aws_s3 as s3,
    aws_dynamodb as dynamodb,
    aws_opensearchserverless as oss,
    RemovalPolicy
)
from constructs import Construct


class DataStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, vpc, kms_key, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # 1. S3 Bucket for Claims & Artifacts
        self.claims_bucket = s3.Bucket(self, "ClaimsBucket",
            encryption=s3.BucketEncryption.KMS,
            encryption_key=kms_key,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True
        )

        # 2. DynamoDB for Vendor/Vehicle DB
        self.vendor_table = dynamodb.Table(self, "VendorTable",
            partition_key=dynamodb.Attribute(name="vendor_id", type=dynamodb.AttributeType.STRING),
            encryption=dynamodb.TableEncryption.CUSTOMER_MANAGED,
            encryption_key=kms_key,
            removal_policy=RemovalPolicy.DESTROY
        )

        # 3. OpenSearch Serverless (strict creation order)
        collection_name = "aces-policy-index"

        enc_policy = oss.CfnSecurityPolicy(self, "EncryptionPolicy",
            name=f"{collection_name}-enc",
            type="encryption",
            policy='{"Rules":[{"ResourceType":"collection","Resource":["collection/' + collection_name + '"]}],"AWSOwnedKey":true}'
        )

        net_policy = oss.CfnSecurityPolicy(self, "NetworkPolicy",
            name=f"{collection_name}-net",
            type="network",
            policy='[{"Rules":[{"ResourceType":"collection","Resource":["collection/' + collection_name + '"]}, {"ResourceType":"dashboard","Resource":["collection/' + collection_name + '"]}],"AllowFromPublic":true}]'
        )

        self.collection = oss.CfnCollection(self, "PolicyCollection",
            name=collection_name,
            type="VECTORSEARCH",
            description="ACES Policy Document Index"
        )
        self.collection.add_dependency(enc_policy)
        self.collection.add_dependency(net_policy)

        # Permission lives INSIDE each rule; index/* covers the aces-clauses index
        data_policy = oss.CfnAccessPolicy(self, "DataAccessPolicy",
            name=f"{collection_name}-data",
            type="data",
            policy='[{"Rules":[{"ResourceType":"index","Resource":["index/' + collection_name + '/*"],"Permission":["aoss:*"]}, {"ResourceType":"collection","Resource":["collection/' + collection_name + '"],"Permission":["aoss:*"]}],"Principal":["arn:aws:iam::' + self.account + ':root"]}]'
        )
        data_policy.add_dependency(self.collection)

        # 4. Clean outputs for the setup/run scripts
        CfnOutput(self, "ClaimsBucketName", value=self.claims_bucket.bucket_name)
        CfnOutput(self, "VendorTableName", value=self.vendor_table.table_name)
        CfnOutput(self, "AossEndpoint", value=self.collection.attr_collection_endpoint)