import * as cdk from 'aws-cdk-lib/core';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as sqs from 'aws-cdk-lib/aws-sqs';
import * as ssm from 'aws-cdk-lib/aws-ssm';
import * as secretsmanager from 'aws-cdk-lib/aws-secretsmanager';
import * as lambdaEventSources from 'aws-cdk-lib/aws-lambda-event-sources';
import * as events from 'aws-cdk-lib/aws-events';
import * as targets from 'aws-cdk-lib/aws-events-targets';
import * as sns from 'aws-cdk-lib/aws-sns';
import * as subscriptions from 'aws-cdk-lib/aws-sns-subscriptions';
import * as cloudwatch from 'aws-cdk-lib/aws-cloudwatch';
import * as cloudwatchActions from 'aws-cdk-lib/aws-cloudwatch-actions';
import * as sfn from 'aws-cdk-lib/aws-stepfunctions';
import * as sfnTasks from 'aws-cdk-lib/aws-stepfunctions-tasks';
import * as scheduler from 'aws-cdk-lib/aws-scheduler';
import * as schedulerTargets from 'aws-cdk-lib/aws-scheduler-targets';
import { Construct } from 'constructs';
import { TaskApiConfig } from './config';
import { TaskApi } from './task-api';
import { TaskFunction } from './task-function';

export interface TaskApiStackProps extends cdk.StackProps {
  readonly config: TaskApiConfig;
  /** タスクのテーブル（TaskDataStack） */
  readonly table: dynamodb.ITable;
  /** 添付ファイルのバケット（TaskDataStack） */
  readonly attachments: s3.IBucket;
}

// API と、非同期・定期実行の処理を置くスタック
export class TaskApiStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props: TaskApiStackProps) {
    super(scope, id, props);

    const { config, table, attachments } = props;
    // キューとトピックへの TLS を使わない呼び出しを断る。
    // Emulator の中の配信（キューから Lambda・SNS からキュー）は断られてしまうので、Emulator では付けない
    const enforceSSL = config.emulatorEndpoint === undefined;

    // 通知のキューと、処理できなかったメッセージを置くデッドレターキュー
    const notificationsDlq = new sqs.Queue(this, 'NotificationsDlq', {
      retentionPeriod: cdk.Duration.days(14),
      enforceSSL,
    });
    const notificationsQueue = new sqs.Queue(this, 'NotificationsQueue', {
      queueName: 'task-notifications',
      enforceSSL,
      visibilityTimeout: cdk.Duration.seconds(60),
      retentionPeriod: cdk.Duration.days(4),
      deadLetterQueue: { queue: notificationsDlq, maxReceiveCount: 3 },
    });

    // 通知の設定。値は deploy の外で入れる（scripts/put-settings.sh）
    const channelParameter = ssm.StringParameter.fromStringParameterName(
      this,
      'NotificationChannel',
      `/task-api/${config.envName}/notification-channel`,
    );
    const webhookSecret = secretsmanager.Secret.fromSecretNameV2(
      this,
      'NotificationWebhook',
      `task-api/${config.envName}/notification-webhook`,
    );

    // キューから通知を受け取って処理する Lambda 関数
    const notifierFunction = new TaskFunction(this, 'NotifierFunction', {
      entry: 'lambda/notifier.ts',
      environment: {
        TABLE_NAME: table.tableName,
        // 値ではなく、置き場所の名前を渡す（値は実行時に読む）
        CHANNEL_PARAMETER_NAME: channelParameter.parameterName,
        WEBHOOK_SECRET_NAME: webhookSecret.secretName,
      },
    });
    channelParameter.grantRead(notifierFunction);
    webhookSecret.grantRead(notifierFunction);
    table.grantWriteData(notifierFunction);
    notifierFunction.addEventSource(
      new lambdaEventSources.SqsEventSource(notificationsQueue, {
        batchSize: 10,
        reportBatchItemFailures: true,
      }),
    );

    // タスクのイベントを流すイベントバス
    const taskEventBus = new events.EventBus(this, 'TaskEventBus', {
      eventBusName: 'task-events',
    });

    // テーブルの変更から、状態が変わったイベントを作る Lambda 関数
    const taskEventsFunction = new TaskFunction(this, 'TaskEventsFunction', {
      entry: 'lambda/task-events.ts',
      environment: {
        EVENT_BUS_NAME: taskEventBus.eventBusName,
      },
    });
    taskEventBus.grantPutEventsTo(taskEventsFunction);
    taskEventsFunction.addEventSource(
      new lambdaEventSources.DynamoEventSource(table, {
        startingPosition: lambda.StartingPosition.LATEST,
        batchSize: 10,
        retryAttempts: 3,
        reportBatchItemFailures: true,
        // 更新（MODIFY）だけを受け取る。登録・削除では呼ばれない
        filters: [lambda.FilterCriteria.filter({ eventName: lambda.FilterRule.isEqual('MODIFY') })],
      }),
    );

