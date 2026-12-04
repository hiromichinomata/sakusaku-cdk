from pathlib import Path

from aws_cdk import aws_apigateway as apigateway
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
        attachments_bucket.grant_put(attachments_function)
        attachments_bucket.grant_read(attachments_function)
        table.grant_read_data(attachments_function)

        self._api = apigateway.RestApi(
            self,
            "RestApi",
            rest_api_name=construct_id,
            deploy_options=apigateway.StageOptions(stage_name=stage_name),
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
        attachment.add_method("POST", attachments_integration)
        attachment.add_method("GET", attachments_integration)

        self.url = api.url
        self.rest_api_id = api.rest_api_id

    def metric_server_errors(self, **kwargs) -> cloudwatch.Metric:
        """サーバー側のエラー（5XX）の数。アラームに使う"""
        return self._api.metric_server_error(**kwargs)
