# sakusaku-cdk

『サクサクAWS CDK』のサンプルコードです。

- `examples/` … 章ごとの小さな例（第1章の読み比べなど）
- `task-api/` … 本書で育てるタスク管理 API（AWS CDK v2・TypeScript）。第3章で作り始めます
- `task-api-py/` … 本書で育てるタスク管理 API（AWS CDK v2・Python）。第3章で作り始めます

各章の終わりの状態にタグ `ch01`〜`ch22` をつけています。

```bash
git clone https://github.com/hiromichinomata/sakusaku-cdk.git
cd sakusaku-cdk
git switch --detach ch05   # 第5章の終わりの状態
```

デプロイ先は AWS Emulator（AWS アカウント不要）です。本物の AWS へのデプロイは第21章で扱います。