    // すべてのタスクのイベントを、ログに残す（中身を見るため）
    const taskEventsLog = new logs.LogGroup(this, 'TaskEventsLog', {
      retention: logs.RetentionDays.ONE_WEEK,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });
    new events.Rule(this, 'AllTaskEventsRule', {
      eventBus: taskEventBus,
      eventPattern: { source: ['task-api'] },
      targets: [new targets.CloudWatchLogGroup(taskEventsLog)],
    });

    // 完了したタスクを、SNS で複数の受け手に配る
    const taskCompletedTopic = new sns.Topic(this, 'TaskCompletedTopic', { enforceSSL });
    const completedTasksQueue = new sqs.Queue(this, 'CompletedTasksQueue', {
      retentionPeriod: cdk.Duration.days(4),
      enforceSSL,
    });
    cdk.Validations.of(completedTasksQueue).acknowledge({
      id: 'AwsSolutions::AwsSolutions-SQS3',
      reason: '配信を確かめるためのキューで、処理する Lambda がないのでデッドレターキューは要らない',
    });
    taskCompletedTopic.addSubscription(
      new subscriptions.SqsSubscription(completedTasksQueue, { rawMessageDelivery: true }),
    );
    const notifyEmail = this.node.tryGetContext('notifyEmail');
    if (notifyEmail) {
      taskCompletedTopic.addSubscription(new subscriptions.EmailSubscription(notifyEmail));
    }
    new events.Rule(this, 'TaskCompletedRule', {
      eventBus: taskEventBus,
      eventPattern: {
        source: ['task-api'],
        detailType: ['TaskStatusChanged'],
        detail: { to: ['done'] },
      },
      targets: [new targets.SnsTopic(taskCompletedTopic, { message: events.RuleTargetInput.fromEventPath('$.detail') })],
    });

    // 期限切れのタスクを探す Lambda 関数
    const findOverdueFunction = new TaskFunction(this, 'FindOverdueFunction', {
      entry: 'lambda/find-overdue.ts',
      timeout: cdk.Duration.seconds(30),
      environment: {
        TABLE_NAME: table.tableName,
        INDEX_NAME: 'byStatusDue',
      },
    });
    table.grantReadData(findOverdueFunction);

    // 期限切れの処理の手順：探す → 1件ずつ expired にする
    const findOverdue = sfnTasks.LambdaInvoke.jsonata(this, 'FindOverdueTasks', {
      lambdaFunction: findOverdueFunction,
      outputs: '{% $states.result.Payload %}',
    });
    const markExpired = sfnTasks.DynamoUpdateItem.jsonata(this, 'MarkExpired', {
      table,
      key: { id: sfnTasks.DynamoAttributeValue.fromString('{% $states.input.id %}') },
      updateExpression: 'SET #status = :expired, expiredAt = :now, expiresAt = :ttl',
      // 探した後で状態が変わっていたら、書き換えない
      conditionExpression: '#status = :was',
      expressionAttributeNames: { '#status': 'status' },
      expressionAttributeValues: {
        ':expired': sfnTasks.DynamoAttributeValue.fromString('expired'),
        ':was': sfnTasks.DynamoAttributeValue.fromString('{% $states.input.status %}'),
        ':now': sfnTasks.DynamoAttributeValue.fromString('{% $states.context.State.EnteredTime %}'),
        // 30日後に TTL で消す（UNIX 時間の秒）
        ':ttl': sfnTasks.DynamoAttributeValue.numberFromString(
          '{% $string($floor($toMillis($states.context.State.EnteredTime) / 1000) + 2592000) %}',
        ),
      },
      outputs: { id: '{% $states.input.id %}', result: 'expired' },
    });
    // 探した後で状態が変わっていた（条件に合わなかった）ら、飛ばしたことにする
    markExpired.addCatch(sfn.Pass.jsonata(this, 'AlreadyChanged'), {
      errors: ['DynamoDB.ConditionalCheckFailedException'],
      outputs: { id: '{% $states.input.id %}', result: 'skipped' },
    });
    const expireEach = sfn.Map.jsonata(this, 'ExpireEach', {
      items: sfn.ProvideItems.jsonata('{% $states.input.tasks %}'),
      maxConcurrency: 5,
    });
    expireEach.itemProcessor(markExpired);

