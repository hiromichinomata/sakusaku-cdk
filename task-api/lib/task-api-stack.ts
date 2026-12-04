import * as cdk from 'aws-cdk-lib/core';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as nodejs from 'aws-cdk-lib/aws-lambda-nodejs';
import * as apigateway from 'aws-cdk-lib/aws-apigateway';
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

    // REST API
    const api = new apigateway.RestApi(this, 'TaskApi', {
      restApiName: 'task-api',
    });
    api.root
      .addResource('health')
      .addMethod('GET', new apigateway.LambdaIntegration(healthFunction));

    new cdk.CfnOutput(this, 'ApiId', { value: api.restApiId });
    new cdk.CfnOutput(this, 'ApiUrl', { value: api.url });
  }
}
