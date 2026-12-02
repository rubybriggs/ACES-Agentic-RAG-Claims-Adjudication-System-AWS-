#!/usr/bin/env python3
import aws_cdk as cdk
from stacks.network_stack import NetworkStack
from stacks.data_stack import DataStack
from stacks.compute_stack import ComputeStack

app = cdk.App()

env = cdk.Environment(account="592444418608", region="us-east-1")

net_stack = NetworkStack(app, "ACES-NetworkStack", env=env)
data_stack = DataStack(app, "ACES-DataStack", vpc=net_stack.vpc, kms_key=net_stack.kms_key, env=env)
compute_stack = ComputeStack(app, "ACES-ComputeStack", 
                             vpc=net_stack.vpc, kms_key=net_stack.kms_key, 
                             claims_bucket=data_stack.claims_bucket, 
                             vendor_table=data_stack.vendor_table,
                             collection=data_stack.collection, env=env)

app.synth()