import { readFileSync } from 'node:fs';
import * as cdk from 'aws-cdk-lib/core';
import { Match, Template } from 'aws-cdk-lib/assertions';
import { loadConfig } from '../lib/config';
import { TaskApiStack } from '../lib/task-api-stack';
import { TaskDataStack } from '../lib/task-data-stack';

// 環境の名前を渡して、2つのスタックのテンプレートを作る
function synth(envName: string) {
  const { context } = JSON.parse(readFileSync('cdk.json', 'utf8'));
  const app = new cdk.App({ context });
  const config = loadConfig(envName);
  const data = new TaskDataStack(app, 'TaskDataStack', { env: config.env, config });
  const api = new TaskApiStack(app, 'TaskApiStack', {
    env: config.env,
    config,
    table: data.table,
    attachments: data.attachments,
  });
  return { data: Template.fromStack(data), api: Template.fromStack(api) };
}

test('開発では、テーブルもバケットもスタックと一緒に消える', () => {
  const { data } = synth('dev');
  data.hasResource('AWS::DynamoDB::Table', { DeletionPolicy: 'Delete' });
  data.hasResource('AWS::S3::Bucket', { DeletionPolicy: 'Delete' });
  data.resourceCountIs('Custom::S3AutoDeleteObjects', 1);
});

test('本番では、テーブルもバケットも残し、中身を消す仕組みも作らない', () => {
  const { data } = synth('prod');
  data.hasResource('AWS::DynamoDB::Table', { DeletionPolicy: 'Retain' });
  data.hasResource('AWS::S3::Bucket', { DeletionPolicy: 'Retain' });
  data.resourceCountIs('Custom::S3AutoDeleteObjects', 0);
});

test('本番の Lambda には、Emulator 向けの設定が入らない', () => {
  const { api } = synth('prod');
  const emulatorSetting = {
    Properties: {
      Environment: { Variables: Match.objectLike({ S3_PUBLIC_ENDPOINT: Match.anyValue() }) },
    },
  };
  expect(Object.keys(api.findResources('AWS::Lambda::Function', emulatorSetting))).toHaveLength(0);
});

test('知らない環境の名前は、合成の前に止める', () => {
  expect(() => loadConfig('staging')).toThrow('環境 staging の設定がありません');
});
