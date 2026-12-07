from pathlib import Path

from aws_cdk import (
    CfnOutput,
    Duration,
    Fn,
    RemovalPolicy,
    Stack,
)
from aws_cdk import aws_apigatewayv2 as apigwv2
from aws_cdk import aws_apigatewayv2_authorizers as authorizers
from aws_cdk import aws_apigatewayv2_integrations as integrations
from aws_cdk import aws_certificatemanager as acm
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_lambda as _lambda
from aws_cdk import aws_s3 as s3
from constructs import Construct

REPO_ROOT = Path(__file__).resolve().parents[2]
LAMBDA_BUNDLE_DIR = REPO_ROOT / "backend" / ".build"
LAMBDA_FALLBACK_DIR = REPO_ROOT / "backend"


class ArcaStack(Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        stage: str = "prod",
        domain_name: str | None = None,
        certificate_arn: str | None = None,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        is_prod = stage == "prod"
        removal_policy = RemovalPolicy.RETAIN if is_prod else RemovalPolicy.DESTROY

        # ── 1. DynamoDB Single Table (Data + TTL Cache) ────────────────────────
        table = dynamodb.Table(
            self,
            "ArcaTable",
            table_name=f"arca-{stage}-table",
            partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="sk", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="ttl",
            point_in_time_recovery=is_prod,
            removal_policy=removal_policy,
        )

        table.add_global_secondary_index(
            index_name="GSI1",
            partition_key=dynamodb.Attribute(name="gsi1pk", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="gsi1sk", type=dynamodb.AttributeType.STRING),
            projection_type=dynamodb.ProjectionType.ALL,
        )

        # ── 2. Cognito User Pool (Auth) ────────────────────────────────────────
        user_pool = cognito.UserPool(
            self,
            "ArcaUserPool",
            user_pool_name=f"arca-{stage}-users",
            self_sign_up_enabled=True,
            sign_in_aliases=cognito.SignInAliases(email=True),
            auto_verify=cognito.AutoVerifiedAttrs(email=True),
            password_policy=cognito.PasswordPolicy(
                min_length=8,
                require_lowercase=True,
                require_uppercase=True,
                require_digits=True,
                require_symbols=False,
            ),
            account_recovery=cognito.AccountRecovery.EMAIL_ONLY,
            removal_policy=removal_policy,
        )

        user_pool_client = user_pool.add_client(
            "ArcaWebClient",
            user_pool_client_name=f"arca-{stage}-web",
            auth_flows=cognito.AuthFlow(user_srp=True, user_password=True),
            generate_secret=False,
            prevent_user_existence_errors=True,
        )

        # Enable passwordless Email OTP (Cognito Essentials USER_AUTH choice flow)
        cfn_pool = user_pool.node.default_child
        if cfn_pool is not None:
            cfn_pool.add_property_override("UserPoolTier", "ESSENTIALS")
            cfn_pool.add_property_override(
                "Policies.SignInPolicy",
                {"AllowedFirstAuthFactors": ["PASSWORD", "EMAIL_OTP"]},
            )

        cfn_client = user_pool_client.node.default_child
        if cfn_client is not None:
            cfn_client.add_property_override(
                "ExplicitAuthFlows",
                [
                    "ALLOW_USER_AUTH",
                    "ALLOW_USER_PASSWORD_AUTH",
                    "ALLOW_USER_SRP_AUTH",
                    "ALLOW_REFRESH_TOKEN_AUTH",
                ],
            )

        # ── 3. Python 3.12 ARM64 Lambdas (API + Scheduled Automations) ─────────
        code_path = LAMBDA_BUNDLE_DIR if LAMBDA_BUNDLE_DIR.exists() else LAMBDA_FALLBACK_DIR
        shared_env = {
            "APP_ENV": stage,
            "TABLE_NAME": table.table_name,
        }
        # ── 3b. Private Media Bucket (WhatsApp photos, receipts, attachments) ──
        media_bucket = s3.Bucket(
            self,
            "ArcaMediaBucket",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.RETAIN,
        )

        api_env = {
            **shared_env,
            "COGNITO_USER_POOL_ID": user_pool.user_pool_id,
            "COGNITO_CLIENT_ID": user_pool_client.user_pool_client_id,
            "PUBLIC_BASE_URL": f"https://{domain_name}" if domain_name else "",
            "MEDIA_BUCKET_NAME": media_bucket.bucket_name,
        }

        api_fn = _lambda.Function(
            self,
            "ArcaApiFn",
            function_name=f"arca-{stage}-api",
            runtime=_lambda.Runtime.PYTHON_3_12,
            architecture=_lambda.Architecture.ARM_64,
            handler="app.main.handler",
            code=_lambda.Code.from_asset(str(code_path)),
            memory_size=1024,
            timeout=Duration.seconds(30),
            environment=api_env,
        )
        table.grant_read_write_data(api_fn)
        media_bucket.grant_read_write(api_fn)

        cron_fn = _lambda.Function(
            self,
            "ArcaCronFn",
            function_name=f"arca-{stage}-cron",
            runtime=_lambda.Runtime.PYTHON_3_12,
            architecture=_lambda.Architecture.ARM_64,
            handler="app.jobs.scheduler.handler",
            code=_lambda.Code.from_asset(str(code_path)),
            memory_size=256,
            timeout=Duration.seconds(60),
            environment=shared_env,
        )
        table.grant_read_write_data(cron_fn)

        # Nightly Net Worth Snapshot (23:59 UTC daily)
        events.Rule(
            self,
            "ArcaNightlySnapshotRule",
            rule_name=f"arca-{stage}-nightly-snapshot",
            schedule=events.Schedule.cron(minute="59", hour="23"),
            targets=[
                targets.LambdaFunction(
                    cron_fn,
                    event=events.RuleTargetInput.from_object({"job": "nightly_snapshot"}),
                )
            ],
        )

        # Daily Wisdom Hatch Portfolio Tracker Sync (07:00 UTC daily)
        events.Rule(
            self,
            "ArcaWisdomHatchSyncRule",
            rule_name=f"arca-{stage}-wisdomhatch-sync",
            schedule=events.Schedule.cron(minute="0", hour="7"),
            targets=[
                targets.LambdaFunction(
                    cron_fn,
                    event=events.RuleTargetInput.from_object({"job": "wisdomhatch_sync"}),
                )
            ],
        )

        # Monthly Wealth & Spend Digest (1st of month, 09:00 UTC)
        events.Rule(
            self,
            "ArcaMonthlyDigestRule",
            rule_name=f"arca-{stage}-monthly-digest",
            schedule=events.Schedule.cron(minute="0", hour="9", day="1"),
            targets=[
                targets.LambdaFunction(
                    cron_fn,
                    event=events.RuleTargetInput.from_object({"job": "monthly_digest"}),
                )
            ],
        )

        # ── 4. HTTP API Gateway + Cognito JWT Authorizer ───────────────────────
        http_api = apigwv2.HttpApi(
            self,
            "ArcaHttpApi",
            api_name=f"arca-{stage}-http-api",
        )
        # Guard Lambda's 10-concurrency cap from bots/scanners hitting public /oauth or /mcp
        if http_api.default_stage is not None:
            cfn_stage = http_api.default_stage.node.default_child
            if cfn_stage is not None:
                cfn_stage.add_property_override(
                    "DefaultRouteSettings",
                    {"ThrottlingRateLimit": 5, "ThrottlingBurstLimit": 10},
                )

        api_integration = integrations.HttpLambdaIntegration("ArcaApiIntegration", api_fn)
        jwt_authorizer = authorizers.HttpUserPoolAuthorizer(
            "ArcaCognitoAuthorizer",
            user_pool,
            user_pool_clients=[user_pool_client],
        )

        # Public health check
        http_api.add_routes(
            path="/api/health",
            methods=[apigwv2.HttpMethod.GET],
            integration=api_integration,
        )

        # Authenticated API routes (Web app via Cognito JWT)
        http_api.add_routes(
            path="/api/v1/{proxy+}",
            methods=[apigwv2.HttpMethod.ANY],
            integration=api_integration,
            authorizer=jwt_authorizer,
        )

        # Personal API Key routes (MCP / Gemini CLI / Shortcuts — SHA-256 key verified in FastAPI)
        http_api.add_routes(
            path="/api/key/v1/{proxy+}",
            methods=[apigwv2.HttpMethod.ANY],
            integration=api_integration,
        )

        # Remote Streamable HTTP MCP + OAuth 2.1 Discovery/DCR/Auth routes (Gemini/Claude/ChatGPT)
        http_api.add_routes(
            path="/.well-known/{proxy+}",
            methods=[apigwv2.HttpMethod.GET, apigwv2.HttpMethod.OPTIONS],
            integration=api_integration,
        )
        http_api.add_routes(
            path="/oauth/{proxy+}",
            methods=[
                apigwv2.HttpMethod.GET,
                apigwv2.HttpMethod.POST,
                apigwv2.HttpMethod.OPTIONS,
            ],
            integration=api_integration,
        )
        http_api.add_routes(
            path="/mcp",
            methods=[
                apigwv2.HttpMethod.GET,
                apigwv2.HttpMethod.POST,
                apigwv2.HttpMethod.DELETE,
                apigwv2.HttpMethod.OPTIONS,
            ],
            integration=api_integration,
        )
        http_api.add_routes(
            path="/mcp/{proxy+}",
            methods=[
                apigwv2.HttpMethod.GET,
                apigwv2.HttpMethod.POST,
                apigwv2.HttpMethod.DELETE,
                apigwv2.HttpMethod.OPTIONS,
            ],
            integration=api_integration,
        )

        # Signed Webhook routes (Meta WhatsApp Cloud API — HMAC-SHA256 verified in FastAPI)
        http_api.add_routes(
            path="/webhooks/{proxy+}",
            methods=[
                apigwv2.HttpMethod.GET,
                apigwv2.HttpMethod.POST,
            ],
            integration=api_integration,
        )

        # ── 5. S3 Frontend Bucket + CloudFront (Single HTTPS Origin) ───────────
        frontend_bucket = s3.Bucket(
            self,
            "ArcaFrontendBucket",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )

        api_domain = Fn.select(2, Fn.split("/", http_api.url or ""))

        distribution_kwargs: dict = {}
        if domain_name and certificate_arn:
            distribution_kwargs["domain_names"] = [domain_name]
            distribution_kwargs["certificate"] = acm.Certificate.from_certificate_arn(
                self, "ArcaCustomCert", certificate_arn
            )

        api_origin = origins.HttpOrigin(api_domain)

        def _api_behavior() -> cloudfront.BehaviorOptions:
            return cloudfront.BehaviorOptions(
                origin=api_origin,
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,
                cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
                origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
            )

        distribution = cloudfront.Distribution(
            self,
            "ArcaDistribution",
            default_root_object="index.html",
            price_class=cloudfront.PriceClass.PRICE_CLASS_100,
            default_behavior=cloudfront.BehaviorOptions(
                origin=origins.S3BucketOrigin.with_origin_access_control(frontend_bucket),
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                cache_policy=cloudfront.CachePolicy.CACHING_OPTIMIZED,
            ),
            additional_behaviors={
                "/api/*": _api_behavior(),
                "/.well-known/*": _api_behavior(),
                "/oauth/*": _api_behavior(),
                "/mcp": _api_behavior(),
                "/mcp/*": _api_behavior(),
                "/webhooks/*": _api_behavior(),
            },
            error_responses=[
                cloudfront.ErrorResponse(
                    http_status=403,
                    response_http_status=200,
                    response_page_path="/index.html",
                    ttl=Duration.seconds(0),
                ),
                cloudfront.ErrorResponse(
                    http_status=404,
                    response_http_status=200,
                    response_page_path="/index.html",
                    ttl=Duration.seconds(0),
                ),
            ],
            **distribution_kwargs,
        )

        # ── 6. Stack Outputs (Consumed by GitHub Actions Deploy) ───────────────
        CfnOutput(
            self,
            "CloudFrontUrl",
            value=f"https://{domain_name}" if domain_name else f"https://{distribution.domain_name}",
        )
        CfnOutput(self, "CloudFrontDomainName", value=distribution.domain_name)
        CfnOutput(self, "DistributionId", value=distribution.distribution_id)
        CfnOutput(self, "FrontendBucketName", value=frontend_bucket.bucket_name)
        CfnOutput(self, "MediaBucketName", value=media_bucket.bucket_name)
        CfnOutput(self, "ApiUrl", value=http_api.url or "")
        CfnOutput(self, "TableName", value=table.table_name)
        CfnOutput(self, "UserPoolId", value=user_pool.user_pool_id)
        CfnOutput(self, "UserPoolClientId", value=user_pool_client.user_pool_client_id)
