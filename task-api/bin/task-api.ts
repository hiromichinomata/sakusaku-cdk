#!/usr/bin/env node
import * as cdk from 'aws-cdk-lib/core';
import { TaskApiStack } from '../lib/task-api-stack';

const app = new cdk.App();
new TaskApiStack(app, 'TaskApiStack', {
  // AWS Emulator のアカウントとリージョン
  env: { account: '000000000000', region: 'us-east-1' },
});
