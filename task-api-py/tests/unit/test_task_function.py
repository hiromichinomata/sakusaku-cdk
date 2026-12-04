import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from task_api.task_function import TaskFunction


def test_task_function_defaults():
    stack = cdk.Stack()
    TaskFunction(stack, "Hello", handler="health.handler")
    template = Template.from_stack(stack)

    template.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "Runtime": "python3.13",
            "MemorySize": 256,
            "Timeout": 10,
            "LoggingConfig": {
                "LogFormat": "JSON",
                "LogGroup": {"Ref": Match.string_like_regexp("^HelloLogs")},
            },
        },
    )
    template.has_resource(
        "AWS::Logs::LogGroup",
        {
            "Properties": {"RetentionInDays": 30},
            "DeletionPolicy": "Delete",
        },
    )


def test_task_function_overrides():
    stack = cdk.Stack()
    TaskFunction(
        stack,
        "Hello",
        handler="health.handler",
        timeout=cdk.Duration.seconds(30),
    )
    template = Template.from_stack(stack)

    template.has_resource_properties(
        "AWS::Lambda::Function", {"Timeout": 30, "MemorySize": 256}
    )