    const expireStateMachine = new sfn.StateMachine(this, 'ExpireTasksStateMachine', {
      queryLanguage: sfn.QueryLanguage.JSONATA,
      definitionBody: sfn.DefinitionBody.fromChainable(findOverdue.next(expireEach)),
      timeout: cdk.Duration.minutes(5),
      // 実行の記録をすべてログに残し、X-Ray でたどれるようにする
      logs: {
        destination: new logs.LogGroup(this, 'ExpireTasksStateMachineLogs', {
          retention: logs.RetentionDays.ONE_MONTH,
          removalPolicy: cdk.RemovalPolicy.DESTROY,
        }),
        level: sfn.LogLevel.ALL,
      },
      tracingEnabled: true,
    });

    // 毎日 0 時（日本時間）に、期限切れの処理を始める
    new scheduler.Schedule(this, 'ExpireTasksSchedule', {
      schedule: scheduler.ScheduleExpression.cron({
        minute: '0',
        hour: '0',
        timeZone: cdk.TimeZone.ASIA_TOKYO,
      }),
      target: new schedulerTargets.StepFunctionsStartExecution(expireStateMachine, {}),
      description: 'Mark overdue tasks as expired',
    });

    // REST API と、その裏の Lambda 関数
    const taskApi = new TaskApi(this, 'TaskApi', {
      table,
      attachmentsBucket: attachments,
      notificationsQueue,
      emulatorEndpoint: config.emulatorEndpoint,
    });

    // アラームの知らせ先。cdk deploy -c alarmEmail=… でメールも送る
    const alarmTopic = new sns.Topic(this, 'AlarmTopic', { enforceSSL });
    const alarmEmail = this.node.tryGetContext('alarmEmail');
    if (alarmEmail) {
      alarmTopic.addSubscription(new subscriptions.EmailSubscription(alarmEmail));
    }

    // 処理できなかった通知が、デッドレターキューに1件でも入ったら
    const dlqAlarm = notificationsDlq
      .metricApproximateNumberOfMessagesVisible({
        period: cdk.Duration.minutes(1),
        statistic: cloudwatch.Stats.MAXIMUM,
      })
      .createAlarm(this, 'NotificationsDlqAlarm', {
        alarmDescription: 'Notifications are waiting in the dead-letter queue',
        threshold: 1,
        evaluationPeriods: 1,
        comparisonOperator: cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
      });

    // API が 5XX を返したら
    const serverErrorAlarm = taskApi
      .metricServerErrors({ period: cdk.Duration.minutes(5), statistic: cloudwatch.Stats.SUM })
      .createAlarm(this, 'ApiServerErrorAlarm', {
        alarmDescription: 'The task API returned 5XX errors',
        threshold: 1,
        evaluationPeriods: 1,
        comparisonOperator: cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
      });

    // 通知の Lambda が ERROR のログを書いたら（第7章の JSON ログの level を数える）
    const notifierErrorLogs = notifierFunction.logGroup
      .addMetricFilter('ErrorLogs', {
        filterPattern: logs.FilterPattern.stringValue('$.level', '=', 'ERROR'),
        metricNamespace: 'TaskApi',
        metricName: 'NotifierErrorLogs',
        metricValue: '1',
      })
      .metric({ period: cdk.Duration.minutes(1), statistic: cloudwatch.Stats.SUM });
    const notifierErrorAlarm = notifierErrorLogs.createAlarm(this, 'NotifierErrorLogsAlarm', {
      alarmDescription: 'The notifier wrote ERROR logs',
      threshold: 1,
      evaluationPeriods: 1,
      comparisonOperator: cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
      treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
    });

    const alarms = [dlqAlarm, serverErrorAlarm, notifierErrorAlarm];
    for (const alarm of alarms) {
      alarm.addAlarmAction(new cloudwatchActions.SnsAction(alarmTopic));
      alarm.addOkAction(new cloudwatchActions.SnsAction(alarmTopic));
    }

