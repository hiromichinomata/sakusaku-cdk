# sakusaku-cdk

『サクサクAWS CDK』のサンプルコードです。

- `examples/` … 章ごとの小さな例（第1章の読み比べ、第16章のわざと壊すパッチ、第22章の CDK の外側とつなぐアプリなど）
- `emulator/Dockerfile` … AWS Emulator のイメージ（第2章）
- `scripts/` … Emulator の起動（`start-emulator.sh`）・接続先の切り替え（`emulator-env.sh`）・確認（`check-emulator.sh`）・CI での起動（`ci-start-emulator.sh`）
- `.github/workflows/ci.yml` … GitHub Actions（テスト・synth・cdk-nag・Emulator の統合テスト・プルリクエストへの `cdk diff`。第20章）・`deploy.yml` … 本番（本物の AWS）への deploy。OIDC と承認つき（第21章）
- `task-api/` … 本書で育てるタスク管理 API（AWS CDK v2・TypeScript）。第3章で作り始めます
- `task-api-py/` … 本書で育てるタスク管理 API（AWS CDK v2・Python）。第3章で作り始めます

各章の終わりの状態にタグ `ch01`〜`ch22` をつけています。

```bash
git clone https://github.com/hiromichinomata/sakusaku-cdk.git
cd sakusaku-cdk
git switch --detach ch05   # 第5章の終わりの状態
```

デプロイ先は AWS Emulator（AWS アカウント不要）です。本物の AWS へのデプロイは第21章で扱います。
