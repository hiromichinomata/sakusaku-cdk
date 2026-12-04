import * as cdk from 'aws-cdk-lib/core';
import * as ecs from 'aws-cdk-lib/aws-ecs';
import * as ecsPatterns from 'aws-cdk-lib/aws-ecs-patterns';
import { Construct } from 'constructs';

// コンテナを、ロードバランサーの後ろで動かす（L3 のパターン1つ）
export class ContainerStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    const service = new ecsPatterns.ApplicationLoadBalancedFargateService(this, 'Web', {
      taskImageOptions: {
        image: ecs.ContainerImage.fromRegistry('public.ecr.aws/nginx/nginx:stable'),
        containerPort: 80,
      },
      cpu: 256,
      memoryLimitMiB: 512,
      desiredCount: 1,
      minHealthyPercent: 100, // 入れ替えの間も、動いているタスクを減らさない
      circuitBreaker: { rollback: true }, // タスクが起動しなければ、早めに失敗して戻す
    });

    // ヘルスチェックの道を変えるなど、中の部品にも手が届く
    service.targetGroup.configureHealthCheck({ path: '/' });
  }
}
