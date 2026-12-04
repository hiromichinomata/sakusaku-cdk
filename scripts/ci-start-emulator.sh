#!/usr/bin/env bash
# CI で AWS Emulator を起動する（イメージを作り、裏で動かし、つながるまで待つ）
# 使い方: scripts/ci-start-emulator.sh
set -euo pipefail
cd "$(dirname "$0")/.."

case "$(uname -m)" in
  arm64 | aarch64) ARCH=aarch64 ;;
  *) ARCH=x86_64 ;;
esac
docker build -q -t aws-emulator --build-arg ARCH="$ARCH" emulator

PORT=9297
RANGE=9298-9317
mkdir -p "$HOME/.aws/emulator"
# --user で、証明書と認証情報のファイルを CI のユーザーのものにする
docker run -d --rm --name aws-emulator --memory=2g --memory-swap=2g \
  --user "$(id -u):$(id -g)" \
  -p "127.0.0.1:$PORT:$PORT" -p "127.0.0.1:$RANGE:$RANGE" \
  -e EMULATOR_LISTENER_PORT_RANGE="$RANGE" \
  -e HOME="$HOME" -v "$HOME/.aws/emulator:$HOME/.aws/emulator" \
  aws-emulator -p "$PORT"

# つながるまで待つ（最大60秒）
source scripts/emulator-env.sh
for _ in $(seq 1 30); do
  if scripts/check-emulator.sh 2> /dev/null; then
    exit 0
  fi
  sleep 2
done
docker logs aws-emulator
exit 1
