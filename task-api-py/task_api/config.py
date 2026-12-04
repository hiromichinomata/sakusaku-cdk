from dataclasses import dataclass

import aws_cdk as cdk


@dataclass(frozen=True)
class TaskApiConfig:
    """環境ごとの設定。cdk deploy -c env=prod のように選ぶ（初期値は dev）"""

    env_name: str
    env: cdk.Environment
    destroy_data_with_stack: bool
    cors_origins: list[str]
    emulator_endpoint: str | None = None
    github_repository: str | None = None


_CONFIGS: dict[str, TaskApiConfig] = {
    # 開発：AWS Emulator
    "dev": TaskApiConfig(
        env_name="dev",
        env=cdk.Environment(account="000000000000", region="us-east-1"),
        destroy_data_with_stack=True,
        cors_origins=["http://localhost:5173"],
        emulator_endpoint="https://127.0.0.1:9297",
    ),
    # 本番：本物の AWS（第21章で、アカウントを自分のものに書き換える）
    "prod": TaskApiConfig(
        env_name="prod",
        env=cdk.Environment(account="123456789012", region="ap-northeast-1"),
        destroy_data_with_stack=False,
        cors_origins=["https://tasks.example.com"],
        github_repository="your-name/sakusaku-cdk",
    ),
}


def load_config(env_name: str) -> TaskApiConfig:
    config = _CONFIGS.get(env_name)
    if config is None:
        names = ", ".join(_CONFIGS.keys())
        raise ValueError(f"環境 {env_name} の設定がありません（{names} のどれか）")
    return config
