import json
import logging
import os
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)


def _table():
    return boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _notify(record: dict) -> None:
    message = json.loads(record["body"])
    task_id = message["taskId"]
    try:
        # まだ通知していないタスクにだけ、通知した時刻を書く
        _table().update_item(
            Key={"id": task_id},
            UpdateExpression="SET notifiedAt = :now",
            ConditionExpression="attribute_exists(id) AND attribute_not_exists(notifiedAt)",
            ExpressionAttributeValues={":now": _now_iso()},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            logger.info(
                {
                    "action": "notification.skipped",
                    "taskId": task_id,
                    "messageId": record["messageId"],
                }
            )
            return
        raise
    # 本書では、通知の代わりにログを出す（メールやチャットへの送信は第10章の SNS で）
    logger.info(
        {
            "action": "notification.sent",
            "taskId": task_id,
            "title": message.get("title"),
            "receiveCount": (record.get("attributes") or {}).get(
                "ApproximateReceiveCount"
            ),
        }
    )


# キューから届いたメッセージをまとめて処理し、失敗したものだけを返す
def handler(event, context=None):
    batch_item_failures = []
    for record in event.get("Records", []):
        try:
            _notify(record)
        except Exception as exc:
            logger.error(
                {
                    "action": "notification.failed",
                    "messageId": record["messageId"],
                    "error": str(exc),
                }
            )
            batch_item_failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": batch_item_failures}
