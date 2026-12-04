import logging
import os
from datetime import datetime, timedelta, timezone

import boto3
from boto3.dynamodb.conditions import Key

logger = logging.getLogger()
logger.setLevel(logging.INFO)
JST = timezone(timedelta(hours=9))


def today_in_tokyo(now: datetime) -> str:
    return now.astimezone(JST).strftime("%Y-%m-%d")


def handler(event, context=None):
    today = (event or {}).get("today") or today_in_tokyo(datetime.now(timezone.utc))
    table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    index_name = os.environ["INDEX_NAME"]
    tasks = []
    for status in ("todo", "doing"):
        result = table.query(
            IndexName=index_name,
            KeyConditionExpression=Key("status").eq(status) & Key("dueDate").lt(today),
        )
        tasks.extend(result.get("Items", []))
    logger.info({"action": "overdue.found", "today": today, "count": len(tasks)})
    return {"today": today, "tasks": tasks}
