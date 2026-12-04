import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

STATUSES = ("todo", "doing", "done")
DUE_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _table():
    return boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])


def _sqs():
    return boto3.client("sqs")


class HttpError(Exception):
    """呼び出し側に返すエラー（ステータスコードつき）"""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def _json(status_code: int, body: object) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(body),
    }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_body(event: dict) -> dict:
    try:
        data = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError as exc:
        raise HttpError(400, "request body must be JSON") from exc
    if not isinstance(data, dict):
        raise HttpError(400, "request body must be JSON")
    return data


def _read_title(data: dict) -> str:
    title = data.get("title")
    if not isinstance(title, str) or title.strip() == "":
        raise HttpError(400, "title is required")
    return title


def _read_due_date(data: dict) -> str | None:
    due = data.get("dueDate")
    if due is None:
        return None
    if not isinstance(due, str) or not DUE_DATE_RE.match(due):
        raise HttpError(400, "dueDate must be YYYY-MM-DD")
    return due


def _read_status(data: dict) -> str:
    status = data.get("status")
    if status not in STATUSES:
        raise HttpError(400, "status must be todo, doing or done")
    return status


def _route(event: dict) -> dict:
    path_params = event.get("pathParameters") or {}
    task_id = path_params.get("id")
    route = f"{event.get('httpMethod')} {event.get('resource')}"

    if route == "POST /tasks":
        data = _parse_body(event)
        title = _read_title(data)
        due_date = _read_due_date(data)
        now = _now_iso()
        task = {
            "id": str(uuid.uuid4()),
            "title": title,
            "status": "todo",
            "createdAt": now,
            "updatedAt": now,
        }
        if due_date is not None:
            task["dueDate"] = due_date
        _table().put_item(Item=task)
        # 通知は後回しにする（キューに入れるだけで、すぐに返事をする）
        _sqs().send_message(
            QueueUrl=os.environ["QUEUE_URL"],
            MessageBody=json.dumps(
                {"type": "task.created", "taskId": task["id"], "title": task["title"]}
            ),
        )
        logger.info({"action": "task.created", "taskId": task["id"]})
        return _json(201, task)

    if route == "GET /tasks":
        result = _table().scan()
        return _json(200, {"items": result.get("Items", [])})

    if route == "GET /tasks/{id}":
        result = _table().get_item(Key={"id": task_id})
        item = result.get("Item")
        if not item:
            raise HttpError(404, "task not found")
        return _json(200, item)

    if route == "PUT /tasks/{id}":
        data = _parse_body(event)
        title = _read_title(data)
        status = _read_status(data)
        try:
            result = _table().update_item(
                Key={"id": task_id},
                UpdateExpression="SET title = :title, #status = :status, updatedAt = :now",
                ConditionExpression="attribute_exists(id)",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":title": title,
                    ":status": status,
                    ":now": _now_iso(),
                },
                ReturnValues="ALL_NEW",
            )
            logger.info({"action": "task.updated", "taskId": task_id, "status": status})
            return _json(200, result["Attributes"])
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise HttpError(404, "task not found") from exc
            raise

    if route == "DELETE /tasks/{id}":
        _table().delete_item(Key={"id": task_id})
        logger.info({"action": "task.deleted", "taskId": task_id})
        return {"statusCode": 204, "body": ""}

    raise HttpError(400, f"unsupported route: {route}")


# /tasks と /tasks/{id} の5つの操作を1つの関数で受ける
def handler(event, context=None):
    try:
        return _route(event)
    except HttpError as exc:
        logger.warning(
            {
                "action": "request.rejected",
                "statusCode": exc.status_code,
                "reason": exc.message,
            }
        )
        return _json(exc.status_code, {"message": exc.message})
    except Exception as exc:
        logger.error({"action": "request.failed", "error": str(exc)})
        return _json(500, {"message": "internal error"})
