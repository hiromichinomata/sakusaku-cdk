#!/usr/bin/env bash
# いまの接続先が AWS Emulator（アカウント 000000000000）かを確かめる
set -euo pipefail
account=$(aws sts get-caller-identity --query Account --output text)
if [ "$account" != "000000000000" ]; then
  echo "接続先が AWS Emulator ではありません（アカウント: $account）" >&2
  exit 1
fi
echo "OK: AWS Emulator（${AWS_ENDPOINT_URL:-未設定}）に接続しています"
