import * as cdk from 'aws-cdk-lib/core';
import * as iam from 'aws-cdk-lib/aws-iam';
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
    // 関数のロール。AWS 管理ポリシーは使わず、自分のロググループにだけ書けるようにする
    const role = new iam.Role(scope, `${id}Role`, {
      assumedBy: new iam.ServicePrincipal('lambda.amazonaws.com'),
    });
    logGroup.grantWrite(role);
    cdk.Validations.of(role).acknowledge({
      id: 'AwsSolutions::AwsSolutions-IAM5[Resource::*]',
      reason: 'X-Ray への書き込みは、リソースを絞れない',
    });
    super(scope, id, {
      runtime: lambda.Runtime.NODEJS_26_X,
      role,
      memorySize: 256,
      timeout: cdk.Duration.seconds(10),
      loggingFormat: lambda.LoggingFormat.JSON,
      logGroup,
      // X-Ray に、呼び出しの流れと時間を送る
      tracing: lambda.Tracing.ACTIVE,
      ...props,
    });
  }
}
