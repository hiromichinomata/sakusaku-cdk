import aws_cdk as cdk
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_s3 as s3
from constructs import Construct

from task_api.config import TaskApiConfig


class TaskDataStack(cdk.Stack):
    """データを持つもの（テーブルとバケット）だけを置くスタック"""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        config: TaskApiConfig,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        removal_policy = (
            cdk.RemovalPolicy.DESTROY
            if config.destroy_data_with_stack
            else cdk.RemovalPolicy.RETAIN
        )

        self.attachments = s3.Bucket(
            self,
            "Attachments",
            versioned=True,
            enforce_ssl=True,
            encryption=s3.BucketEncryption.S3_MANAGED,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            removal_policy=removal_policy,
            auto_delete_objects=config.destroy_data_with_stack,
            cors=[
                s3.CorsRule(
                    allowed_origins=config.cors_origins,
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

        cdk.Validations.of(self.attachments).acknowledge(cdk.Acknowledgment(id="AwsSolutions::AwsSolutions-S1", reason="添付の読み書きは、署名付き URL を発行する Lambda のログに残す",
        ))

        self.table = dynamodb.Table(
            self,
            "Tasks",
            partition_key=dynamodb.Attribute(
                name="id", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            stream=dynamodb.StreamViewType.NEW_AND_OLD_IMAGES,
            time_to_live_attribute="expiresAt",
            removal_policy=removal_policy,
            point_in_time_recovery_specification=dynamodb.PointInTimeRecoverySpecification(
                point_in_time_recovery_enabled=True
            ),
        )
        self.table.add_global_secondary_index(
            index_name="byStatusDue",
            partition_key=dynamodb.Attribute(
                name="status", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="dueDate", type=dynamodb.AttributeType.STRING
            ),
            projection_type=dynamodb.ProjectionType.KEYS_ONLY,
        )
