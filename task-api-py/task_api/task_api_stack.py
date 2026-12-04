import aws_cdk as cdk
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_lambda_event_sources as lambda_event_sources
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_scheduler as scheduler
from aws_cdk import aws_scheduler_targets as scheduler_targets
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions
from aws_cdk import aws_sqs as sqs
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as sfn_tasks
from constructs import Construct

from task_api.task_api import TaskApi
from task_api.task_function import TaskFunction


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

        # キューから通知を受け取って処理する Lambda 関数
        notifier_function = TaskFunction(
            self,
            "NotifierFunction",
            handler="notifier.handler",
            environment={"TABLE_NAME": table.table_name},
        )
        table.grant_write_data(notifier_function)
        notifier_function.add_event_source(
            lambda_event_sources.SqsEventSource(
                notifications_queue,
                batch_size=10,
                report_batch_item_failures=True,
            )
        )

        # タスクのイベントを流すイベントバス
        task_event_bus = events.EventBus(
            self, "TaskEventBus", event_bus_name="task-events"
        )

        # テーブルの変更から、状態が変わったイベントを作る Lambda 関数
        task_events_function = TaskFunction(
            self,
            "TaskEventsFunction",
            handler="task_events.handler",
            environment={"EVENT_BUS_NAME": task_event_bus.event_bus_name},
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
        find_overdue_function = TaskFunction(
            self,
            "FindOverdueFunction",
            handler="find_overdue.handler",
            timeout=cdk.Duration.seconds(30),
            environment={
                "TABLE_NAME": table.table_name,
                "INDEX_NAME": "byStatusDue",
            },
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

        # REST API と、その裏の Lambda 関数
        task_api = TaskApi(
            self,
            "TaskApi",
            table=table,
            attachments_bucket=attachments,
            notifications_queue=notifications_queue,
            emulator_endpoint=(
                "https://127.0.0.1:9297" if self.account == "000000000000" else None
            ),
        )

        cdk.CfnOutput(self, "ApiId", value=task_api.rest_api_id)
        cdk.CfnOutput(self, "ApiUrl", value=task_api.url)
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
