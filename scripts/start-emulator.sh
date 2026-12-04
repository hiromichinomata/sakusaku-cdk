#!/usr/bin/env bash
# AWS Emulator をこのターミナルで起動する（Ctrl+C で止まり、リソースはすべて消える）
set -euo pipefail
PORT=9297
RANGE=9298-9317   # API Gateway などが使う追加のポート
mkdir -p "$HOME/.aws/emulator"
exec docker run --rm --name aws-emulator --memory=2g --memory-swap=2g \
  -p "127.0.0.1:$PORT:$PORT" -p "127.0.0.1:$RANGE:$RANGE" \
  -e EMULATOR_LISTENER_PORT_RANGE="$RANGE" \
  -e HOME="$HOME" -v "$HOME/.aws/emulator:$HOME/.aws/emulator" \
  aws-emulator -p "$PORT" "$@"
