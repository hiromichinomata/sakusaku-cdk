import * as cdk from 'aws-cdk-lib/core';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as nodejs from 'aws-cdk-lib/aws-lambda-nodejs';
import * as apigateway from 'aws-cdk-lib/aws-apigateway';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as sqs from 'aws-cdk-lib/aws-sqs';
import * as lambdaEventSources from 'aws-cdk-lib/aws-lambda-event-sources';
import * as events from 'aws-cdk-lib/aws-events';
import * as targets from 'aws-cdk-lib/aws-events-targets';
import * as sns from 'aws-cdk-lib/aws-sns';
import * as subscriptions from 'aws-cdk-lib/aws-sns-subscriptions';
import * as sfn from 'aws-cdk-lib/aws-stepfunctions';
import * as sfnTasks from 'aws-cdk-lib/aws-stepfunctions-tasks';
import * as scheduler from 'aws-cdk-lib/aws-scheduler';
import * as schedulerTargets from 'aws-cdk-lib/aws-scheduler-targets';
import { Construct } from 'constructs';

export class TaskApiStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    // タスクの添付ファイルを置くバケット
    const attachments = new s3.Bucket(this, 'Attachments', {
      versioned: true,
      enforceSSL: true,
      encryption: s3.BucketEncryption.S3_MANAGED,
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
      cors: [
        {
          allowedOrigins: ['http://localhost:5173'],
          allowedMethods: [s3.HttpMethods.GET, s3.HttpMethods.PUT],
          allowedHeaders: ['*'],
          maxAge: 3000,
        },
      ],
      lifecycleRules: [
        {
          id: 'expire-old-versions',
          noncurrentVersionExpiration: cdk.Duration.days(30),
          abortIncompleteMultipartUploadAfter: cdk.Duration.days(7),
        },
      ],
    });

    // GET /health の Lambda 関数
    const healthFunction = new nodejs.NodejsFunction(this, 'HealthFunction', {
      entry: 'lambda/health.ts',
      runtime: lambda.Runtime.NODEJS_26_X,
      memorySize: 256,
      timeout: cdk.Duration.seconds(10),
    });

    // タスクを保存するテーブル
    const table = new dynamodb.Table(this, 'Tasks', {
      partitionKey: { name: 'id', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      stream: dynamodb.StreamViewType.NEW_AND_OLD_IMAGES,
      timeToLiveAttribute: 'expiresAt',
    });
    // 状態と期限で探すためのインデックス（dueDate のないタスクは入らない）
    table.addGlobalSecondaryIndex({
      indexName: 'byStatusDue',
      partitionKey: { name: 'status', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'dueDate', type: dynamodb.AttributeType.STRING },
      projectionType: dynamodb.ProjectionType.KEYS_ONLY,
    });

    // 通知のキューと、処理できなかったメッセージを置くデッドレターキュー
    const notificationsDlq = new sqs.Queue(this, 'NotificationsDlq', {
      retentionPeriod: cdk.Duration.days(14),
    });
    const notificationsQueue = new sqs.Queue(this, 'NotificationsQueue', {
      queueName: 'task-notifications',
      visibilityTimeout: cdk.Duration.seconds(60),
      retentionPeriod: cdk.Duration.days(4),
      deadLetterQueue: { queue: notificationsDlq, maxReceiveCount: 3 },
    });

    // /tasks の Lambda 関数のログ（1か月で消す）
    const tasksLogGroup = new logs.LogGroup(this, 'TasksFunctionLogs', {
      retention: logs.RetentionDays.ONE_MONTH,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    // /tasks の Lambda 関数
    const tasksFunction = new nodejs.NodejsFunction(this, 'TasksFunction', {
      entry: 'lambda/tasks.ts',
      runtime: lambda.Runtime.NODEJS_26_X,
      memorySize: 256,
      timeout: cdk.Duration.seconds(10),
      environment: {
        TABLE_NAME: table.tableName,
        QUEUE_URL: notificationsQueue.queueUrl,
      },
      logGroup: tasksLogGroup,
      loggingFormat: lambda.LoggingFormat.JSON,
    });
    table.grantReadWriteData(tasksFunction);
    notificationsQueue.grantSendMessages(tasksFunction);

    // キューから通知を受け取って処理する Lambda 関数
    const notifierFunction = new nodejs.NodejsFunction(this, 'NotifierFunction', {
      entry: 'lambda/notifier.ts',
      runtime: lambda.Runtime.NODEJS_26_X,
      memorySize: 256,
      timeout: cdk.Duration.seconds(10),
      environment: {
        TABLE_NAME: table.tableName,
      },
      loggingFormat: lambda.LoggingFormat.JSON,
    });
    table.grantWriteData(notifierFunction);
    notifierFunction.addEventSource(
      new lambdaEventSources.SqsEventSource(notificationsQueue, {
        batchSize: 10,
        reportBatchItemFailures: true,
      }),
    );

    // Emulator（アカウント 000000000000）に deploy するときだけ使う設定
    const onEmulator = this.account === '000000000000';

    // 添付ファイルの署名付き URL を返す Lambda 関数
    const attachmentsFunction = new nodejs.NodejsFunction(this, 'AttachmentsFunction', {
      entry: 'lambda/attachments.ts',
      runtime: lambda.Runtime.NODEJS_26_X,
      memorySize: 256,
      timeout: cdk.Duration.seconds(10),
      environment: {
        BUCKET_NAME: attachments.bucketName,
        TABLE_NAME: table.tableName,
        ...(onEmulator && {
          S3_PUBLIC_ENDPOINT: 'https://127.0.0.1:9297',
          AWS_LAMBDA_NODEJS_NO_GLOBAL_AWSLAMBDA: 'true',
        }),
      },
      loggingFormat: lambda.LoggingFormat.JSON,
      // S3 の SDK（署名付き URL の部品を含む）はバンドルに入れる
      bundling: {
        externalModules: ['@aws-sdk/client-dynamodb', '@aws-sdk/lib-dynamodb'],
      },
    });
    attachments.grantPut(attachmentsFunction);
    attachments.grantRead(attachmentsFunction);
    table.grantReadData(attachmentsFunction);

    // タスクのイベントを流すイベントバス
    const taskEventBus = new events.EventBus(this, 'TaskEventBus', {
      eventBusName: 'task-events',
    });

    // テーブルの変更から、状態が変わったイベントを作る Lambda 関数
    const taskEventsFunction = new nodejs.NodejsFunction(this, 'TaskEventsFunction', {
      entry: 'lambda/task-events.ts',
      runtime: lambda.Runtime.NODEJS_26_X,
      memorySize: 256,
      timeout: cdk.Duration.seconds(10),
      environment: {
        EVENT_BUS_NAME: taskEventBus.eventBusName,
      },
      loggingFormat: lambda.LoggingFormat.JSON,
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
    const taskCompletedTopic = new sns.Topic(this, 'TaskCompletedTopic');
    const completedTasksQueue = new sqs.Queue(this, 'CompletedTasksQueue', {
      retentionPeriod: cdk.Duration.days(4),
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
    const findOverdueFunction = new nodejs.NodejsFunction(this, 'FindOverdueFunction', {
      entry: 'lambda/find-overdue.ts',
      runtime: lambda.Runtime.NODEJS_26_X,
      memorySize: 256,
      timeout: cdk.Duration.seconds(30),
      environment: {
        TABLE_NAME: table.tableName,
        INDEX_NAME: 'byStatusDue',
      },
      loggingFormat: lambda.LoggingFormat.JSON,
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
    });

    // 毎日 0 時（日本時間）に、期限切れの処理を始める
    new scheduler.Schedule(this, 'ExpireTasksSchedule', {
      schedule: scheduler.ScheduleExpression.cron({
        minute: '0',
        hour: '0',
        timeZone: cdk.TimeZone.ASIA_TOKYO,
      }),
      target: new schedulerTargets.StepFunctionsStartExecution(expireStateMachine, {}),
      description: '期限切れのタスクを expired にする',
    });

    // REST API
    const api = new apigateway.RestApi(this, 'TaskApi', {
      restApiName: 'task-api',
    });
    api.root
      .addResource('health')
      .addMethod('GET', new apigateway.LambdaIntegration(healthFunction));

    // リクエストの本文の形（JSON Schema）
    const createTaskModel = api.addModel('CreateTaskModel', {
      modelName: 'CreateTask',
      contentType: 'application/json',
      schema: {
        type: apigateway.JsonSchemaType.OBJECT,
        required: ['title'],
        properties: {
          title: { type: apigateway.JsonSchemaType.STRING, minLength: 1, maxLength: 100 },
          dueDate: { type: apigateway.JsonSchemaType.STRING, pattern: '^\\d{4}-\\d{2}-\\d{2}$' },
        },
      },
    });
    const updateTaskModel = api.addModel('UpdateTaskModel', {
      modelName: 'UpdateTask',
      contentType: 'application/json',
      schema: {
        type: apigateway.JsonSchemaType.OBJECT,
        required: ['title', 'status'],
        properties: {
          title: { type: apigateway.JsonSchemaType.STRING, minLength: 1, maxLength: 100 },
          status: { type: apigateway.JsonSchemaType.STRING, enum: ['todo', 'doing', 'done'] },
        },
      },
    });
    const bodyValidator = api.addRequestValidator('BodyValidator', {
      validateRequestBody: true,
    });
    // 検証で弾いたときの返事に、どこが違うかを入れる
    api.addGatewayResponse('BadRequestBody', {
      type: apigateway.ResponseType.BAD_REQUEST_BODY,
      templates: {
        'application/json': '{"message": "$context.error.validationErrorString"}',
      },
    });

    const tasksIntegration = new apigateway.LambdaIntegration(tasksFunction);
    const tasks = api.root.addResource('tasks');
    tasks.addMethod('GET', tasksIntegration);
    tasks.addMethod('POST', tasksIntegration, {
      requestValidator: bodyValidator,
      requestModels: { 'application/json': createTaskModel },
    });
    const task = tasks.addResource('{id}');
    task.addMethod('GET', tasksIntegration);
    task.addMethod('PUT', tasksIntegration, {
      requestValidator: bodyValidator,
      requestModels: { 'application/json': updateTaskModel },
    });
    task.addMethod('DELETE', tasksIntegration);

    const attachmentsIntegration = new apigateway.LambdaIntegration(attachmentsFunction);
    const attachment = task.addResource('attachments');
    attachment.addMethod('POST', attachmentsIntegration);
    attachment.addMethod('GET', attachmentsIntegration);

    new cdk.CfnOutput(this, 'ApiId', { value: api.restApiId });
    new cdk.CfnOutput(this, 'ApiUrl', { value: api.url });
    new cdk.CfnOutput(this, 'TableName', { value: table.tableName });
    new cdk.CfnOutput(this, 'BucketName', { value: attachments.bucketName });
    new cdk.CfnOutput(this, 'QueueUrl', { value: notificationsQueue.queueUrl });
    new cdk.CfnOutput(this, 'DlqUrl', { value: notificationsDlq.queueUrl });
    new cdk.CfnOutput(this, 'TaskEventsLogName', { value: taskEventsLog.logGroupName });
    new cdk.CfnOutput(this, 'CompletedTasksQueueUrl', { value: completedTasksQueue.queueUrl });
    new cdk.CfnOutput(this, 'TaskCompletedTopicArn', { value: taskCompletedTopic.topicArn });
    new cdk.CfnOutput(this, 'ExpireStateMachineArn', { value: expireStateMachine.stateMachineArn });
    new cdk.CfnOutput(this, 'TasksLogGroupName', { value: tasksLogGroup.logGroupName });
  }
}
