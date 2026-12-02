from aws_cdk import (
    Stack,
    aws_ec2 as ec2,
    aws_kms as kms,
    RemovalPolicy
)
from constructs import Construct

class NetworkStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # 1. KMS Key for Encryption at Rest
        self.kms_key = kms.Key(self, "ACESKmsKey",
            enable_key_rotation=True,
            removal_policy=RemovalPolicy.DESTROY # Use RETAIN for prod
        )

        # 2. VPC with Private Subnets for Compute
        self.vpc = ec2.Vpc(self, "ACESVpc",
            max_azs=2,
            subnet_configuration=[
                ec2.SubnetConfiguration(name="Public", subnet_type=ec2.SubnetType.PUBLIC, cidr_mask=24),
                ec2.SubnetConfiguration(name="Private", subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS, cidr_mask=24)
            ]
        )

        # 3. VPC Endpoints (PrivateLink) for Security & Cost Reduction
        # Gateway Endpoints (Free)
        ec2.GatewayVpcEndpoint(self, "S3Endpoint", vpc=self.vpc, service=ec2.GatewayVpcEndpointAwsService.S3)
        ec2.GatewayVpcEndpoint(self, "DynamoDBEndpoint", vpc=self.vpc, service=ec2.GatewayVpcEndpointAwsService.DYNAMODB)

        # Interface Endpoints (Costs money, but keeps traffic off public internet)
        interface_endpoints = [
            "bedrock", "bedrock-runtime", "lambda", "states", "logs", "ecr.dkr", "ecr.api"
        ]
        for service in interface_endpoints:
            ec2.InterfaceVpcEndpoint(self, f"{service.replace('.', '')}Endpoint",
                vpc=self.vpc,
                service=ec2.InterfaceVpcEndpointAwsService(service),
                private_dns_enabled=True
            )