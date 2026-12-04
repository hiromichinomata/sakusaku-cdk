import aws_cdk as cdk
from aws_cdk import aws_iam as iam
from constructs import Construct


class GitHubDeployStack(cdk.Stack):
    """GitHub Actions から OIDC で本番デプロイするためのロールを作るスタック"""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        github_repository: str,
        environment_name: str = "production",
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        provider = iam.OidcProviderNative(
            self,
            "GitHubOidcProvider",
            url="https://token.actions.githubusercontent.com",
            oidc_provider_name="token.actions.githubusercontent.com",
            client_ids=["sts.amazonaws.com"],
        )

        deploy_role = iam.Role(
            self,
            "DeployRole",
            assumed_by=iam.WebIdentityPrincipal(
                provider.oidc_provider_arn,
                {
                    "StringEquals": {
                        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                        "token.actions.githubusercontent.com:sub": f"repo:{github_repository}:environment:{environment_name}",
                    }
                },
            ),
            max_session_duration=cdk.Duration.hours(1),
        )
        deploy_role.add_to_policy(
            iam.PolicyStatement(
                actions=["sts:AssumeRole"],
                resources=[
                    f"arn:{self.partition}:iam::{self.account}:role/cdk-hnb659fds-*-{self.account}-{self.region}"
                ],
            )
        )
        cdk.Validations.of(deploy_role).acknowledge(
            cdk.Acknowledgment(
                id=f"AwsSolutions::AwsSolutions-IAM5[Resource::arn:aws:iam::{self.account}:role/cdk-hnb659fds-*-{self.account}-{self.region}]",
                reason="CDK bootstrap が作る5つのロール（deploy・file・image・lookup・cfn-exec）だけに絞っている",
            )
        )

        cdk.CfnOutput(self, "DeployRoleArn", value=deploy_role.role_arn)
