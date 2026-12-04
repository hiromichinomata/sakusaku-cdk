import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lambda"))
import notifier  # noqa: E402


def _record(message_id: str, body: str) -> dict:
    return {
        "messageId": message_id,
        "body": body,
        "attributes": {"ApproximateReceiveCount": "1"},
    }


def test_invalid_json_message_returns_only_its_id_as_failure():
    event = {"Records": [_record("m-1", "not json")]}
    response = notifier.handler(event)
    assert response == {"batchItemFailures": [{"itemIdentifier": "m-1"}]}
