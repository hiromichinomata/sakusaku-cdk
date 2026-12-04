#!/usr/bin/env bash
# 通知の設定を Parameter Store と Secrets Manager に入れる
#   NOTIFICATION_WEBHOOK_URL='https://…' scripts/put-settings.sh dev
# Webhook の URL は秘密なので、ファイルには書かず環境変数で渡す
set -euo pipefail

ENV_NAME="${1:?環境の名前（dev か prod）を渡してください}"
: "${NOTIFICATION_WEBHOOK_URL:?NOTIFICATION_WEBHOOK_URL に Webhook の URL を入れてください}"

# 秘密ではない設定：Parameter Store
aws ssm put-parameter \
  --name "/task-api/${ENV_NAME}/notification-channel" \
  --type String \
  --value "#tasks-${ENV_NAME}" \
  --overwrite \
  --query 'Version' --output text

# 秘密の設定：Secrets Manager（あれば新しい版を足し、なければ作る）
SECRET_NAME="task-api/${ENV_NAME}/notification-webhook"
SECRET_STRING="{\"url\":\"${NOTIFICATION_WEBHOOK_URL}\"}"
if aws secretsmanager describe-secret --secret-id "$SECRET_NAME" > /dev/null 2>&1; then
  aws secretsmanager put-secret-value --secret-id "$SECRET_NAME" \
    --secret-string "$SECRET_STRING" --query 'VersionId' --output text
else
  aws secretsmanager create-secret --name "$SECRET_NAME" \
    --secret-string "$SECRET_STRING" --query 'Name' --output text
fi
