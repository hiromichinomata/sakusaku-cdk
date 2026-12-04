import { readFileSync } from 'node:fs';
import * as cdk from 'aws-cdk-lib/core';
import { Capture, Match, Template } from 'aws-cdk-lib/assertions';
import { loadConfig } from '../lib/config';
import { TaskApiStack } from '../lib/task-api-stack';
import { TaskDataStack } from '../lib/task-data-stack';

// スタックの合成（Lambda のバンドルを含む）は重いので、1回だけ作って使い回す
let template: Template; // TaskApiStack
let dataTemplate: Template; // TaskDataStack
beforeAll(() => {
  // cdk.json の context（機能フラグ）を読み込んで、cdk synth と同じテンプレートにする
  const { context } = JSON.parse(readFileSync('cdk.json', 'utf8'));
  const app = new cdk.App({ context });
  const config = loadConfig('dev');
  const data = new TaskDataStack(app, 'TestData', { env: config.env, config });
  const stack = new TaskApiStack(app, 'TestStack', {
    env: config.env,
    config,
    table: data.table,
    attachments: data.attachments,
  });
  dataTemplate = Template.fromStack(data);
  template = Template.fromStack(stack);
});

describe('添付ファイルのバケット', () => {
  test('バージョニングが有効で、S3 管理のキーで暗号化する', () => {
    dataTemplate.hasResourceProperties('AWS::S3::Bucket', {
      VersioningConfiguration: { Status: 'Enabled' },
      BucketEncryption: {
        ServerSideEncryptionConfiguration: [
          { ServerSideEncryptionByDefault: { SSEAlgorithm: 'AES256' } },
        ],
      },
    });
  });

  test('論理 ID が変わっていない', () => {
    const buckets = dataTemplate.findResources('AWS::S3::Bucket');
    expect(Object.keys(buckets)).toEqual(['Attachments87B238D3']);
  });

  test('スタックと一緒に消え、公開されず、古い版を30日で消す', () => {
    dataTemplate.hasResource('AWS::S3::Bucket', {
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
    dataTemplate.resourceCountIs('Custom::S3AutoDeleteObjects', 1);
  });
});

describe('API', () => {
  test('GET /health は Lambda につながる', () => {
    template.hasResourceProperties('AWS::ApiGateway::Method', {
      HttpMethod: 'GET',
      Integration: { Type: 'AWS_PROXY' },
    });
  });

  test('タスクの登録と更新は、本文を API Gateway で検証する', () => {
    template.resourceCountIs('AWS::ApiGateway::RequestValidator', 1);
    for (const httpMethod of ['POST', 'PUT']) {
      template.hasResourceProperties('AWS::ApiGateway::Method', {
        HttpMethod: httpMethod,
        RequestValidatorId: Match.anyValue(),
        RequestModels: { 'application/json': Match.anyValue() },
      });
    }
  });
});

describe('タスクのテーブル', () => {
  test('id をパーティションキーにしたオンデマンド', () => {
    dataTemplate.hasResourceProperties('AWS::DynamoDB::Table', {
      KeySchema: [{ AttributeName: 'id', KeyType: 'HASH' }],
      BillingMode: 'PAY_PER_REQUEST',
    });
  });

  test('タスクの Lambda は、自分のロールでテーブルを読み書きできる', () => {
    // タスクの Lambda のロールを捕まえる
    const role = new Capture();
    template.hasResourceProperties('AWS::Lambda::Function', {
      Environment: { Variables: Match.objectLike({ QUEUE_URL: Match.anyValue() }) },
      Role: { 'Fn::GetAtt': [role, 'Arn'] },
    });
    // そのロールに付いたポリシーに、読み書きの権限がある
    template.hasResourceProperties('AWS::IAM::Policy', {
      Roles: [{ Ref: role.asString() }],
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
});

describe('非同期の処理', () => {
  test('通知のキューは3回失敗したらデッドレターキューへ送り、失敗した分だけをやり直す', () => {
    template.hasResourceProperties('AWS::SQS::Queue', {
      VisibilityTimeout: 60,
      RedrivePolicy: { maxReceiveCount: 3, deadLetterTargetArn: Match.anyValue() },
    });
    template.hasResourceProperties('AWS::Lambda::EventSourceMapping', {
      BatchSize: 10,
      FunctionResponseTypes: ['ReportBatchItemFailures'],
    });
  });

  test('テーブルの変更は、更新だけが状態変化のイベントの Lambda に届く', () => {
    dataTemplate.hasResourceProperties('AWS::DynamoDB::Table', {
      StreamSpecification: { StreamViewType: 'NEW_AND_OLD_IMAGES' },
    });
    // フィルターは JSON の文字列なので、取り出して読んでから比べる
    const pattern = new Capture();
    template.hasResourceProperties('AWS::Lambda::EventSourceMapping', {
      StartingPosition: 'LATEST',
      FilterCriteria: { Filters: [{ Pattern: pattern }] },
    });
    expect(JSON.parse(pattern.asString())).toEqual({ eventName: ['MODIFY'] });
  });

  test('完了したタスクのイベントだけが SNS のトピックへ送られる', () => {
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
});

describe('通知の設定', () => {
  test('通知の Lambda には、設定の値ではなく置き場所の名前を渡し、そこだけを読ませる', () => {
    const role = new Capture();
    template.hasResourceProperties('AWS::Lambda::Function', {
      Environment: {
        Variables: Match.objectLike({
          CHANNEL_PARAMETER_NAME: '/task-api/dev/notification-channel',
          WEBHOOK_SECRET_NAME: 'task-api/dev/notification-webhook',
        }),
      },
      Role: { 'Fn::GetAtt': [role, 'Arn'] },
    });
    template.hasResourceProperties('AWS::IAM::Policy', {
      Roles: [{ Ref: role.asString() }],
      PolicyDocument: {
        Statement: Match.arrayWith([
          Match.objectLike({
            Action: Match.arrayWith(['ssm:GetParameter']),
            Resource:
              'arn:aws:ssm:us-east-1:000000000000:parameter/task-api/dev/notification-channel',
          }),
          Match.objectLike({
            Action: Match.arrayWith(['secretsmanager:GetSecretValue']),
            Resource:
              'arn:aws:secretsmanager:us-east-1:000000000000:secret:task-api/dev/notification-webhook-??????',
          }),
        ]),
      },
    });
  });
});

describe('運用', () => {
  test('通知のデッドレターキューに1件でも入ったら、アラームのトピックへ知らせる', () => {
    const topic = new Capture();
    template.hasResourceProperties('AWS::CloudWatch::Alarm', {
      MetricName: 'ApproximateNumberOfMessagesVisible',
      Threshold: 1,
      ComparisonOperator: 'GreaterThanOrEqualToThreshold',
      AlarmActions: [{ Ref: topic }],
    });
    expect(topic.asString()).toMatch(/^AlarmTopic/);
  });

  test('アラームは3つで、どれも鳴ったときと戻ったときに知らせる', () => {
    const alarms = template.findResources('AWS::CloudWatch::Alarm');
    expect(Object.keys(alarms)).toHaveLength(3);
    for (const alarm of Object.values(alarms)) {
      expect(alarm.Properties.AlarmActions).toHaveLength(1);
      expect(alarm.Properties.OKActions).toHaveLength(1);
    }
  });
});

describe('定期実行', () => {
  test('期限切れのタスクを、毎日0時（日本時間）に Step Functions で処理する', () => {
    dataTemplate.hasResourceProperties('AWS::DynamoDB::Table', {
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
});

describe('Lambda 関数', () => {
  test('自分で書いた関数は6つ', () => {
    const own = template.findResources('AWS::Lambda::Function', {
      Properties: { Runtime: 'nodejs26.x' },
    });
    expect(Object.keys(own)).toHaveLength(6);
  });

  test('自分で書いた関数は、JSON ログで、ログを1か月で消す', () => {
    const resources = template.toJSON().Resources;
    const own = template.findResources('AWS::Lambda::Function', {
      Properties: { Runtime: 'nodejs26.x' },
    });
    // 関数ごとに、ログの形式と、ロググループの保持期間を集める
    const settings = Object.entries(own).map(([id, fn]) => {
      const logGroupId = fn.Properties.LoggingConfig?.LogGroup?.Ref;
      return {
        id,
        logFormat: fn.Properties.LoggingConfig?.LogFormat,
        retentionInDays: resources[logGroupId]?.Properties.RetentionInDays,
      };
    });
    // 決まりに合わない関数を、まとめて表示する
    const wrong = settings.filter((s) => s.logFormat !== 'JSON' || s.retentionInDays !== 30);
    expect(wrong).toEqual([]);
  });
});
