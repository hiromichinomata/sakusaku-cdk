import * as cdk from 'aws-cdk-lib/core';
import { Match, Template } from 'aws-cdk-lib/assertions';
import { TaskApiStack } from '../lib/task-api-stack';

test('添付ファイルのバケットはバージョニングが有効', () => {
  const app = new cdk.App();
  const stack = new TaskApiStack(app, 'TestStack');
  const template = Template.fromStack(stack);

  template.hasResourceProperties('AWS::S3::Bucket', {
    VersioningConfiguration: { Status: 'Enabled' },
  });
});

test('添付ファイルのバケットは S3 管理のキーで暗号化する', () => {
  const app = new cdk.App();
  const stack = new TaskApiStack(app, 'TestStack');
  const template = Template.fromStack(stack);

  template.hasResourceProperties('AWS::S3::Bucket', {
    BucketEncryption: {
      ServerSideEncryptionConfiguration: [
        { ServerSideEncryptionByDefault: { SSEAlgorithm: 'AES256' } },
      ],
    },
  });
});

test('添付ファイルのバケットの論理 ID が変わっていない', () => {
  const app = new cdk.App();
  const stack = new TaskApiStack(app, 'TestStack');
  const template = Template.fromStack(stack);

  const buckets = template.findResources('AWS::S3::Bucket');
  expect(Object.keys(buckets)).toEqual(['Attachments87B238D3']);
});

test('GET /health は Node.js 26 の Lambda につながる', () => {
  const app = new cdk.App();
  const stack = new TaskApiStack(app, 'TestStack');
  const template = Template.fromStack(stack);

  template.hasResourceProperties('AWS::Lambda::Function', {
    Runtime: 'nodejs26.x',
    MemorySize: 256,
    Timeout: 10,
  });
  template.hasResourceProperties('AWS::ApiGateway::Method', {
    HttpMethod: 'GET',
    Integration: { Type: 'AWS_PROXY' },
  });
});

test('タスクのテーブルは id をパーティションキーにしたオンデマンド', () => {
  const app = new cdk.App();
  const stack = new TaskApiStack(app, 'TestStack');
  const template = Template.fromStack(stack);

  template.hasResourceProperties('AWS::DynamoDB::Table', {
    KeySchema: [{ AttributeName: 'id', KeyType: 'HASH' }],
    BillingMode: 'PAY_PER_REQUEST',
  });
});

test('タスクの Lambda はテーブルを読み書きできる', () => {
  const app = new cdk.App();
  const stack = new TaskApiStack(app, 'TestStack');
  const template = Template.fromStack(stack);

  template.hasResourceProperties('AWS::IAM::Policy', {
    PolicyDocument: {
      Statement: Match.arrayWith([
        Match.objectLike({
          Action: Match.arrayWith(['dynamodb:GetItem', 'dynamodb:PutItem']),
          Effect: 'Allow',
        }),
      ]),
    },
  });
});

test('タスクの登録と更新は、本文を API Gateway で検証する', () => {
  const app = new cdk.App();
  const stack = new TaskApiStack(app, 'TestStack');
  const template = Template.fromStack(stack);

  template.resourceCountIs('AWS::ApiGateway::RequestValidator', 1);
  for (const httpMethod of ['POST', 'PUT']) {
    template.hasResourceProperties('AWS::ApiGateway::Method', {
      HttpMethod: httpMethod,
      RequestValidatorId: Match.anyValue(),
      RequestModels: { 'application/json': Match.anyValue() },
    });
  }
});

test('タスクの Lambda のログは30日で消え、JSON で出る', () => {
  const app = new cdk.App();
  const stack = new TaskApiStack(app, 'TestStack');
  const template = Template.fromStack(stack);

  template.hasResourceProperties('AWS::Logs::LogGroup', { RetentionInDays: 30 });
  template.hasResourceProperties('AWS::Lambda::Function', {
    LoggingConfig: { LogFormat: 'JSON' },
  });
});

