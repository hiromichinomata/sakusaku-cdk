from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_apigateway as apigateway
from aws_cdk import aws_iam as iam
from aws_cdk import aws_logs as logs
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sqs as sqs
from constructs import Construct

from task_api.task_function import TaskFunction

LAMBDA_DIR = str(Path(__file__).resolve().parent.parent / "lambda")


class TaskApi(Construct):
    """タスク管理の REST API と、その裏の Lambda 関数をまとめた Construct"""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        table: dynamodb.ITable,
        attachments_bucket: s3.IBucket,
        notifications_queue: sqs.IQueue,
        stage_name: str = "prod",
        emulator_endpoint: str | None = None,
    ) -> None:
        super().__init__(scope, construct_id)

        code = lambda_.Code.from_asset(LAMBDA_DIR)

        health_function = TaskFunction(
            self, "HealthFunction", handler="health.handler", code=code
        )

        tasks_function = TaskFunction(
            self,
            "TasksFunction",
            handler="tasks.handler",
            code=code,
            environment={
                "TABLE_NAME": table.table_name,
                "QUEUE_URL": notifications_queue.queue_url,
            },
        )
        table.grant_read_write_data(tasks_function)
        notifications_queue.grant_send_messages(tasks_function)

        att_env = {
            "BUCKET_NAME": attachments_bucket.bucket_name,
            "TABLE_NAME": table.table_name,
        }
        if emulator_endpoint:
            att_env["S3_PUBLIC_ENDPOINT"] = emulator_endpoint

        attachments_function = TaskFunction(
            self,
            "AttachmentsFunction",
            handler="attachments.handler",
            code=code,
            environment=att_env,
        )
        attachments_function.add_to_role_policy(
            iam.PolicyStatement(
                actions=["s3:GetObject", "s3:PutObject"],
                resources=[attachments_bucket.arn_for_objects("tasks/*")],
            )
        )
        assert attachments_function.role is not None
        cdk.Validations.of(attachments_function.role).acknowledge(cdk.Acknowledgment(id="AwsSolutions::AwsSolutions-IAM5[Resource::TaskDataStack:ExportsOutputFnGetAttAttachments87B238D3Arn6729C3C8/tasks/*]", reason="添付はタスクごとのキー（tasks/タスクのID/ファイル名）の下に置く",
        ))
        table.grant_read_data(attachments_function)

        access_log = logs.LogGroup(
            self,
            "AccessLogs",
            retention=logs.RetentionDays.ONE_MONTH,
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )
        self._api = apigateway.RestApi(
            self,
            "RestApi",
            rest_api_name=construct_id,
            deploy_options=apigateway.StageOptions(
                stage_name=stage_name,
                access_log_destination=apigateway.LogGroupLogDestination(access_log),
                access_log_format=apigateway.AccessLogFormat.json_with_standard_fields(
                    caller=True,
                    http_method=True,
                    ip=True,
                    protocol=True,
                    request_time=True,
                    resource_path=True,
                    response_length=True,
                    status=True,
                    user=True,
                ),
                logging_level=apigateway.MethodLoggingLevel.ERROR,
                tracing_enabled=True,
            ),
            cloud_watch_role=True,
        )
        api = self._api
        api.root.add_resource("health").add_method(
            "GET", apigateway.LambdaIntegration(health_function)
        )

        create_task_model = api.add_model(
            "CreateTaskModel",
            model_name="CreateTask",
            content_type="application/json",
            schema=apigateway.JsonSchema(
                type=apigateway.JsonSchemaType.OBJECT,
                required=["title"],
                properties={
                    "title": apigateway.JsonSchema(
                        type=apigateway.JsonSchemaType.STRING,
                        min_length=1,
                        max_length=100,
                    ),
                    "dueDate": apigateway.JsonSchema(
                        type=apigateway.JsonSchemaType.STRING,
                        pattern=r"^\d{4}-\d{2}-\d{2}$",
                    ),
                },
            ),
        )
        update_task_model = api.add_model(
            "UpdateTaskModel",
            model_name="UpdateTask",
            content_type="application/json",
            schema=apigateway.JsonSchema(
                type=apigateway.JsonSchemaType.OBJECT,
                required=["title", "status"],
                properties={
                    "title": apigateway.JsonSchema(
                        type=apigateway.JsonSchemaType.STRING,
                        min_length=1,
                        max_length=100,
                    ),
                    "status": apigateway.JsonSchema(
                        type=apigateway.JsonSchemaType.STRING,
                        enum=["todo", "doing", "done"],
                    ),
                },
            ),
        )
        body_validator = api.add_request_validator(
            "BodyValidator",
            validate_request_body=True,
            validate_request_parameters=True,
        )
        api.add_gateway_response(
            "BadRequestBody",
            type=apigateway.ResponseType.BAD_REQUEST_BODY,
            templates={
                "application/json": '{"message": "$context.error.validationErrorString"}'
            },
        )

        tasks_integration = apigateway.LambdaIntegration(tasks_function)
        tasks = api.root.add_resource("tasks")
        tasks.add_method("GET", tasks_integration)
        tasks.add_method(
            "POST",
            tasks_integration,
            request_validator=body_validator,
            request_models={"application/json": create_task_model},
        )
        task = tasks.add_resource("{id}")
        task.add_method("GET", tasks_integration)
        task.add_method(
            "PUT",
            tasks_integration,
            request_validator=body_validator,
            request_models={"application/json": update_task_model},
        )
        task.add_method("DELETE", tasks_integration)

        attachments_integration = apigateway.LambdaIntegration(attachments_function)
        attachment = task.add_resource("attachments")
        file_name_required = {
            "request_validator": body_validator,
            "request_parameters": {"method.request.querystring.fileName": True},
        }
        attachment.add_method("POST", attachments_integration, **file_name_required)
        attachment.add_method("GET", attachments_integration, **file_name_required)

        for nag_id, reason in [
            ("AwsSolutions-APIG4", "この本の API は認証を扱わない。公開する前に Cognito か IAM の認可を付ける"),
            ("AwsSolutions-COG4", "この本の API は認証を扱わない。公開する前に Cognito か IAM の認可を付ける"),
            ("AwsSolutions-APIG3", "WAF は料金がかかるので、この本では付けない"),
            (
                "AwsSolutions-IAM4[Policy::arn:<AWS::Partition>:iam::aws:policy/service-role/AmazonAPIGatewayPushToCloudWatchLogs]",
                "API Gateway がログを書くためのロールで、AWS が用意したポリシーを使う",
            ),
        ]:
            cdk.Validations.of(self).acknowledge(cdk.Acknowledgment(id=f"AwsSolutions::{nag_id}", reason=reason))

        self.url = api.url
        self.rest_api_id = api.rest_api_id

    def metric_server_errors(self, **kwargs) -> cloudwatch.Metric:
        """サーバー側のエラー（5XX）の数。アラームに使う"""
        return self._api.metric_server_error(**kwargs)

    def metric_requests(self, **kwargs) -> cloudwatch.Metric:
        """リクエストの数"""
        return self._api.metric_count(**kwargs)

    def metric_latency(self, **kwargs) -> cloudwatch.Metric:
        """リクエストを受けてから返すまでの時間（ミリ秒）"""
        return self._api.metric_latency(**kwargs)
