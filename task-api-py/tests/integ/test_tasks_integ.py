import json

import boto3
import pytest

from tests.integ.helpers import http_json, wait_for


@pytest.fixture(scope="module")
def created_ids(api_url: str):
    ids: list[str] = []
    yield ids
    for task_id in ids:
        http_json("DELETE", f"{api_url}/tasks/{task_id}")


def _create_task(api_url: str, created_ids: list[str], title: str) -> dict:
    status, body = http_json("POST", f"{api_url}/tasks", {"title": title})
    assert status == 201 and body is not None
    created_ids.append(body["id"])
    return body


def _get_item(table_name: str, task_id: str) -> dict | None:
    return boto3.resource("dynamodb").Table(table_name).get_item(Key={"id": task_id}).get("Item")


def test_created_task_is_readable_via_api_and_table(
    api_url: str, stack_outputs: dict[str, str], created_ids: list[str]
):
    task = _create_task(api_url, created_ids, "統合テストのタスク")
    status, body = http_json("GET", f"{api_url}/tasks/{task['id']}")
    assert status == 200 and body is not None
    assert body["id"] == task["id"] and body["status"] == "todo"

    item = _get_item(stack_outputs["TableName"], task["id"])
    assert item is not None and item["title"] == "統合テストのタスク"


def test_missing_title_returns_400(api_url: str):
    status, _ = http_json("POST", f"{api_url}/tasks", {})
    assert status == 400


def test_deleted_task_returns_404(api_url: str, created_ids: list[str]):
    task = _create_task(api_url, created_ids, "すぐ消すタスク")
    status, _ = http_json("DELETE", f"{api_url}/tasks/{task['id']}")
    assert status == 204
    status, _ = http_json("GET", f"{api_url}/tasks/{task['id']}")
    assert status == 404


def test_created_task_gets_notified_at(
    api_url: str, stack_outputs: dict[str, str], created_ids: list[str]
):
    task = _create_task(api_url, created_ids, "通知を待つタスク")
    item = wait_for(
        lambda: (
            i
            if (i := _get_item(stack_outputs["TableName"], task["id"]))
            and i.get("notifiedAt")
            else None
        )
    )
    assert isinstance(item["notifiedAt"], str)


def test_duplicate_notification_does_not_overwrite_notified_at(
    api_url: str, stack_outputs: dict[str, str], created_ids: list[str]
):
    task = _create_task(api_url, created_ids, "通知が重なるタスク")
    first = wait_for(
        lambda: (_get_item(stack_outputs["TableName"], task["id"]) or {}).get(
            "notifiedAt"
        )
    )
    sqs = boto3.client("sqs")
    sqs.send_message(
        QueueUrl=stack_outputs["QueueUrl"],
        MessageBody=json.dumps(
            {"type": "task.created", "taskId": task["id"], "title": task["title"]}
        ),
    )

    def _queue_empty() -> bool | None:
        attrs = sqs.get_queue_attributes(
            QueueUrl=stack_outputs["QueueUrl"],
            AttributeNames=[
                "ApproximateNumberOfMessages",
                "ApproximateNumberOfMessagesNotVisible",
            ],
        )["Attributes"]
        left = int(attrs["ApproximateNumberOfMessages"]) + int(
            attrs["ApproximateNumberOfMessagesNotVisible"]
        )
        return True if left == 0 else None

    wait_for(_queue_empty)
    assert (_get_item(stack_outputs["TableName"], task["id"]) or {}).get(
        "notifiedAt"
    ) == first


def test_completed_task_event_reaches_completed_queue(
    api_url: str, stack_outputs: dict[str, str], created_ids: list[str]
):
    task = _create_task(api_url, created_ids, "完了させるタスク")
    status, _ = http_json(
        "PUT",
        f"{api_url}/tasks/{task['id']}",
        {"title": task["title"], "status": "done"},
    )
    assert status == 200

    sqs = boto3.client("sqs")
    queue_url = stack_outputs["CompletedTasksQueueUrl"]

    def _find_event() -> dict | None:
        resp = sqs.receive_message(
            QueueUrl=queue_url, MaxNumberOfMessages=10, WaitTimeSeconds=1
        )
        messages = resp.get("Messages", [])
        for msg in messages:
            sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=msg["ReceiptHandle"])
        for msg in messages:
            body = json.loads(msg["Body"])
            if body.get("taskId") == task["id"]:
                return body
        return None

    event = wait_for(_find_event)
    assert event["from"] == "todo" and event["to"] == "done"
