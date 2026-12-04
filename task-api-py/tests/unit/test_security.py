import json
from pathlib import Path

import aws_cdk as cdk
import pytest
from aws_cdk import aws_logs as logs
from aws_cdk.assertions import Annotations, Match
from cdk_nag import AwsSolutionsChecks

from task_api.aspects import LogRetentionChecker
from task_api.config import load_config
from task_api.github_deploy_stack import GitHubDeployStack
from task_api.task_api_stack import TaskApiStack
from task_api.task_data_stack import TaskDataStack


def _app_with_checks(env_name: str) -> cdk.App:
    context = json.loads(Path("cdk.json").read_text(encoding="utf-8")).get("context", {})
    app = cdk.App(context=context)
    config = load_config(env_name)
    data = TaskDataStack(app, "TaskDataStack", env=config.env, config=config)
    TaskApiStack(
        app,
        "TaskApiStack",
        env=config.env,
        config=config,
        table=data.table,
        attachments=data.attachments,
    )
    if config.github_repository:
        GitHubDeployStack(
            app,
            "GitHubDeployStack",
            env=config.env,
            github_repository=config.github_repository,
        )
    cdk.Aspects.of(app).add(LogRetentionChecker())
    cdk.Validations.of(app).add_plugins(AwsSolutionsChecks(app))
    return app


@pytest.mark.parametrize("env_name", ["dev", "prod"])
def test_no_cdk_nag_errors(env_name: str):
    _app_with_checks(env_name).synth()


def test_infinite_log_retention_is_rejected_by_aspect():
    app = cdk.App()
    stack = cdk.Stack(app, "Stack")
    logs.LogGroup(stack, "Logs", retention=logs.RetentionDays.INFINITE)
    cdk.Aspects.of(app).add(LogRetentionChecker())
    app.synth()
    Annotations.from_stack(stack).has_error(
        "/Stack/Logs/Resource", Match.string_like_regexp("期限なし")
    )
