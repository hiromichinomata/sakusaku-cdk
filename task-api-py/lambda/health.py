import json
import platform


# GET /health … API が動いているかを返す
def handler(event, context):
    return {
        "statusCode": 200,
        "headers": {"content-type": "application/json"},
        "body": json.dumps({"status": "ok", "python": platform.python_version()}),
    }
