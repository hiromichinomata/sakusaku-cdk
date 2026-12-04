import json
import os
import uuid
from datetime import datetime, timezone

import boto3

TABLE_NAME = os.environ["TABLE_NAME"]
table = boto3.resource("dynamodb").Table(TABLE_NAME)


def _json(status_code: int, body: object) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(body),
    }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# /tasks と /tasks/{id} の5つの操作を1つの関数で受ける
def handler(event, context):
    path_params = event.get("pathParameters") or {}
    task_id = path_params.get("id")
    route = f"{event.get('httpMethod')} {event.get('resource')}"

    if route == "POST /tasks":
        body = json.loads(event.get("body") or "{}")
        now = _now_iso()
        task = {
            "id": str(uuid.uuid4()),
            "title": body["title"],
            "status": "todo",
            "createdAt": now,
            "updatedAt": now,
        }
        table.put_item(Item=task)
        return _json(201, task)

    if route == "GET /tasks":
        result = table.scan()
        return _json(200, {"items": result.get("Items", [])})

    if route == "GET /tasks/{id}":
        result = table.get_item(Key={"id": task_id})
        item = result.get("Item")
        return _json(200, item) if item else _json(404, {"message": "task not found"})

    if route == "PUT /tasks/{id}":
        body = json.loads(event.get("body") or "{}")
        result = table.update_item(
            Key={"id": task_id},
            UpdateExpression="SET title = :title, #status = :status, updatedAt = :now",
            ConditionExpression="attribute_exists(id)",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":title": body["title"],
                ":status": body["status"],
                ":now": _now_iso(),
            },
            ReturnValues="ALL_NEW",
        )
        return _json(200, result["Attributes"])

    if route == "DELETE /tasks/{id}":
        table.delete_item(Key={"id": task_id})
        return {"statusCode": 204, "body": ""}

    return _json(400, {"message": f"unsupported route: {route}"})
