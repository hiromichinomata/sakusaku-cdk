import * as cdk from 'aws-cdk-lib/core';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as nodejs from 'aws-cdk-lib/aws-lambda-nodejs';
import * as apigateway from 'aws-cdk-lib/aws-apigateway';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as logs from 'aws-cdk-lib/aws-logs';
import { Construct } from 'constructs';

export class TaskApiStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    // タスクの添付ファイルを置くバケット
    new s3.Bucket(this, 'Attachments', {
      versioned: true,
      enforceSSL: true,
      encryption: s3.BucketEncryption.S3_MANAGED,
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
      },
      logGroup: tasksLogGroup,
      loggingFormat: lambda.LoggingFormat.JSON,
    });
    table.grantReadWriteData(tasksFunction);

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

    new cdk.CfnOutput(this, 'ApiId', { value: api.restApiId });
    new cdk.CfnOutput(this, 'ApiUrl', { value: api.url });
    new cdk.CfnOutput(this, 'TableName', { value: table.tableName });
    new cdk.CfnOutput(this, 'TasksLogGroupName', { value: tasksLogGroup.logGroupName });
  }
}
