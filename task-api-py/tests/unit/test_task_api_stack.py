import aws_cdk as cdk
from aws_cdk.assertions import Template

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
