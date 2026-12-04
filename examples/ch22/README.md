# 第22章　CDK の外側へ

タスク API とは別の、小さな CDK アプリです。スタックごとに、章の節に対応しています。

```bash
cd examples/ch22
npm ci
source ../../scripts/emulator-env.sh
```

| スタック | 節 | 中身 | deploy 先 |
|---------|----|------|----------|
| `ReportsStack` | 22.1 | `legacy/reports.yaml` を `CfnInclude` で取り込む | Emulator（先に CLI で `legacy/reports.yaml` を deploy しておく） |
| `ArchiveStack` | 22.2 | 手で作ったキュー `task-archive` を `cdk import` で取り込む | Emulator（先に CLI でキューを作っておく） |
| `ContainerStack` | 22.3 | `ApplicationLoadBalancedFargateService`（VPC・ECS・ALB） | なし（synth だけ） |
| `SiteStack` | 22.4 | 非公開の S3 バケットと CloudFront（OAC）。`site/` を CLI でアップロード | Emulator |
| `SolutionsSiteStack` | 22.5 | 同じ静的サイトを AWS Solutions Constructs の `CloudFrontToS3` で | なし（synth だけ） |

`cdk deploy --all` は使わず、スタックの名前を指定してください。
