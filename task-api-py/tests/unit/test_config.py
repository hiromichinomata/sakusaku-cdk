import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

from task_api.config import load_config
from task_api.task_api_stack import TaskApiStack
from task_api.task_data_stack import TaskDataStack


def test_unknown_env_raises():
    with pytest.raises(ValueError):
        load_config("staging")


def test_prod_retains_data_and_has_no_auto_delete():
    app = cdk.App()
    config = load_config("prod")
    data = TaskDataStack(app, "ProdData", env=config.env, config=config)
    tpl = Template.from_stack(data)

    tpl.has_resource("AWS::DynamoDB::Table", {"DeletionPolicy": "Retain"})
    tpl.has_resource("AWS::S3::Bucket", {"DeletionPolicy": "Retain"})
    tpl.resource_count_is("Custom::S3AutoDeleteObjects", 0)


def test_prod_has_no_emulator_endpoint():
    app = cdk.App()
    config = load_config("prod")
    data = TaskDataStack(app, "ProdData", env=config.env, config=config)
    api = TaskApiStack(
        app, "ProdApi", env=config.env, config=config, table=data.table, attachments=data.attachments
    )
    tpl = Template.from_stack(api)
    found = tpl.find_resources(
        "AWS::Lambda::Function",
        {
            "Properties": {
                "Environment": {"Variables": Match.object_like({"S3_PUBLIC_ENDPOINT": Match.any_value()})}
            }
        },
    )
    assert len(found) == 0


def test_prod_cors_uses_prod_origin():
    app = cdk.App()
    config = load_config("prod")
    data = TaskDataStack(app, "ProdData", env=config.env, config=config)
    tpl = Template.from_stack(data)
    tpl.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "CorsConfiguration": {
                "CorsRules": [
                    Match.object_like({"AllowedOrigins": ["https://tasks.example.com"]})
                ]
            }
        },
    )
