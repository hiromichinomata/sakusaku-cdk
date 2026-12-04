import * as cdk from 'aws-cdk-lib/core';
import * as sqs from 'aws-cdk-lib/aws-sqs';
import { Construct } from 'constructs';

// 手で作ったキューを、CDK の管理に移す（cdk import）
export class ArchiveStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    // 名前も設定も、手で作ったものと同じに書く
    new sqs.Queue(this, 'ArchiveQueue', {
      queueName: 'task-archive',
      retentionPeriod: cdk.Duration.days(14),
      removalPolicy: cdk.RemovalPolicy.RETAIN, // 取り込むリソースは Retain が必要
    });
  }
}
