#!/usr/bin/env bash
# 変更前と変更後の cdk.out のテンプレートを比べて、Markdown で書き出す
#   scripts/diff-templates.sh ../base/task-api/cdk.out cdk.out > diff.md
# AWS には接続しない（認証情報がなくても動く）
set -euo pipefail
BASE="$1"
HEAD="$2"

echo '## cdk diff（本番の設定）'
for stack in TaskDataStack TaskApiStack; do
  echo
  echo "### ${stack}"
  echo
  echo '```'
  npx cdk diff --app "$HEAD" --exclusively --template "$BASE/${stack}.template.json" "$stack" 2>&1
  echo '```'
done
