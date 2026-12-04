import aws_cdk as cdk
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sqs as sqs
from aws_cdk.assertions import Match, Template

from task_api.task_api import TaskApi


def _setup(**kwargs):
    stack = cdk.Stack()
    table = dynamodb.Table(
        stack,
        "Table",
        partition_key=dynamodb.Attribute(
            name="id", type=dynamodb.AttributeType.STRING
        ),
    )
    task_api = TaskApi(
        stack,
        "TaskApi",
        table=table,
        attachments_bucket=s3.Bucket(stack, "Bucket"),
        notifications_queue=sqs.Queue(stack, "Queue"),
        **kwargs,
    )
    return task_api, Template.from_stack(stack)


def test_creates_three_lambdas_and_eight_methods():
    _, template = _setup()
    template.resource_count_is("AWS::Lambda::Function", 3)
    template.resource_count_is("AWS::ApiGateway::Method", 8)


def test_stage_name_defaults_to_prod_and_can_be_overridden():
    _, default_tpl = _setup()
    default_tpl.has_resource_properties("AWS::ApiGateway::Stage", {"StageName": "prod"})
    _, dev_tpl = _setup(stage_name="dev")
    dev_tpl.has_resource_properties("AWS::ApiGateway::Stage", {"StageName": "dev"})


def test_emulator_endpoint_is_set_only_when_provided():
    setting = {
        "Environment": {
            "Variables": Match.object_like(
                {"S3_PUBLIC_ENDPOINT": "https://127.0.0.1:9297"}
            )
        }
    }
    _, emu_tpl = _setup(emulator_endpoint="https://127.0.0.1:9297")
    emu_tpl.has_resource_properties("AWS::Lambda::Function", setting)
    _, prod_tpl = _setup()
    assert len(prod_tpl.find_resources("AWS::Lambda::Function", {"Properties": setting})) == 0


def test_metric_server_errors():
    task_api, _ = _setup()
    metric = task_api.metric_server_errors()
    assert metric.namespace == "AWS/ApiGateway"
    assert metric.metric_name == "5XXError"
