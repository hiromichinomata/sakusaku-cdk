import * as cdk from 'aws-cdk-lib/core';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as nodejs from 'aws-cdk-lib/aws-lambda-nodejs';
import * as logs from 'aws-cdk-lib/aws-logs';
import { Construct } from 'constructs';

// タスク API の Lambda 関数。本書で決めた初期値を入れた NodejsFunction
export class TaskFunction extends nodejs.NodejsFunction {
  constructor(scope: Construct, id: string, props: nodejs.NodejsFunctionProps) {
    // 関数ごとのロググループ（1か月で消し、スタックと一緒に消す）
    const logGroup = new logs.LogGroup(scope, `${id}Logs`, {
      retention: logs.RetentionDays.ONE_MONTH,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });
    super(scope, id, {
      runtime: lambda.Runtime.NODEJS_26_X,
      memorySize: 256,
      timeout: cdk.Duration.seconds(10),
      loggingFormat: lambda.LoggingFormat.JSON,
      logGroup,
      ...props,
    });
  }
}
