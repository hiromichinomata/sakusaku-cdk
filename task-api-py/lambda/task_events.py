import json
import logging
import os

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)


def _events():
    return boto3.client("events")


def _image(raw: dict | None) -> dict | None:
    if not raw:
        return None
    return {
        "id": (raw.get("id") or {}).get("S", ""),
        "title": (raw.get("title") or {}).get("S", ""),
        "status": (raw.get("status") or {}).get("S", ""),
    }


def _publish(record: dict) -> None:
    ddb = record.get("dynamodb") or {}
    before = _image(ddb.get("OldImage"))
    after = _image(ddb.get("NewImage"))
    if not before or not after or before["status"] == after["status"]:
        return

    result = _events().put_events(
        Entries=[
            {
                "EventBusName": os.environ["EVENT_BUS_NAME"],
                "Source": "task-api",
                "DetailType": "TaskStatusChanged",
                "Detail": json.dumps(
                    {
                        "changeId": record.get("eventID"),
                        "taskId": after["id"],
                        "title": after["title"],
                        "from": before["status"],
                        "to": after["status"],
                    }
                ),
            }
        ]
    )
    if result.get("FailedEntryCount"):
        raise RuntimeError(f"PutEvents failed: {json.dumps(result.get('Entries'))}")
    logger.info(
        {
            "action": "task-event.published",
            "taskId": after["id"],
            "from": before["status"],
            "to": after["status"],
        }
    )


def handler(event, context=None):
    batch_item_failures = []
    for record in event.get("Records", []):
        try:
            _publish(record)
        except Exception as exc:
            logger.error(
                {
                    "action": "task-event.failed",
                    "eventId": record.get("eventID"),
                    "error": str(exc),
                }
            )
            batch_item_failures.append(
                {"itemIdentifier": record["dynamodb"]["SequenceNumber"]}
            )
            break
    return {"batchItemFailures": batch_item_failures}
