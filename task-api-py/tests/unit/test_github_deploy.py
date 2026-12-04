import json
from pathlib import Path

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from task_api.github_deploy_stack import GitHubDeployStack


def _template() -> Template:
    context = json.loads(Path("cdk.json").read_text(encoding="utf-8")).get("context", {})
    app = cdk.App(context=context)
    stack = GitHubDeployStack(
        app,
        "GitHubDeployStack",
        env=cdk.Environment(account="123456789012", region="ap-northeast-1"),
        github_repository="your-name/sakusaku-cdk",
    )
    return Template.from_stack(stack)


def test_oidc_provider_is_github():
    _template().has_resource_properties(
        "AWS::IAM::OIDCProvider",
        {
            "Url": "https://token.actions.githubusercontent.com",
            "ClientIdList": ["sts.amazonaws.com"],
        },
    )


def test_deploy_role_restricts_repo_and_environment():
    _template().has_resource_properties(
        "AWS::IAM::Role",
        {
            "MaxSessionDuration": 3600,
            "AssumeRolePolicyDocument": {
                "Statement": [
                    Match.object_like(
                        {
                            "Condition": {
                                "StringEquals": {
                                    "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                                    "token.actions.githubusercontent.com:sub": "repo:your-name/sakusaku-cdk:environment:production",
                                }
                            }
                        }
                    )
                ]
            },
        },
    )


def test_deploy_role_assumes_only_cdk_bootstrap_roles():
    _template().has_resource_properties(
        "AWS::IAM::Policy",
        {
            "PolicyDocument": {
                "Statement": [
                    {
                        "Action": "sts:AssumeRole",
                        "Effect": "Allow",
                        "Resource": "arn:aws:iam::123456789012:role/cdk-hnb659fds-*-123456789012-ap-northeast-1",
                    }
                ]
            }
        },
    )
