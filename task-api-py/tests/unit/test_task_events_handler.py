import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lambda"))
import task_events  # noqa: E402


def _change(old_status: str, new_status: str, title: str = "報告書を書く") -> dict:
    return {
        "eventID": "e-1",
        "eventName": "MODIFY",
        "dynamodb": {
            "SequenceNumber": "100",
            "OldImage": {
                "id": {"S": "task-1"},
                "title": {"S": title},
                "status": {"S": old_status},
            },
            "NewImage": {
                "id": {"S": "task-1"},
                "title": {"S": f"{title}（第2版）"},
                "status": {"S": new_status},
            },
        },
    }


def test_unchanged_status_emits_no_event():
    event = {"Records": [_change("doing", "doing")]}
    response = task_events.handler(event)
    assert response == {"batchItemFailures": []}
