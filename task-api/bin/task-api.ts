#!/usr/bin/env node
import * as cdk from 'aws-cdk-lib/core';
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
