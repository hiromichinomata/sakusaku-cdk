import json
from pathlib import Path

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Capture, Match, Template

from task_api.config import load_config
from task_api.task_api_stack import TaskApiStack
from task_api.task_data_stack import TaskDataStack


@pytest.fixture(scope="module")
def templates() -> tuple[Template, Template]:
    context = json.loads(Path("cdk.json").read_text(encoding="utf-8")).get("context", {})
    app = cdk.App(context=context)
    config = load_config("dev")
    data = TaskDataStack(app, "TestData", env=config.env, config=config)
    stack = TaskApiStack(
        app,
        "TestStack",
        env=config.env,
        config=config,
        table=data.table,
        attachments=data.attachments,
    )
    return Template.from_stack(data), Template.from_stack(stack)


@pytest.fixture(scope="module")
def data_template(templates: tuple[Template, Template]) -> Template:
    return templates[0]


@pytest.fixture(scope="module")
def template(templates: tuple[Template, Template]) -> Template:
    return templates[1]


def test_attachments_bucket_versioned_and_encrypted(data_template: Template):
    data_template.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "VersioningConfiguration": {"Status": "Enabled"},
            "BucketEncryption": {
                "ServerSideEncryptionConfiguration": [
                    {"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}
                ]
            },
        },
    )


def test_attachments_bucket_logical_id_unchanged(data_template: Template):
    buckets = data_template.find_resources("AWS::S3::Bucket")
    assert list(buckets.keys()) == ["Attachments87B238D3"]


def test_attachments_bucket_security_lifecycle_and_cors(data_template: Template):
    data_template.has_resource(
        "AWS::S3::Bucket",
        {
            "DeletionPolicy": "Delete",
            "Properties": Match.object_like(
                {
                    "PublicAccessBlockConfiguration": {
                        "BlockPublicAcls": True,
                        "BlockPublicPolicy": True,
                        "IgnorePublicAcls": True,
                        "RestrictPublicBuckets": True,
                    },
                    "LifecycleConfiguration": {
                        "Rules": [
                            Match.object_like(
                                {"NoncurrentVersionExpiration": {"NoncurrentDays": 30}}
                            )
                        ]
                    },
                    "CorsConfiguration": {
                        "CorsRules": [
                            Match.object_like(
                                {"AllowedOrigins": ["http://localhost:5173"]}
                            )
                        ]
                    },
                }
            ),
        },
    )
    data_template.resource_count_is("Custom::S3AutoDeleteObjects", 1)


def test_health_endpoint_proxy_integration(template: Template):
    template.has_resource_properties(
        "AWS::ApiGateway::Method",
        {"HttpMethod": "GET", "Integration": {"Type": "AWS_PROXY"}},
    )


def test_task_create_and_update_validate_request_body(template: Template):
    template.resource_count_is("AWS::ApiGateway::RequestValidator", 1)
    for http_method in ("POST", "PUT"):
        template.has_resource_properties(
            "AWS::ApiGateway::Method",
            {
                "HttpMethod": http_method,
                "RequestValidatorId": Match.any_value(),
                "RequestModels": {"application/json": Match.any_value()},
            },
        )


def test_tasks_table_key_and_billing(data_template: Template):
    data_template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "KeySchema": [{"AttributeName": "id", "KeyType": "HASH"}],
            "BillingMode": "PAY_PER_REQUEST",
        },
    )


def test_tasks_lambda_role_can_read_and_write_table(template: Template):
    role = Capture()
    template.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "Environment": {"Variables": Match.object_like({"QUEUE_URL": Match.any_value()})},
            "Role": {"Fn::GetAtt": [role, "Arn"]},
        },
    )
    template.has_resource_properties(
        "AWS::IAM::Policy",
        {
            "Roles": [{"Ref": role.as_string()}],
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Action": Match.array_with(
                                    ["dynamodb:GetItem", "dynamodb:PutItem"]
                                ),
                                "Effect": "Allow",
                            }
                        )
                    ]
                )
            },
        },
    )


def test_notifications_queue_has_dlq_and_partial_batch_failures(template: Template):
    template.has_resource_properties(
        "AWS::SQS::Queue",
        {
            "VisibilityTimeout": 60,
            "RedrivePolicy": {
                "maxReceiveCount": 3,
                "deadLetterTargetArn": Match.any_value(),
            },
        },
    )
    template.has_resource_properties(
        "AWS::Lambda::EventSourceMapping",
        {
            "BatchSize": 10,
            "FunctionResponseTypes": ["ReportBatchItemFailures"],
        },
    )


