import * as path from 'node:path';
import * as cdk from 'aws-cdk-lib/core';
import * as apigateway from 'aws-cdk-lib/aws-apigateway';
import * as cloudwatch from 'aws-cdk-lib/aws-cloudwatch';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as sqs from 'aws-cdk-lib/aws-sqs';
import { Construct } from 'constructs';
import { TaskFunction } from './task-function';

export interface TaskApiProps {
  /** タスクを保存するテーブル（キーは id） */
  readonly table: dynamodb.ITable;
  /** 添付ファイルを置くバケット */
  readonly attachmentsBucket: s3.IBucket;
  /** タスクを登録したときに知らせを送るキュー */
  readonly notificationsQueue: sqs.IQueue;
  /**
   * API のステージの名前
   * @default 'prod'
   */
  readonly stageName?: string;
  /**
   * Emulator で動かすときの接続先（例: https://127.0.0.1:9297）
   * @default - 渡さない（本物の AWS で動かす）
   */
  readonly emulatorEndpoint?: string;
}

// タスク管理の REST API と、その裏の Lambda 関数をまとめた Construct
// （Lambda のコードは、このファイルからの相対パスで探す）
export class TaskApi extends Construct {
  /** API の URL（ステージまで） */
  public readonly url: string;
  /** REST API の ID */
  public readonly restApiId: string;

  private readonly api: apigateway.RestApi;

  constructor(scope: Construct, id: string, props: TaskApiProps) {
    super(scope, id);
    const { table, attachmentsBucket, notificationsQueue } = props;

    // GET /health の Lambda 関数
    const healthFunction = new TaskFunction(this, 'HealthFunction', {
      entry: path.join(__dirname, '../lambda/health.ts'),
    });

    // /tasks の Lambda 関数
    const tasksFunction = new TaskFunction(this, 'TasksFunction', {
      entry: path.join(__dirname, '../lambda/tasks.ts'),
      environment: {
        TABLE_NAME: table.tableName,
        QUEUE_URL: notificationsQueue.queueUrl,
      },
    });
    table.grantReadWriteData(tasksFunction);
    notificationsQueue.grantSendMessages(tasksFunction);

    // 添付ファイルの署名付き URL を返す Lambda 関数
    const attachmentsFunction = new TaskFunction(this, 'AttachmentsFunction', {
      entry: path.join(__dirname, '../lambda/attachments.ts'),
      environment: {
        BUCKET_NAME: attachmentsBucket.bucketName,
        TABLE_NAME: table.tableName,
        ...(props.emulatorEndpoint && {
          S3_PUBLIC_ENDPOINT: props.emulatorEndpoint,
          AWS_LAMBDA_NODEJS_NO_GLOBAL_AWSLAMBDA: 'true',
        }),
      },
      // S3 の SDK（署名付き URL の部品を含む）はバンドルに入れる
      bundling: {
        externalModules: ['@aws-sdk/client-dynamodb', '@aws-sdk/lib-dynamodb'],
      },
    });
    // 署名付き URL で読み書きするのは tasks/ の下のファイルだけ。grant より狭く、手で書く
    attachmentsFunction.addToRolePolicy(
      new iam.PolicyStatement({
        actions: ['s3:GetObject', 's3:PutObject'],
        resources: [attachmentsBucket.arnForObjects('tasks/*')],
      }),
    );
    table.grantReadData(attachmentsFunction);
    cdk.Validations.of(attachmentsFunction.role!).acknowledge({
      id: 'AwsSolutions::AwsSolutions-IAM5[Resource::TaskDataStack:ExportsOutputFnGetAttAttachments87B238D3Arn6729C3C8/tasks/*]',
      reason: '添付はタスクごとのキー（tasks/タスクのID/ファイル名）の下に置く',
    });

    // REST API
    // アクセスログ（誰がいつどこを呼んだか）
    const accessLog = new logs.LogGroup(this, 'AccessLogs', {
      retention: logs.RetentionDays.ONE_MONTH,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });
    this.api = new apigateway.RestApi(this, 'RestApi', {
      restApiName: id,
      deployOptions: {
        stageName: props.stageName ?? 'prod',
        accessLogDestination: new apigateway.LogGroupLogDestination(accessLog),
        accessLogFormat: apigateway.AccessLogFormat.jsonWithStandardFields(),
        loggingLevel: apigateway.MethodLoggingLevel.ERROR,
        // X-Ray で、API Gateway から Lambda までの流れをたどる
        tracingEnabled: true,
      },
      // 実行ログを書くための、アカウントに1つのロール
      cloudWatchRole: true,
    });
    const api = this.api;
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
      validateRequestParameters: true,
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
    // fileName のないリクエストは、Lambda を呼ぶ前に API Gateway で断る
    const fileNameRequired = {
      requestValidator: bodyValidator,
      requestParameters: { 'method.request.querystring.fileName': true },
    };
    attachment.addMethod('POST', attachmentsIntegration, fileNameRequired);
    attachment.addMethod('GET', attachmentsIntegration, fileNameRequired);

    // cdk-nag の指摘のうち、理由があって受け入れるもの
    const acknowledged: [string, string][] = [
      ['AwsSolutions-APIG4', 'この本の API は認証を扱わない。公開する前に Cognito か IAM の認可を付ける'],
      ['AwsSolutions-COG4', 'この本の API は認証を扱わない。公開する前に Cognito か IAM の認可を付ける'],
      ['AwsSolutions-APIG3', 'WAF は料金がかかるので、この本では付けない'],
      [
        'AwsSolutions-IAM4[Policy::arn:<AWS::Partition>:iam::aws:policy/service-role/AmazonAPIGatewayPushToCloudWatchLogs]',
        'API Gateway がログを書くためのロールで、AWS が用意したポリシーを使う',
      ],
    ];
    for (const [id, reason] of acknowledged) {
      cdk.Validations.of(this).acknowledge({ id: `AwsSolutions::${id}`, reason });
    }

    this.url = api.url;
    this.restApiId = api.restApiId;
  }

  /** サーバー側のエラー（5XX）の数。アラームに使う */
  public metricServerErrors(props?: cloudwatch.MetricOptions): cloudwatch.Metric {
    return this.api.metricServerError(props);
  }

  /** リクエストの数 */
  public metricRequests(props?: cloudwatch.MetricOptions): cloudwatch.Metric {
    return this.api.metricCount(props);
  }

  /** リクエストを受けてから返すまでの時間（ミリ秒） */
  public metricLatency(props?: cloudwatch.MetricOptions): cloudwatch.Metric {
    return this.api.metricLatency(props);
  }
}
