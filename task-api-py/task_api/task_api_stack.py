import aws_cdk as cdk
from aws_cdk import aws_apigateway as apigateway
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_lambda_event_sources as lambda_event_sources
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions
from aws_cdk import aws_scheduler as scheduler
from aws_cdk import aws_scheduler_targets as scheduler_targets
from aws_cdk import aws_sqs as sqs
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as sfn_tasks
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
            stream=dynamodb.StreamViewType.NEW_AND_OLD_IMAGES,
            time_to_live_attribute="expiresAt",
        )
        table.add_global_secondary_index(
            index_name="byStatusDue",
            partition_key=dynamodb.Attribute(
                name="status", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="dueDate", type=dynamodb.AttributeType.STRING
            ),
            projection_type=dynamodb.ProjectionType.KEYS_ONLY,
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

        # タスクのイベントを流すイベントバス
        task_event_bus = events.EventBus(
            self, "TaskEventBus", event_bus_name="task-events"
        )

        # テーブルの変更から、状態が変わったイベントを作る Lambda 関数
        task_events_function = lambda_.Function(
            self,
            "TaskEventsFunction",
            runtime=lambda_.Runtime.PYTHON_3_13,
            handler="task_events.handler",
            code=lambda_.Code.from_asset("lambda"),
            memory_size=256,
            timeout=cdk.Duration.seconds(10),
            environment={"EVENT_BUS_NAME": task_event_bus.event_bus_name},
            logging_format=lambda_.LoggingFormat.JSON,
        )
        task_event_bus.grant_put_events_to(task_events_function)
        task_events_function.add_event_source(
            lambda_event_sources.DynamoEventSource(
                table,
                starting_position=lambda_.StartingPosition.LATEST,
                batch_size=10,
                retry_attempts=3,
                report_batch_item_failures=True,
                filters=[
                    lambda_.FilterCriteria.filter(
                        {"eventName": lambda_.FilterRule.is_equal("MODIFY")}
                    )
                ],
            )
        )

        # すべてのタスクのイベントを、ログに残す
        task_events_log = logs.LogGroup(
            self,
            "TaskEventsLog",
            retention=logs.RetentionDays.ONE_WEEK,
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )
        events.Rule(
            self,
            "AllTaskEventsRule",
            event_bus=task_event_bus,
            event_pattern=events.EventPattern(source=["task-api"]),
            targets=[targets.CloudWatchLogGroup(task_events_log)],
        )

        # 完了したタスクを、SNS で複数の受け手に配る
        task_completed_topic = sns.Topic(self, "TaskCompletedTopic")
        completed_tasks_queue = sqs.Queue(
            self,
            "CompletedTasksQueue",
            retention_period=cdk.Duration.days(4),
        )
        task_completed_topic.add_subscription(
            subscriptions.SqsSubscription(
                completed_tasks_queue, raw_message_delivery=True
            )
        )
        notify_email = self.node.try_get_context("notifyEmail")
        if notify_email:
            task_completed_topic.add_subscription(
                subscriptions.EmailSubscription(notify_email)
            )
        events.Rule(
            self,
            "TaskCompletedRule",
            event_bus=task_event_bus,
            event_pattern=events.EventPattern(
                source=["task-api"],
                detail_type=["TaskStatusChanged"],
                detail={"to": ["done"]},
            ),
            targets=[
                targets.SnsTopic(
                    task_completed_topic,
                    message=events.RuleTargetInput.from_event_path("$.detail"),
                )
            ],
        )

        # 期限切れのタスクを探す Lambda 関数
        find_overdue_function = lambda_.Function(
            self,
            "FindOverdueFunction",
            runtime=lambda_.Runtime.PYTHON_3_13,
            handler="find_overdue.handler",
            code=lambda_.Code.from_asset("lambda"),
            memory_size=256,
            timeout=cdk.Duration.seconds(30),
            environment={
                "TABLE_NAME": table.table_name,
                "INDEX_NAME": "byStatusDue",
            },
            logging_format=lambda_.LoggingFormat.JSON,
        )
        table.grant_read_data(find_overdue_function)

        # 期限切れの処理の手順：探す → 1件ずつ expired にする
        find_overdue = sfn_tasks.LambdaInvoke.jsonata(
            self,
            "FindOverdueTasks",
            lambda_function=find_overdue_function,
            outputs="{% $states.result.Payload %}",
        )
        mark_expired = sfn_tasks.DynamoUpdateItem.jsonata(
            self,
            "MarkExpired",
            table=table,
            key={
                "id": sfn_tasks.DynamoAttributeValue.from_string(
                    "{% $states.input.id %}"
                )
            },
            update_expression="SET #status = :expired, expiredAt = :now, expiresAt = :ttl",
            condition_expression="#status = :was",
            expression_attribute_names={"#status": "status"},
            expression_attribute_values={
                ":expired": sfn_tasks.DynamoAttributeValue.from_string("expired"),
                ":was": sfn_tasks.DynamoAttributeValue.from_string(
                    "{% $states.input.status %}"
                ),
                ":now": sfn_tasks.DynamoAttributeValue.from_string(
                    "{% $states.context.State.EnteredTime %}"
                ),
                ":ttl": sfn_tasks.DynamoAttributeValue.number_from_string(
                    "{% $string($floor($toMillis($states.context.State.EnteredTime) / 1000) + 2592000) %}"
                ),
            },
            outputs={"id": "{% $states.input.id %}", "result": "expired"},
        )
        mark_expired.add_catch(
            sfn.Pass.jsonata(self, "AlreadyChanged"),
            errors=["DynamoDB.ConditionalCheckFailedException"],
            outputs={"id": "{% $states.input.id %}", "result": "skipped"},
        )
        expire_each = sfn.Map.jsonata(
            self,
            "ExpireEach",
            items=sfn.ProvideItems.jsonata("{% $states.input.tasks %}"),
            max_concurrency=5,
        )
        expire_each.item_processor(mark_expired)

        expire_state_machine = sfn.StateMachine(
            self,
            "ExpireTasksStateMachine",
            query_language=sfn.QueryLanguage.JSONATA,
            definition_body=sfn.DefinitionBody.from_chainable(
                find_overdue.next(expire_each)
            ),
            timeout=cdk.Duration.minutes(5),
        )

        # 毎日 0 時（日本時間）に、期限切れの処理を始める
        scheduler.Schedule(
            self,
            "ExpireTasksSchedule",
            schedule=scheduler.ScheduleExpression.cron(
                minute="0",
                hour="0",
                time_zone=cdk.TimeZone.ASIA_TOKYO,
            ),
            target=scheduler_targets.StepFunctionsStartExecution(expire_state_machine),
            description="期限切れのタスクを expired にする",
        )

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
        cdk.CfnOutput(self, "TaskEventsLogName", value=task_events_log.log_group_name)
        cdk.CfnOutput(
            self, "CompletedTasksQueueUrl", value=completed_tasks_queue.queue_url
        )
        cdk.CfnOutput(
            self, "TaskCompletedTopicArn", value=task_completed_topic.topic_arn
        )
        cdk.CfnOutput(
            self, "ExpireStateMachineArn", value=expire_state_machine.state_machine_arn
        )
        cdk.CfnOutput(
            self, "TasksLogGroupName", value=tasks_log_group.log_group_name
        )
