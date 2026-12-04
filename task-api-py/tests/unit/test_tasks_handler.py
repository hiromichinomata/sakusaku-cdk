import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lambda"))
import tasks  # noqa: E402


def _request(http_method: str, resource: str, body: str | None) -> dict:
    return {
        "httpMethod": http_method,
        "resource": resource,
        "body": body,
        "pathParameters": {"id": "task-1"},
    }


def test_invalid_json_returns_400():
    response = tasks.handler(_request("POST", "/tasks", "not json"))
    assert response["statusCode"] == 400
    assert json.loads(response["body"]) == {"message": "request body must be JSON"}


def test_blank_title_returns_400():
    response = tasks.handler(_request("POST", "/tasks", '{"title":"  "}'))
    assert response["statusCode"] == 400
    assert json.loads(response["body"]) == {"message": "title is required"}


def test_invalid_status_returns_400():
    response = tasks.handler(
        _request("PUT", "/tasks/{id}", '{"title":"牛乳を買う","status":"finished"}')
    )
    assert response["statusCode"] == 400
    assert json.loads(response["body"]) == {
        "message": "status must be todo, doing or done"
    }