    // ダッシュボード（タイトルは英語。Emulator はテンプレートの日本語を ? にする）
    new cloudwatch.Dashboard(this, 'Dashboard', {
      dashboardName: `task-api-${config.envName}`,
      defaultInterval: cdk.Duration.hours(3),
      widgets: [
        [
          new cloudwatch.AlarmStatusWidget({ title: 'Alarms', alarms, width: 24, height: 3 }),
        ],
        [
          new cloudwatch.GraphWidget({
            title: 'API requests and 5XX',
            left: [taskApi.metricRequests({ statistic: cloudwatch.Stats.SUM })],
            right: [taskApi.metricServerErrors({ statistic: cloudwatch.Stats.SUM })],
          }),
          new cloudwatch.GraphWidget({
            title: 'API latency (p90)',
            left: [taskApi.metricLatency({ statistic: cloudwatch.Stats.p(90) })],
          }),
        ],
        [
          new cloudwatch.GraphWidget({
            title: 'Notification queues',
            left: [
              notificationsQueue.metricApproximateNumberOfMessagesVisible(),
              notificationsDlq.metricApproximateNumberOfMessagesVisible(),
            ],
          }),
          new cloudwatch.GraphWidget({
            title: 'Notifier function',
            left: [notifierFunction.metricInvocations(), notifierFunction.metricErrors()],
            right: [notifierFunction.metricDuration({ statistic: cloudwatch.Stats.p(90) })],
          }),
        ],
      ],
    });
    new cdk.CfnOutput(this, 'AlarmTopicArn', { value: alarmTopic.topicArn });

    // cdk-nag の指摘のうち、理由があって受け入れるもの
    const acknowledged: [string, string][] = [
      [
        'AwsSolutions-IAM5[Resource::TaskDataStack:ExportsOutputFnGetAttTasks0BA6A452ArnC774C3BE/index/*]',
        'テーブルの grant は、インデックス（GSI）も読み書きできるようにする',
      ],
    ];
    if (!enforceSSL) {
      acknowledged.push(
        ['AwsSolutions-SQS4', 'Emulator の中の配信は TLS を使わないので、Emulator でだけ外す'],
        ['AwsSolutions-SNS3', 'Emulator の中の配信は TLS を使わないので、Emulator でだけ外す'],
      );
    }
    for (const [id, reason] of acknowledged) {
      cdk.Validations.of(this).acknowledge({ id: `AwsSolutions::${id}`, reason });
    }
    cdk.Validations.of(taskEventsFunction.role!).acknowledge({
      id: 'AwsSolutions::AwsSolutions-IAM5[Resource::*]',
      reason: 'ストリームの一覧（dynamodb:ListStreams）は、リソースを絞れない',
    });
    cdk.Validations.of(expireStateMachine).acknowledge({
      id: 'AwsSolutions::AwsSolutions-IAM5[Resource::*]',
      reason: 'X-Ray への書き込みは、リソースを絞れない',
    });
    cdk.Validations.of(expireStateMachine).acknowledge({
      id: 'AwsSolutions::AwsSolutions-IAM5[Resource::<FindOverdueFunctionF0CEECA4.Arn>:*]',
      reason: 'Lambda の版（バージョン）も呼べるように、CDK が付ける',
    });
    // CDK が作るカスタムリソース（イベントをロググループに書く許可を付ける）は、中身を変えられない
    for (const child of this.node.children) {
      if (
        child.node.id === 'AWS679f53fac002430cb0da5b7982bd2287' ||
        child.node.id.startsWith('EventsLogGroupPolicy')
      ) {
        for (const id of [
          'AwsSolutions-L1',
          'AwsSolutions-IAM4[Policy::arn:<AWS::Partition>:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole]',
          'AwsSolutions-IAM5[Resource::*]',
        ]) {
          cdk.Validations.of(child).acknowledge({
            id: `AwsSolutions::${id}`,
            reason: 'CDK が作るカスタムリソースで、設定を変えられない',
          });
        }
      }
    }

    new cdk.CfnOutput(this, 'ApiId', { value: taskApi.restApiId });
    new cdk.CfnOutput(this, 'ApiUrl', { value: taskApi.url });
    new cdk.CfnOutput(this, 'TableName', { value: table.tableName });
    new cdk.CfnOutput(this, 'BucketName', { value: attachments.bucketName });
    new cdk.CfnOutput(this, 'QueueUrl', { value: notificationsQueue.queueUrl });
    new cdk.CfnOutput(this, 'DlqUrl', { value: notificationsDlq.queueUrl });
    new cdk.CfnOutput(this, 'TaskEventsLogName', { value: taskEventsLog.logGroupName });
    new cdk.CfnOutput(this, 'CompletedTasksQueueUrl', { value: completedTasksQueue.queueUrl });
    new cdk.CfnOutput(this, 'TaskCompletedTopicArn', { value: taskCompletedTopic.topicArn });
    new cdk.CfnOutput(this, 'ExpireStateMachineArn', { value: expireStateMachine.stateMachineArn });
  }
}
