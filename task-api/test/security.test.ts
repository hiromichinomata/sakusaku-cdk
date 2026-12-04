import { readFileSync } from 'node:fs';
import * as cdk from 'aws-cdk-lib/core';
import * as logs from 'aws-cdk-lib/aws-logs';
import { Annotations, Match } from 'aws-cdk-lib/assertions';
import { AwsSolutionsChecks } from 'cdk-nag';
import { GitHubDeployStack } from '../lib/github-deploy-stack';
import { LogRetentionChecker } from '../lib/aspects';
import { loadConfig } from '../lib/config';
import { TaskApiStack } from '../lib/task-api-stack';
import { TaskDataStack } from '../lib/task-data-stack';

// bin/task-api.ts と同じように、点検つきでアプリを組み立てる
function appWithChecks(envName: string): cdk.App {
  const { context } = JSON.parse(readFileSync('cdk.json', 'utf8'));
  const app = new cdk.App({ context });
  const config = loadConfig(envName);
  const data = new TaskDataStack(app, 'TaskDataStack', { env: config.env, config });
  new TaskApiStack(app, 'TaskApiStack', {
    env: config.env,
    config,
    table: data.table,
    attachments: data.attachments,
  });
  if (config.githubRepository) {
    new GitHubDeployStack(app, 'GitHubDeployStack', {
      env: config.env,
      repository: config.githubRepository,
      environmentName: 'production',
    });
  }
  cdk.Aspects.of(app).add(new LogRetentionChecker());
  cdk.Validations.of(app).addPlugins(new AwsSolutionsChecks(app));
  return app;
}

test.each(['dev', 'prod'])('%s の設定で、cdk-nag の指摘がない', (envName) => {
  expect(() => appWithChecks(envName).synth()).not.toThrow();
});

test('期限なしのロググループは、Aspect がエラーにする', () => {
  const app = new cdk.App();
  const stack = new cdk.Stack(app, 'Stack');
  new logs.LogGroup(stack, 'Logs', { retention: logs.RetentionDays.INFINITE });
  cdk.Aspects.of(app).add(new LogRetentionChecker());
  app.synth();
  Annotations.fromStack(stack).hasError('/Stack/Logs/Resource', Match.stringLikeRegexp('期限なし'));
});
