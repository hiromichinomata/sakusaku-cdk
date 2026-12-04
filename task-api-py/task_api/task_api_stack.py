import aws_cdk as cdk
from aws_cdk import aws_apigateway as apigateway
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_lambda_event_sources as lambda_event_sources
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sqs as sqs
from constructs import Construct


class TaskApiStack(cdk.Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # タスクの添付ファイルを置くバケット
        attachments = s3.Bucket(
            self,
            "Attachments",
            versioned=True,
            enforce_ssl=True,
            encryption=s3.BucketEncryption.S3_MANAGED,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            removal_policy=cdk.RemovalPolicy.DESTROY,
            auto_delete_objects=True,
            cors=[
                s3.CorsRule(
                    allowed_origins=["http://localhost:5173"],
                    allowed_methods=[s3.HttpMethods.GET, s3.HttpMethods.PUT],
                    allowed_headers=["*"],
                    max_age=3000,
                )
            ],
            lifecycle_rules=[
                s3.LifecycleRule(
                    id="expire-old-versions",
                    noncurrent_version_expiration=cdk.Duration.days(30),
                    abort_incomplete_multipart_upload_after=cdk.Duration.days(7),
                )
            ],
        )

        # GET /health の Lambda 関数
        health_function = lambda_.Function(
            self,
            "HealthFunction",
            runtime=lambda_.Runtime.PYTHON_3_13,
            handler="health.handler",
            code=lambda_.Code.from_asset("lambda"),
            memory_size=256,
            timeout=cdk.Duration.seconds(10),
        )

        # タスクを保存するテーブル
        table = dynamodb.Table(
            self,
            "Tasks",
            partition_key=dynamodb.Attribute(
                name="id", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
        )

        # 通知のキューと、処理できなかったメッセージを置くデッドレターキュー
        notifications_dlq = sqs.Queue(
            self,
            "NotificationsDlq",
            retention_period=cdk.Duration.days(14),
        )
        notifications_queue = sqs.Queue(
            self,
            "NotificationsQueue",
            queue_name="task-notifications",
            visibility_timeout=cdk.Duration.seconds(60),
            retention_period=cdk.Duration.days(4),
            dead_letter_queue=sqs.DeadLetterQueue(
                queue=notifications_dlq,
                max_receive_count=3,
            ),
        )

        # /tasks の Lambda 関数のログ（1か月で消す）
        tasks_log_group = logs.LogGroup(
            self,
            "TasksFunctionLogs",
            retention=logs.RetentionDays.ONE_MONTH,
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )

        # /tasks の Lambda 関数
        tasks_function = lambda_.Function(
            self,
            "TasksFunction",
            runtime=lambda_.Runtime.PYTHON_3_13,
            handler="tasks.handler",
            code=lambda_.Code.from_asset("lambda"),
            memory_size=256,
            timeout=cdk.Duration.seconds(10),
            environment={
                "TABLE_NAME": table.table_name,
                "QUEUE_URL": notifications_queue.queue_url,
            },
            log_group=tasks_log_group,
            logging_format=lambda_.LoggingFormat.JSON,
        )
        table.grant_read_write_data(tasks_function)
        notifications_queue.grant_send_messages(tasks_function)

        # キューから通知を受け取って処理する Lambda 関数
        notifier_function = lambda_.Function(
            self,
            "NotifierFunction",
            runtime=lambda_.Runtime.PYTHON_3_13,
            handler="notifier.handler",
            code=lambda_.Code.from_asset("lambda"),
            memory_size=256,
            timeout=cdk.Duration.seconds(10),
            environment={"TABLE_NAME": table.table_name},
            logging_format=lambda_.LoggingFormat.JSON,
        )
        table.grant_write_data(notifier_function)
        notifier_function.add_event_source(
            lambda_event_sources.SqsEventSource(
                notifications_queue,
                batch_size=10,
                report_batch_item_failures=True,
            )
        )

        # 添付ファイルの署名付き URL を返す Lambda 関数
        attachments_function = lambda_.Function(
            self,
            "AttachmentsFunction",
            runtime=lambda_.Runtime.PYTHON_3_13,
            handler="attachments.handler",
            code=lambda_.Code.from_asset("lambda"),
            memory_size=256,
            timeout=cdk.Duration.seconds(10),
            environment={
                "BUCKET_NAME": attachments.bucket_name,
                "TABLE_NAME": table.table_name,
            },
            logging_format=lambda_.LoggingFormat.JSON,
        )
        attachments.grant_put(attachments_function)
        attachments.grant_read(attachments_function)
        table.grant_read_data(attachments_function)

        # REST API
        api = apigateway.RestApi(
            self,
            "TaskApi",
            rest_api_name="task-api",
        )
        api.root.add_resource("health").add_method(
            "GET", apigateway.LambdaIntegration(health_function)
        )

        # リクエストの本文の形（JSON Schema）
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
                    )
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
        # 検証で弾いたときの返事に、どこが違うかを入れる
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

        cdk.CfnOutput(self, "ApiId", value=api.rest_api_id)
        cdk.CfnOutput(self, "ApiUrl", value=api.url)
        cdk.CfnOutput(self, "TableName", value=table.table_name)
        cdk.CfnOutput(self, "BucketName", value=attachments.bucket_name)
        cdk.CfnOutput(self, "QueueUrl", value=notifications_queue.queue_url)
        cdk.CfnOutput(self, "DlqUrl", value=notifications_dlq.queue_url)
        cdk.CfnOutput(
            self, "TasksLogGroupName", value=tasks_log_group.log_group_name
        )
