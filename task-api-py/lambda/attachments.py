import json
import logging
import os
import re

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

URL_EXPIRES_IN = 300  # 署名付き URL の有効期限（秒）
SAFE_FILE_NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


def _s3_client():
    return boto3.client("s3")


def _table():
    return boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])


def _json(status_code: int, body: object) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(body),
    }


def _is_safe_file_name(name: str | None) -> bool:
    return (
        isinstance(name, str)
        and bool(SAFE_FILE_NAME.match(name))
        and not name.startswith(".")
    )


# POST /tasks/{id}/attachments?fileName=… … アップロード用の URL
# GET  /tasks/{id}/attachments?fileName=… … ダウンロード用の URL
def handler(event, context=None):
    path_params = event.get("pathParameters") or {}
    query_params = event.get("queryStringParameters") or {}
    task_id = path_params.get("id")
    file_name = query_params.get("fileName")

    if not _is_safe_file_name(file_name):
        logger.warning(
            {"action": "request.rejected", "statusCode": 400, "reason": "invalid file name"}
        )
        return _json(
            400,
            {"message": 'fileName may contain only letters, digits, ".", "_" and "-"'},
        )

    task = _table().get_item(Key={"id": task_id})
    if not task.get("Item"):
        logger.warning(
            {"action": "request.rejected", "statusCode": 404, "reason": "task not found"}
        )
        return _json(404, {"message": "task not found"})

    bucket_name = os.environ["BUCKET_NAME"]
    key = f"tasks/{task_id}/{file_name}"
    s3 = _s3_client()

    if event.get("httpMethod") == "POST":
        upload_url = s3.generate_presigned_url(
            "put_object",
            Params={"Bucket": bucket_name, "Key": key},
            ExpiresIn=URL_EXPIRES_IN,
        )
        logger.info({"action": "attachment.upload-url", "taskId": task_id, "key": key})
        return _json(200, {"key": key, "uploadUrl": upload_url, "expiresIn": URL_EXPIRES_IN})

    download_url = s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": bucket_name, "Key": key},
        ExpiresIn=URL_EXPIRES_IN,
    )
    logger.info({"action": "attachment.download-url", "taskId": task_id, "key": key})
    return _json(
        200, {"key": key, "downloadUrl": download_url, "expiresIn": URL_EXPIRES_IN}
    )
