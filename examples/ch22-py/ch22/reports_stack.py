from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sqs as sqs
from aws_cdk import cloudformation_include as cfninc
from constructs import Construct


class ReportsStack(cdk.Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        template = cfninc.CfnInclude(
            self,
            "Template",
            template_file=str(
                Path(__file__).resolve().parents[2] / "ch22" / "legacy" / "reports.yaml"
            ),
        )
        topic = template.get_resource("ReportTopic")
        assert isinstance(topic, sns.CfnTopic)
        topic.display_name = "Monthly reports"

        cfn_queue = template.get_resource("ReportQueue")
        assert isinstance(cfn_queue, sqs.CfnQueue)
        queue = sqs.Queue.from_queue_arn(self, "ReportQueueRef", cfn_queue.attr_arn)

        cloudwatch.Alarm(
            self,
            "ReportQueueAgeAlarm",
            alarm_description="Report requests are waiting for more than 1 hour",
            metric=queue.metric_approximate_age_of_oldest_message(
                period=cdk.Duration.minutes(5)
            ),
            threshold=3600,
            evaluation_periods=1,
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )
