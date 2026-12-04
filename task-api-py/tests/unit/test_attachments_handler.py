import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lambda"))
import attachments  # noqa: E402


def _request(file_name: str) -> dict:
    return {
        "httpMethod": "POST",
        "pathParameters": {"id": "task-1"},
        "queryStringParameters": {"fileName": file_name},
    }


@pytest.mark.parametrize("file_name", ["../secret.txt", "a/b.txt", ".env", ""])
def test_invalid_file_name_returns_400(file_name: str):
    response = attachments.handler(_request(file_name))
    assert response["statusCode"] == 400
