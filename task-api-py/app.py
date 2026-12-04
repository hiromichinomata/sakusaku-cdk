#!/usr/bin/env python3
import aws_cdk as cdk
from cdk_nag import AwsSolutionsChecks

from task_api.aspects import LogRetentionChecker
from task_api.config import load_config
from task_api.github_deploy_stack import GitHubDeployStack
from task_api.task_api_stack import TaskApiStack
from task_api.task_data_stack import TaskDataStack

app = cdk.App()
config = load_config(app.node.try_get_context("env") or "dev")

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

cdk.Tags.of(app).add("project", "task-api")
cdk.Tags.of(app).add("environment", config.env_name)
cdk.Aspects.of(app).add(LogRetentionChecker())
cdk.Validations.of(app).add_plugins(AwsSolutionsChecks(app))

app.synth()
