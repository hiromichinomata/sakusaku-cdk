import aws_cdk as cdk
import jsii
from aws_cdk import aws_logs as logs
from constructs import IConstruct


@jsii.implements(cdk.IAspect)
class LogRetentionChecker:
    """アプリの中のすべてのロググループが、期限なしになっていないかを確かめる"""

    def visit(self, node: IConstruct) -> None:
        if isinstance(node, logs.CfnLogGroup) and node.retention_in_days is None:
            cdk.Annotations.of(node).add_error(
                "ロググループの保存期間（retention）が期限なしです。ずっと残って料金がかかり続けます"
            )
