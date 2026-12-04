import json
import os
import subprocess
from pathlib import Path

import boto3
import pytest


@pytest.fixture(scope="session")
def stack_outputs() -> dict[str, str]:
    endpoint = os.environ.get("AWS_ENDPOINT_URL", "")
    if not endpoint.startswith("https://127.0.0.1:"):
        raise RuntimeError(
            "AWS_ENDPOINT_URL が Emulator ではありません。emulator-env.sh を読み込んでください"
        )
    account = boto3.client("sts").get_caller_identity()["Account"]
    if account != "000000000000":
        raise RuntimeError(f"Emulator のアカウントではありません: {account}")
    boto3.client("ssm").get_parameter(Name="/task-api/dev/notification-channel")
    boto3.client("secretsmanager").get_secret_value(
        SecretId="task-api/dev/notification-webhook"
    )

    if os.environ.get("SKIP_DEPLOY") != "1":
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("AI_AGENT", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")
        }
        subprocess.run(
            [
                "cdk",
                "deploy",
                "--all",
                "--require-approval",
                "never",
                "--outputs-file",
                "cdk-outputs.json",
            ],
            check=True,
            env=env,
        )
    return json.loads(Path("cdk-outputs.json").read_text(encoding="utf-8"))[
        "TaskApiStack"
    ]


@pytest.fixture(scope="session")
def api_url(stack_outputs: dict[str, str]) -> str:
    return f"{os.environ['AWS_ENDPOINT_URL']}/_aws/execute-api/{stack_outputs['ApiId']}/prod"
