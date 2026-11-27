from aws_cdk import CfnOutput, Stack
from aws_cdk import aws_iam as iam
from constructs import Construct


class ArcaOidcStack(Stack):
    """Provisions passwordless GitHub Actions -> AWS OIDC deploy role."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        github_repo: str = "hk1997/arca",
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        provider = iam.OpenIdConnectProvider(
            self,
            "GitHubOidcProvider",
            url="https://token.actions.githubusercontent.com",
            client_ids=["sts.amazonaws.com"],
        )

        sub_claims = [
            f"repo:{github_repo}:ref:refs/heads/main",
            "repo:hk1997@24357957/arca@1474734007:ref:refs/heads/main",
        ]
        deploy_role = iam.Role(
            self,
            "ArcaGitHubDeployRole",
            role_name="arca-github-deploy-role",
            assumed_by=iam.FederatedPrincipal(
                federated=provider.open_id_connect_provider_arn,
                conditions={
                    "StringEquals": {
                        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                        "token.actions.githubusercontent.com:sub": sub_claims,
                    }
                },
                assume_role_action="sts:AssumeRoleWithWebIdentity",
            ),
            description=f"GitHub Actions OIDC deploy role scoped to {github_repo} main branch",
        )

        # Allow CDK deployments via bootstrapped CDK roles
        deploy_role.add_to_policy(
            iam.PolicyStatement(
                actions=["sts:AssumeRole"],
                resources=[f"arn:aws:iam::{self.account}:role/cdk-*"],
            )
        )

        # Allow reading stack outputs, CDK bootstrap version, S3 sync, and CloudFront invalidation
        deploy_role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "cloudformation:DescribeStacks",
                    "ssm:GetParameter",
                    "s3:ListBucket",
                    "s3:PutObject",
                    "s3:DeleteObject",
                    "cloudfront:CreateInvalidation",
                ],
                resources=["*"],
            )
        )

        CfnOutput(self, "GitHubDeployRoleArn", value=deploy_role.role_arn)