test('添付のバケットはスタックと一緒に消え、公開されず、古い版を30日で消す', () => {
  const app = new cdk.App();
  const stack = new TaskApiStack(app, 'TestStack');
  const template = Template.fromStack(stack);

  template.hasResource('AWS::S3::Bucket', {
    DeletionPolicy: 'Delete',
    Properties: Match.objectLike({
      PublicAccessBlockConfiguration: {
        BlockPublicAcls: true,
        BlockPublicPolicy: true,
        IgnorePublicAcls: true,
        RestrictPublicBuckets: true,
      },
      LifecycleConfiguration: {
        Rules: [Match.objectLike({ NoncurrentVersionExpiration: { NoncurrentDays: 30 } })],
      },
      CorsConfiguration: {
        CorsRules: [Match.objectLike({ AllowedOrigins: ['http://localhost:5173'] })],
      },
    }),
  });
  template.resourceCountIs('Custom::S3AutoDeleteObjects', 1);
});

test('通知のキューは3回失敗したらデッドレターキューへ送り、失敗した分だけをやり直す', () => {
  const app = new cdk.App();
  const stack = new TaskApiStack(app, 'TestStack');
  const template = Template.fromStack(stack);

  template.hasResourceProperties('AWS::SQS::Queue', {
    VisibilityTimeout: 60,
    RedrivePolicy: { maxReceiveCount: 3, deadLetterTargetArn: Match.anyValue() },
  });
  template.hasResourceProperties('AWS::Lambda::EventSourceMapping', {
    BatchSize: 10,
    FunctionResponseTypes: ['ReportBatchItemFailures'],
  });
});

test('タスクのテーブルの変更は、更新だけが状態変化のイベントの Lambda に届く', () => {
  const app = new cdk.App();
  const stack = new TaskApiStack(app, 'TestStack');
  const template = Template.fromStack(stack);

  template.hasResourceProperties('AWS::DynamoDB::Table', {
    StreamSpecification: { StreamViewType: 'NEW_AND_OLD_IMAGES' },
  });
  template.hasResourceProperties('AWS::Lambda::EventSourceMapping', {
    StartingPosition: 'LATEST',
    FilterCriteria: { Filters: [{ Pattern: JSON.stringify({ eventName: ['MODIFY'] }) }] },
  });
});

test('完了したタスクのイベントだけが SNS のトピックへ送られる', () => {
  const app = new cdk.App();
  const stack = new TaskApiStack(app, 'TestStack');
  const template = Template.fromStack(stack);

  template.hasResourceProperties('AWS::Events::Rule', {
    EventPattern: {
      source: ['task-api'],
      'detail-type': ['TaskStatusChanged'],
      detail: { to: ['done'] },
    },
    Targets: [Match.objectLike({ Arn: { Ref: Match.stringLikeRegexp('^TaskCompletedTopic') } })],
  });
  template.resourceCountIs('AWS::SNS::Subscription', 1);
});

test('期限切れのタスクを、毎日0時（日本時間）に Step Functions で処理する', () => {
  const app = new cdk.App();
  const stack = new TaskApiStack(app, 'TestStack');
  const template = Template.fromStack(stack);

  template.hasResourceProperties('AWS::DynamoDB::Table', {
    TimeToLiveSpecification: { AttributeName: 'expiresAt', Enabled: true },
    GlobalSecondaryIndexes: [
      Match.objectLike({
        IndexName: 'byStatusDue',
        KeySchema: [
          { AttributeName: 'status', KeyType: 'HASH' },
          { AttributeName: 'dueDate', KeyType: 'RANGE' },
        ],
      }),
    ],
  });
  template.resourceCountIs('AWS::StepFunctions::StateMachine', 1);
  template.hasResourceProperties('AWS::Scheduler::Schedule', {
    ScheduleExpression: 'cron(0 0 * * ? *)',
    ScheduleExpressionTimezone: 'Asia/Tokyo',
  });
});
