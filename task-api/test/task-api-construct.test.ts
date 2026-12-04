import * as cdk from 'aws-cdk-lib/core';
import { Match, Template } from 'aws-cdk-lib/assertions';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as sqs from 'aws-cdk-lib/aws-sqs';
import { TaskApi, TaskApiProps } from '../lib/task-api';

// テーブル・バケット・キューを用意して、TaskApi だけを置いたスタックを作る
function setup(props: Partial<TaskApiProps> = {}) {
  const stack = new cdk.Stack();
  const table = new dynamodb.Table(stack, 'Table', {
    partitionKey: { name: 'id', type: dynamodb.AttributeType.STRING },
  });
  const taskApi = new TaskApi(stack, 'TaskApi', {
    table,
    attachmentsBucket: new s3.Bucket(stack, 'Bucket'),
    notificationsQueue: new sqs.Queue(stack, 'Queue'),
    ...props,
  });
  return { taskApi, template: Template.fromStack(stack) };
}

test('Lambda 関数3つと、8つのメソッドを作る', () => {
  const { template } = setup();
  template.resourceCountIs('AWS::Lambda::Function', 3);
  template.resourceCountIs('AWS::ApiGateway::Method', 8);
});

test('ステージの名前は、初期値が prod で、props で変えられる', () => {
  setup().template.hasResourceProperties('AWS::ApiGateway::Stage', { StageName: 'prod' });
  setup({ stageName: 'dev' }).template.hasResourceProperties('AWS::ApiGateway::Stage', {
    StageName: 'dev',
  });
});

test('Emulator の接続先を渡したときだけ、添付の Lambda に Emulator 向けの設定が入る', () => {
  const emulatorSetting = {
    Environment: {
      Variables: Match.objectLike({ S3_PUBLIC_ENDPOINT: 'https://127.0.0.1:9297' }),
    },
  };
  setup({ emulatorEndpoint: 'https://127.0.0.1:9297' }).template.hasResourceProperties(
    'AWS::Lambda::Function',
    emulatorSetting,
  );
  expect(
    Object.keys(setup().template.findResources('AWS::Lambda::Function', { Properties: emulatorSetting })),
  ).toHaveLength(0);
});

test('metricServerErrors は、この API の 5XX の数', () => {
  const { taskApi } = setup();
  const metric = taskApi.metricServerErrors();
  expect(metric.namespace).toBe('AWS/ApiGateway');
  expect(metric.metricName).toBe('5XXError');
});