def test_table_stream_filters_only_modify_events(
    data_template: Template, template: Template
):
    data_template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {"StreamSpecification": {"StreamViewType": "NEW_AND_OLD_IMAGES"}},
    )
    pattern = Capture()
    template.has_resource_properties(
        "AWS::Lambda::EventSourceMapping",
        {
            "StartingPosition": "LATEST",
            "FilterCriteria": {"Filters": [{"Pattern": pattern}]},
        },
    )
    assert json.loads(pattern.as_string()) == {"eventName": ["MODIFY"]}


def test_completed_task_events_route_to_sns(template: Template):
    template.has_resource_properties(
        "AWS::Events::Rule",
        {
            "EventPattern": {
                "source": ["task-api"],
                "detail-type": ["TaskStatusChanged"],
                "detail": {"to": ["done"]},
            },
            "Targets": [
                Match.object_like(
                    {"Arn": {"Ref": Match.string_like_regexp("^TaskCompletedTopic")}}
                )
            ],
        },
    )
    template.resource_count_is("AWS::SNS::Subscription", 1)


def test_overdue_tasks_schedule_gsi_ttl_and_state_machine(
    data_template: Template, template: Template
):
    data_template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "TimeToLiveSpecification": {"AttributeName": "expiresAt", "Enabled": True},
            "GlobalSecondaryIndexes": [
                Match.object_like(
                    {
                        "IndexName": "byStatusDue",
                        "KeySchema": [
                            {"AttributeName": "status", "KeyType": "HASH"},
                            {"AttributeName": "dueDate", "KeyType": "RANGE"},
                        ],
                    }
                )
            ],
        },
    )
    template.resource_count_is("AWS::StepFunctions::StateMachine", 1)
    template.has_resource_properties(
        "AWS::Scheduler::Schedule",
        {
            "ScheduleExpression": "cron(0 0 * * ? *)",
            "ScheduleExpressionTimezone": "Asia/Tokyo",
        },
    )


def test_own_lambda_count_is_six(template: Template):
    own = template.find_resources(
        "AWS::Lambda::Function", {"Properties": {"Runtime": "python3.13"}}
    )
    assert len(own) == 6


def test_own_lambdas_use_json_logs_and_one_month_retention(template: Template):
    resources = template.to_json()["Resources"]
    own = template.find_resources(
        "AWS::Lambda::Function", {"Properties": {"Runtime": "python3.13"}}
    )
    wrong = []
    for logical_id, fn in own.items():
        logging_cfg = fn["Properties"].get("LoggingConfig") or {}
        log_group_id = (logging_cfg.get("LogGroup") or {}).get("Ref")
        retention = (
            resources.get(log_group_id, {}).get("Properties", {}).get("RetentionInDays")
            if log_group_id
            else None
        )
        if logging_cfg.get("LogFormat") != "JSON" or retention != 30:
            wrong.append(
                {
                    "id": logical_id,
                    "logFormat": logging_cfg.get("LogFormat"),
                    "retentionInDays": retention,
                }
            )
    assert wrong == []


def test_notifier_lambda_can_read_channel_param_and_webhook_secret(template: Template):
    role = Capture()
    template.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "Environment": {
                "Variables": Match.object_like(
                    {
                        "CHANNEL_PARAMETER_NAME": "/task-api/dev/notification-channel",
                        "WEBHOOK_SECRET_NAME": "task-api/dev/notification-webhook",
                    }
                )
            },
            "Role": {"Fn::GetAtt": [role, "Arn"]},
        },
    )
    template.has_resource_properties(
        "AWS::IAM::Policy",
        {
            "Roles": [{"Ref": role.as_string()}],
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Action": Match.array_with(["ssm:GetParameter"]),
                                "Effect": "Allow",
                            }
                        ),
                        Match.object_like(
                            {
                                "Action": Match.array_with(
                                    ["secretsmanager:GetSecretValue"]
                                ),
                                "Effect": "Allow",
                            }
                        ),
                    ]
                )
            },
        },
    )


def test_alarms_and_dashboard_exist(template: Template):
    template.resource_count_is("AWS::CloudWatch::Alarm", 3)
    template.has_resource_properties(
        "AWS::CloudWatch::Dashboard", {"DashboardName": "task-api-dev"}
    )


def test_xray_tracing_is_enabled(template: Template):
    template.has_resource_properties(
        "AWS::Lambda::Function", {"TracingConfig": {"Mode": "Active"}}
    )
    template.has_resource_properties(
        "AWS::ApiGateway::Stage", {"TracingEnabled": True}
    )
