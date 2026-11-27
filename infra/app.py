#!/usr/bin/env python3
import os

import aws_cdk as cdk

from stacks.arca_stack import ArcaStack
from stacks.oidc_stack import ArcaOidcStack

app = cdk.App()

account = app.node.try_get_context("account") or os.getenv("CDK_DEFAULT_ACCOUNT")
region = app.node.try_get_context("region") or os.getenv("CDK_DEFAULT_REGION") or "eu-north-1"
stage = app.node.try_get_context("stage") or "prod"
domain_name = app.node.try_get_context("domain_name") or os.getenv("ARCA_DOMAIN_NAME")
certificate_arn = app.node.try_get_context("certificate_arn") or os.getenv("ARCA_CERTIFICATE_ARN")
github_repo = app.node.try_get_context("github_repo") or "hk1997/arca"

env = cdk.Environment(account=account, region=region)

ArcaStack(
    app,
    "ArcaStack",
    env=env,
    stage=stage,
    domain_name=domain_name,
    certificate_arn=certificate_arn,
)

ArcaOidcStack(
    app,
    "ArcaOidcStack",
    env=env,
    github_repo=github_repo,
)

app.synth()
