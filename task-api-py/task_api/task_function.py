import aws_cdk as cdk
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from constructs import Construct


class TaskFunction(lambda_.Function):
    """タスク API の Lambda 関数。本書で決めた初期値を入れた Function"""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        handler: str,
        code: lambda_.Code | None = None,
        runtime: lambda_.Runtime = lambda_.Runtime.PYTHON_3_13,
        memory_size: int = 256,
        timeout: cdk.Duration | None = None,
        logging_format: lambda_.LoggingFormat = lambda_.LoggingFormat.JSON,
        log_group: logs.ILogGroup | None = None,
        role: iam.IRole | None = None,
        **kwargs,
    ) -> None:
        if log_group is None:
            log_group = logs.LogGroup(
                scope,
                f"{construct_id}Logs",
                retention=logs.RetentionDays.ONE_MONTH,
                removal_policy=cdk.RemovalPolicy.DESTROY,
            )
        if role is None:
            role = iam.Role(
                scope,
                f"{construct_id}Role",
                assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
            )
            log_group.grant_write(role)
        super().__init__(
            scope,
            construct_id,
            handler=handler,
            code=code or lambda_.Code.from_asset("lambda"),
            runtime=runtime,
            memory_size=memory_size,
            timeout=timeout or cdk.Duration.seconds(10),
            logging_format=logging_format,
            log_group=log_group,
            role=role,
            tracing=lambda_.Tracing.ACTIVE,
            **kwargs,
        )
        cdk.Validations.of(role).acknowledge(
            cdk.Acknowledgment(
                id="AwsSolutions::AwsSolutions-IAM5[Resource::*]",
                reason="X-Ray への書き込みは、リソースを絞れない",
            )
        )
        cdk.Validations.of(self).acknowledge(
            cdk.Acknowledgment(
                id="AwsSolutions::AwsSolutions-L1",
                reason="AWS Emulator で動作確認済みの Python 3.13 ランタイムを使用する",
            )
        )
