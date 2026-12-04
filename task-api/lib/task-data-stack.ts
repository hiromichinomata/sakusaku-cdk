import * as cdk from 'aws-cdk-lib/core';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as s3 from 'aws-cdk-lib/aws-s3';
import { Construct } from 'constructs';
import { TaskApiConfig } from './config';

export interface TaskDataStackProps extends cdk.StackProps {
  readonly config: TaskApiConfig;
}

// データを持つもの（テーブルとバケット）だけを置くスタック
export class TaskDataStack extends cdk.Stack {
  public readonly table: dynamodb.Table;
  public readonly attachments: s3.Bucket;

  constructor(scope: Construct, id: string, props: TaskDataStackProps) {
    super(scope, id, props);
    const { config } = props;
    // 開発ではスタックと一緒に消し、本番では残す
    const removalPolicy = config.destroyDataWithStack
      ? cdk.RemovalPolicy.DESTROY
      : cdk.RemovalPolicy.RETAIN;

    // タスクの添付ファイルを置くバケット
    this.attachments = new s3.Bucket(this, 'Attachments', {
      versioned: true,
      enforceSSL: true,
      encryption: s3.BucketEncryption.S3_MANAGED,
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      removalPolicy,
      autoDeleteObjects: config.destroyDataWithStack,
      cors: [
        {
          allowedOrigins: config.corsOrigins,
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

    cdk.Validations.of(this.attachments).acknowledge({
      id: 'AwsSolutions::AwsSolutions-S1',
      reason: '添付の読み書きは、署名付き URL を発行する Lambda のログに残す',
    });

    // タスクを保存するテーブル
    this.table = new dynamodb.Table(this, 'Tasks', {
      partitionKey: { name: 'id', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      stream: dynamodb.StreamViewType.NEW_AND_OLD_IMAGES,
      timeToLiveAttribute: 'expiresAt',
      // 35日前までの好きな時点に戻せるようにする
      pointInTimeRecoverySpecification: { pointInTimeRecoveryEnabled: true },
      removalPolicy,
    });
    // 状態と期限で探すためのインデックス（dueDate のないタスクは入らない）
    this.table.addGlobalSecondaryIndex({
      indexName: 'byStatusDue',
      partitionKey: { name: 'status', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'dueDate', type: dynamodb.AttributeType.STRING },
      projectionType: dynamodb.ProjectionType.KEYS_ONLY,
    });
  }
}
