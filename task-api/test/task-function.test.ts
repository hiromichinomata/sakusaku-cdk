import * as cdk from 'aws-cdk-lib/core';
import { Match, Template } from 'aws-cdk-lib/assertions';
import { TaskFunction } from '../lib/task-function';

test('TaskFunction は Node.js 26・JSON ログで、ログは1か月で消える', () => {
  const stack = new cdk.Stack();
  new TaskFunction(stack, 'Hello', { entry: 'lambda/health.ts' });
  const template = Template.fromStack(stack);

  template.hasResourceProperties('AWS::Lambda::Function', {
    Runtime: 'nodejs26.x',
    MemorySize: 256,
    Timeout: 10,
    LoggingConfig: { LogFormat: 'JSON', LogGroup: { Ref: Match.stringLikeRegexp('^HelloLogs') } },
  });
  template.hasResource('AWS::Logs::LogGroup', {
    Properties: { RetentionInDays: 30 },
    DeletionPolicy: 'Delete',
  });
});

test('TaskFunction の初期値は、props で変えられる', () => {
  const stack = new cdk.Stack();
  new TaskFunction(stack, 'Hello', {
    entry: 'lambda/health.ts',
    timeout: cdk.Duration.seconds(30),
  });
  const template = Template.fromStack(stack);

  template.hasResourceProperties('AWS::Lambda::Function', { Timeout: 30, MemorySize: 256 });
});
