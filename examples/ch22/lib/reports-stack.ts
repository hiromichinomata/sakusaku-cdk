import * as path from 'node:path';
import * as cdk from 'aws-cdk-lib/core';
import * as cfninc from 'aws-cdk-lib/cloudformation-include';
import * as cloudwatch from 'aws-cdk-lib/aws-cloudwatch';
import * as sns from 'aws-cdk-lib/aws-sns';
import * as sqs from 'aws-cdk-lib/aws-sqs';
import { Construct } from 'constructs';

// 手で deploy していたテンプレートを、そのまま CDK のスタックに取り込む
export class ReportsStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    const template = new cfninc.CfnInclude(this, 'Template', {
      templateFile: path.join(__dirname, '..', 'legacy', 'reports.yaml'),
    });

    // 取り込んだリソースは、論理 ID で L1 として取り出せる
    const topic = template.getResource('ReportTopic') as sns.CfnTopic;
    topic.displayName = 'Monthly reports';

    // L2 の道具（メトリクスなど）を使いたいときは、ARN から L2 の形にする
    const cfnQueue = template.getResource('ReportQueue') as sqs.CfnQueue;
    const queue = sqs.Queue.fromQueueArn(this, 'ReportQueueRef', cfnQueue.attrArn);

    // 新しく足すものは L2 で書く：1時間以上取り出されないレポートの依頼があれば知らせる
    new cloudwatch.Alarm(this, 'ReportQueueAgeAlarm', {
      alarmDescription: 'Report requests are waiting for more than 1 hour',
      metric: queue.metricApproximateAgeOfOldestMessage({ period: cdk.Duration.minutes(5) }),
      threshold: 3600,
      evaluationPeriods: 1,
      treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
    });
  }
}
