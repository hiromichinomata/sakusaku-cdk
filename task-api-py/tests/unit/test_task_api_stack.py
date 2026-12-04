import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from task_api.task_api_stack import TaskApiStack


def test_attachments_bucket_is_versioned():
    app = cdk.App()
    stack = TaskApiStack(app, "TestStack")
    template = Template.from_stack(stack)

    template.has_resource_properties(
        "AWS::S3::Bucket",
        {"VersioningConfiguration": {"Status": "Enabled"}},
    )


def test_attachments_bucket_uses_s3_managed_encryption():
    app = cdk.App()
    stack = TaskApiStack(app, "TestStack")
    template = Template.from_stack(stack)

    template.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "BucketEncryption": {
                "ServerSideEncryptionConfiguration": [
                    {"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}
                ]
            }
        },
    )


def test_attachments_bucket_logical_id_unchanged():
    app = cdk.App()
    stack = TaskApiStack(app, "TestStack")
    template = Template.from_stack(stack)

    buckets = template.find_resources("AWS::S3::Bucket")
    assert list(buckets.keys()) == ["Attachments87B238D3"]


def test_health_endpoint_uses_python_lambda():
    app = cdk.App()
    stack = TaskApiStack(app, "TestStack")
    template = Template.from_stack(stack)

    template.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "Runtime": "python3.13",
            "MemorySize": 256,
            "Timeout": 10,
        },
    )
    template.has_resource_properties(
        "AWS::ApiGateway::Method",
        {
            "HttpMethod": "GET",
            "Integration": {"Type": "AWS_PROXY"},
        },
    )


def test_tasks_table_is_on_demand_with_id_partition_key():
    app = cdk.App()
    stack = TaskApiStack(app, "TestStack")
    template = Template.from_stack(stack)

    template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "KeySchema": [{"AttributeName": "id", "KeyType": "HASH"}],
            "BillingMode": "PAY_PER_REQUEST",
        },
    )


def test_tasks_lambda_can_read_and_write_table():
    app = cdk.App()
    stack = TaskApiStack(app, "TestStack")
    template = Template.from_stack(stack)

    template.has_resource_properties(
        "AWS::IAM::Policy",
        {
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
            }
        },
    )


def test_task_create_and_update_validate_request_body():
    app = cdk.App()
    stack = TaskApiStack(app, "TestStack")
    template = Template.from_stack(stack)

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


def test_tasks_lambda_log_retention_and_json_format():
    app = cdk.App()
    stack = TaskApiStack(app, "TestStack")
    template = Template.from_stack(stack)

    template.has_resource_properties(
        "AWS::Logs::LogGroup", {"RetentionInDays": 30}
    )
    template.has_resource_properties(
        "AWS::Lambda::Function",
        {"LoggingConfig": {"LogFormat": "JSON"}},
    )


def test_attachments_bucket_security_lifecycle_and_cors():
    app = cdk.App()
    stack = TaskApiStack(app, "TestStack")
    template = Template.from_stack(stack)

    template.has_resource(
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
    template.resource_count_is("Custom::S3AutoDeleteObjects", 1)


def test_notifications_queue_has_dlq_and_partial_batch_failures():
    app = cdk.App()
    stack = TaskApiStack(app, "TestStack")
    template = Template.from_stack(stack)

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


def test_table_stream_filters_only_modify_events():
    import json as _json

    app = cdk.App()
    stack = TaskApiStack(app, "TestStack")
    template = Template.from_stack(stack)

    template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {"StreamSpecification": {"StreamViewType": "NEW_AND_OLD_IMAGES"}},
    )
    template.has_resource_properties(
        "AWS::Lambda::EventSourceMapping",
        {
            "StartingPosition": "LATEST",
            "FilterCriteria": {
                "Filters": [{"Pattern": _json.dumps({"eventName": ["MODIFY"]}, separators=(",", ":"))}]
            },
        },
    )


def test_completed_task_events_route_to_sns():
    app = cdk.App()
    stack = TaskApiStack(app, "TestStack")
    template = Template.from_stack(stack)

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
                    {
                        "Arn": {
                            "Ref": Match.string_like_regexp("^TaskCompletedTopic")
                        }
                    }
                )
            ],
        },
    )
    template.resource_count_is("AWS::SNS::Subscription", 1)


def test_overdue_tasks_schedule_gsi_ttl_and_state_machine():
    app = cdk.App()
    stack = TaskApiStack(app, "TestStack")
    template = Template.from_stack(stack)

    template.has_resource_properties(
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
