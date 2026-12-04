import aws_cdk as cdk
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_cloudwatch_actions as cloudwatch_actions
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_lambda_event_sources as lambda_event_sources
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_scheduler as scheduler
from aws_cdk import aws_secretsmanager as secretsmanager
from aws_cdk import aws_ssm as ssm
from aws_cdk import aws_scheduler_targets as scheduler_targets
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions
from aws_cdk import aws_sqs as sqs
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as sfn_tasks
from constructs import Construct

from task_api.config import TaskApiConfig
from task_api.task_api import TaskApi
from task_api.task_function import TaskFunction


class TaskApiStack(cdk.Stack):
    """API と、非同期・定期実行の処理を置くスタック"""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        config: TaskApiConfig,
        table: dynamodb.ITable,
        attachments: s3.IBucket,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        enforce_ssl = config.emulator_endpoint is None

        # 通知のキューと、処理できなかったメッセージを置くデッドレターキュー
        notifications_dlq = sqs.Queue(
            self,
            "NotificationsDlq",
            retention_period=cdk.Duration.days(14),
            enforce_ssl=enforce_ssl,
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
            enforce_ssl=enforce_ssl,
        )

        # 通知先の設定（デプロイ前に put-settings.sh で入れておく）
        channel_param = ssm.StringParameter.from_string_parameter_name(
            self,
            "NotificationChannelParam",
            f"/task-api/{config.env_name}/notification-channel",
        )
        webhook_secret = secretsmanager.Secret.from_secret_name_v2(
            self,
            "NotificationWebhookSecret",
            f"task-api/{config.env_name}/notification-webhook",
        )

        # キューから通知を受け取って処理する Lambda 関数
        notifier_function = TaskFunction(
            self,
            "NotifierFunction",
            handler="notifier.handler",
            environment={
                "TABLE_NAME": table.table_name,
                "CHANNEL_PARAMETER_NAME": channel_param.parameter_name,
                "WEBHOOK_SECRET_NAME": webhook_secret.secret_name,
            },
        )
        table.grant_write_data(notifier_function)
        channel_param.grant_read(notifier_function)
        webhook_secret.grant_read(notifier_function)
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
        task_completed_topic = sns.Topic(self, "TaskCompletedTopic", enforce_ssl=enforce_ssl)
        completed_tasks_queue = sqs.Queue(
            self,
            "CompletedTasksQueue",
            retention_period=cdk.Duration.days(4),
            enforce_ssl=enforce_ssl,
        )
        cdk.Validations.of(completed_tasks_queue).acknowledge(cdk.Acknowledgment(id="AwsSolutions::AwsSolutions-SQS3", reason="配信を確かめるためのキューで、処理する Lambda がないのでデッドレターキューは要らない",
        ))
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
            logs=sfn.LogOptions(
                destination=logs.LogGroup(
                    self,
                    "ExpireTasksStateMachineLogs",
                    retention=logs.RetentionDays.ONE_MONTH,
                    removal_policy=cdk.RemovalPolicy.DESTROY,
                ),
                level=sfn.LogLevel.ALL,
            ),
            tracing_enabled=True,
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
            description="Mark overdue tasks as expired",
        )

        # REST API と、その裏の Lambda 関数
        task_api = TaskApi(
            self,
            "TaskApi",
            table=table,
            attachments_bucket=attachments,
            notifications_queue=notifications_queue,
            emulator_endpoint=config.emulator_endpoint,
        )

        acknowledged = [
            (
                "AwsSolutions-IAM5[Resource::TaskDataStack:ExportsOutputFnGetAttTasks0BA6A452ArnC774C3BE/index/*]",
                "テーブルの grant は、インデックス（GSI）も読み書きできるようにする",
            ),
        ]
        if not enforce_ssl:
            acknowledged.extend(
                [
                    ("AwsSolutions-SQS4", "Emulator の中の配信は TLS を使わないので、Emulator でだけ外す"),
                    ("AwsSolutions-SNS3", "Emulator の中の配信は TLS を使わないので、Emulator でだけ外す"),
                ]
            )
        for nag_id, reason in acknowledged:
            cdk.Validations.of(self).acknowledge(cdk.Acknowledgment(id=f"AwsSolutions::{nag_id}", reason=reason))

        assert task_events_function.role is not None
        cdk.Validations.of(task_events_function.role).acknowledge(cdk.Acknowledgment(id="AwsSolutions::AwsSolutions-IAM5[Resource::*]", reason="ストリームの一覧（dynamodb:ListStreams）は、リソースを絞れない",
        ))
        cdk.Validations.of(expire_state_machine).acknowledge(cdk.Acknowledgment(id="AwsSolutions::AwsSolutions-IAM5[Resource::*]", reason="X-Ray への書き込みは、リソースを絞れない",
        ))
        cdk.Validations.of(expire_state_machine).acknowledge(cdk.Acknowledgment(id="AwsSolutions::AwsSolutions-IAM5[Resource::<FindOverdueFunctionF0CEECA4.Arn>:*]", reason="Lambda の版（バージョン）も呼べるように、CDK が付ける",
        ))
        for child in self.node.children:
            if (
                child.node.id == "AWS679f53fac002430cb0da5b7982bd2287"
                or child.node.id.startswith("EventsLogGroupPolicy")
            ):
                for nag_id in [
                    "AwsSolutions-L1",
                    "AwsSolutions-IAM4[Policy::arn:<AWS::Partition>:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole]",
                    "AwsSolutions-IAM5[Resource::*]",
                ]:
                    cdk.Validations.of(child).acknowledge(cdk.Acknowledgment(id=f"AwsSolutions::{nag_id}", reason="CDK が作るカスタムリソースで、設定を変えられない",
                    ))

        # アラームの知らせ先。cdk deploy -c alarmEmail=… でメールも送る
        alarm_topic = sns.Topic(self, "AlarmTopic", enforce_ssl=enforce_ssl)
        alarm_email = self.node.try_get_context("alarmEmail")
        if alarm_email:
            alarm_topic.add_subscription(subscriptions.EmailSubscription(alarm_email))

        dlq_alarm = notifications_dlq.metric_approximate_number_of_messages_visible(
            period=cdk.Duration.minutes(1),
            statistic=cloudwatch.Stats.MAXIMUM,
        ).create_alarm(
            self,
            "NotificationsDlqAlarm",
            alarm_description="Notifications are waiting in the dead-letter queue",
            threshold=1,
            evaluation_periods=1,
            comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )
        server_error_alarm = task_api.metric_server_errors(
            period=cdk.Duration.minutes(5),
            statistic=cloudwatch.Stats.SUM,
        ).create_alarm(
            self,
            "ApiServerErrorAlarm",
            alarm_description="The task API returned 5XX errors",
            threshold=1,
            evaluation_periods=1,
            comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )
        notifier_error_logs = notifier_function.log_group.add_metric_filter(
            "ErrorLogs",
            filter_pattern=logs.FilterPattern.string_value("$.level", "=", "ERROR"),
            metric_namespace="TaskApi",
            metric_name="NotifierErrorLogs",
            metric_value="1",
        ).metric(period=cdk.Duration.minutes(1), statistic=cloudwatch.Stats.SUM)
        notifier_error_alarm = notifier_error_logs.create_alarm(
            self,
            "NotifierErrorLogsAlarm",
            alarm_description="The notifier wrote ERROR logs",
            threshold=1,
            evaluation_periods=1,
            comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )
        alarms = [dlq_alarm, server_error_alarm, notifier_error_alarm]
        for alarm in alarms:
            alarm.add_alarm_action(cloudwatch_actions.SnsAction(alarm_topic))
            alarm.add_ok_action(cloudwatch_actions.SnsAction(alarm_topic))

        cloudwatch.Dashboard(
            self,
            "Dashboard",
            dashboard_name=f"task-api-{config.env_name}",
            default_interval=cdk.Duration.hours(3),
            widgets=[
                [
                    cloudwatch.AlarmStatusWidget(
                        title="Alarms", alarms=alarms, width=24, height=3
                    )
                ],
                [
                    cloudwatch.GraphWidget(
                        title="API requests and 5XX",
                        left=[task_api.metric_requests(statistic=cloudwatch.Stats.SUM)],
                        right=[task_api.metric_server_errors(statistic=cloudwatch.Stats.SUM)],
                    ),
                    cloudwatch.GraphWidget(
                        title="API latency (p90)",
                        left=[task_api.metric_latency(statistic=cloudwatch.Stats.p(90))],
                    ),
                ],
                [
                    cloudwatch.GraphWidget(
                        title="Notification queues",
                        left=[
                            notifications_queue.metric_approximate_number_of_messages_visible(),
                            notifications_dlq.metric_approximate_number_of_messages_visible(),
                        ],
                    ),
                    cloudwatch.GraphWidget(
                        title="Notifier function",
                        left=[
                            notifier_function.metric_invocations(),
                            notifier_function.metric_errors(),
                        ],
                        right=[
                            notifier_function.metric_duration(
                                statistic=cloudwatch.Stats.p(90)
                            )
                        ],
                    ),
                ],
            ],
        )

        cdk.CfnOutput(self, "AlarmTopicArn", value=alarm_topic.topic_arn)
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
