#!/usr/bin/env bash
# Emulator にデプロイした REST API の URL を表示する
# 使い方: API=$(../sakusaku-cdk/scripts/api-url.sh [スタック名])
set -euo pipefail
STACK=${1:-TaskApiStack}
API_ID=$(aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='ApiId'].OutputValue" --output text)
echo "https://127.0.0.1:9297/_aws/execute-api/$API_ID/prod"
