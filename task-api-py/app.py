#!/usr/bin/env python3
import aws_cdk as cdk

from task_api.task_api_stack import TaskApiStack

app = cdk.App()
TaskApiStack(
    app,
    "TaskApiStack",
    # AWS Emulator のアカウントとリージョン
    env=cdk.Environment(account="000000000000", region="us-east-1"),
)

app.synth()
