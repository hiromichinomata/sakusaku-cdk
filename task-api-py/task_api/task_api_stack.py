import aws_cdk as cdk
from aws_cdk import aws_s3 as s3
from constructs import Construct


class TaskApiStack(cdk.Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # タスクの添付ファイルを置くバケット
        s3.Bucket(
            self,
            "Attachments",
            versioned=True,
            enforce_ssl=True,
            encryption=s3.BucketEncryption.S3_MANAGED,
        )
