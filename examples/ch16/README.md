# 第16章　わざと壊すためのパッチ

`task-api/` の中で当てて、直したら外します。

```bash
cd task-api
patch -p1 < ../examples/ch16/02-cycle.patch      # 壊す
patch -R -p1 < ../examples/ch16/02-cycle.patch   # 元に戻す
```

| パッチ | 壊れ方 | どこで止まるか |
|-------|-------|--------------|
| `01-missing-module.patch` | 入れていないパッケージを import する | synth（型エラー） |
| `02-cycle.patch` | データのスタックがアプリのスタックのキューを使う | synth（循環参照） |
| `03-name-conflict.patch` | 同じ名前のキューをもう1つ作る | deploy（変更セットの事前検証） |
| `04-missing-policy.patch` | ない管理ポリシーをロールに付ける | deploy（作成に失敗してロールバック） |
| `05-rename-queue.patch` | キューの Construct の ID を変える | deploy（作り直しになり、名前がぶつかる） |
| `06-handler-name.patch` | ハンドラーの名前を変える | 呼び出し（`Runtime.HandlerNotFound`） |
| `07-missing-grant.patch` | テーブルへの書き込み権限を外す | 呼び出し（`AccessDeniedException`） |
| `08-timeout.patch` | 12秒待つ（タイムアウトは10秒） | 呼び出し（`Sandbox.Timedout`） |
