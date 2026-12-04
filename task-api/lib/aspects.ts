import * as cdk from 'aws-cdk-lib/core';
import * as logs from 'aws-cdk-lib/aws-logs';
import { IConstruct } from 'constructs';

// アプリの中のすべてのロググループが、期限なし（ずっと残す）になっていないかを確かめる
export class LogRetentionChecker implements cdk.IAspect {
  public visit(node: IConstruct): void {
    if (node instanceof logs.CfnLogGroup && node.retentionInDays === undefined) {
      cdk.Annotations.of(node).addError(
        'ロググループの保存期間（retention）が期限なしです。ずっと残って料金がかかり続けます',
      );
    }
  }
}
