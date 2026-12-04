import json
import logging
import os
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

_cache: dict[str, object] | None = None
_cache_expires_at: float = 0.0
CACHE_TTL_SECONDS = 60.0


def _table():
    return boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _load_settings() -> dict[str, str]:
    global _cache, _cache_expires_at
    now = time.monotonic()
    if _cache is not None and now < _cache_expires_at:
        return _cache  # type: ignore[return-value]

    ssm = boto3.client("ssm")
    secrets = boto3.client("secretsmanager")
    channel = ssm.get_parameter(Name=os.environ["CHANNEL_PARAMETER_NAME"])["Parameter"][
        "Value"
    ]
    secret_str = secrets.get_secret_value(SecretId=os.environ["WEBHOOK_SECRET_NAME"])[
        "SecretString"
    ]
    webhook_url = json.loads(secret_str)["url"]
    settings = {"channel": channel, "webhookHost": urlparse(webhook_url).hostname or ""}
    _cache = settings
    _cache_expires_at = now + CACHE_TTL_SECONDS
    return settings


def _notify(record: dict) -> None:
    message = json.loads(record["body"])
    task_id = message["taskId"]
    settings = _load_settings()
    try:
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
    logger.info(
        {
            "action": "notification.sent",
            "taskId": task_id,
            "title": message.get("title"),
            "channel": settings["channel"],
            "webhookHost": settings["webhookHost"],
            "receiveCount": (record.get("attributes") or {}).get(
                "ApproximateReceiveCount"
            ),
        }
    )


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
