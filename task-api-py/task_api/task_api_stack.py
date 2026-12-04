import aws_cdk as cdk
from aws_cdk import aws_apigateway as apigateway
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_lambda as lambda_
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

        # GET /health の Lambda 関数
        health_function = lambda_.Function(
            self,
            "HealthFunction",
            runtime=lambda_.Runtime.PYTHON_3_13,
            handler="health.handler",
            code=lambda_.Code.from_asset("lambda"),
            memory_size=256,
            timeout=cdk.Duration.seconds(10),
        )

        # タスクを保存するテーブル
        table = dynamodb.Table(
            self,
            "Tasks",
            partition_key=dynamodb.Attribute(
                name="id", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
        )

        # /tasks の Lambda 関数
        tasks_function = lambda_.Function(
            self,
            "TasksFunction",
            runtime=lambda_.Runtime.PYTHON_3_13,
            handler="tasks.handler",
            code=lambda_.Code.from_asset("lambda"),
            memory_size=256,
            timeout=cdk.Duration.seconds(10),
            environment={"TABLE_NAME": table.table_name},
        )
        table.grant_read_write_data(tasks_function)

        # REST API
        api = apigateway.RestApi(
            self,
            "TaskApi",
            rest_api_name="task-api",
        )
        api.root.add_resource("health").add_method(
            "GET", apigateway.LambdaIntegration(health_function)
        )

        tasks_integration = apigateway.LambdaIntegration(tasks_function)
        tasks = api.root.add_resource("tasks")
        tasks.add_method("GET", tasks_integration)
        tasks.add_method("POST", tasks_integration)
        task = tasks.add_resource("{id}")
        task.add_method("GET", tasks_integration)
        task.add_method("PUT", tasks_integration)
        task.add_method("DELETE", tasks_integration)

        cdk.CfnOutput(self, "ApiId", value=api.rest_api_id)
        cdk.CfnOutput(self, "ApiUrl", value=api.url)
        cdk.CfnOutput(self, "TableName", value=table.table_name)
