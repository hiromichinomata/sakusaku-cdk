#!/usr/bin/env node
import * as cdk from 'aws-cdk-lib/core';
import { AwsSolutionsChecks } from 'cdk-nag';
import { GitHubDeployStack } from '../lib/github-deploy-stack';
import { LogRetentionChecker } from '../lib/aspects';
import { loadConfig } from '../lib/config';
import { TaskApiStack } from '../lib/task-api-stack';
import { TaskDataStack } from '../lib/task-data-stack';

const app = new cdk.App();
// 環境は -c env=prod のように選ぶ（初期値は dev）
const config = loadConfig(app.node.tryGetContext('env') ?? 'dev');

const data = new TaskDataStack(app, 'TaskDataStack', { env: config.env, config });
new TaskApiStack(app, 'TaskApiStack', {
  env: config.env,
  config,
  table: data.table,
  attachments: data.attachments,
});
// GitHub Actions から deploy するためのロール（設定にリポジトリがある環境だけ）
if (config.githubRepository) {
  new GitHubDeployStack(app, 'GitHubDeployStack', {
    env: config.env,
    repository: config.githubRepository,
    environmentName: 'production',
  });
}

// すべてのリソースにタグを付ける（請求をアプリと環境ごとに分けて見る）
cdk.Tags.of(app).add('project', 'task-api');
cdk.Tags.of(app).add('environment', config.envName);

// 自分で決めたルール：ロググループの保存期間
cdk.Aspects.of(app).add(new LogRetentionChecker());
// AWS Solutions のルールで点検する（指摘があると synth が止まる）
cdk.Validations.of(app).addPlugins(new AwsSolutionsChecks(app));
