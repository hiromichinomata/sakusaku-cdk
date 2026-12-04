import * as cdk from 'aws-cdk-lib/core';
import * as iam from 'aws-cdk-lib/aws-iam';
import { Construct } from 'constructs';

export interface GitHubDeployStackProps extends cdk.StackProps {
  /** deploy を許すリポジトリ（`持ち主/名前`） */
  readonly repository: string;
  /** deploy を許す GitHub の Environment の名前 */
  readonly environmentName: string;
}

// GitHub Actions が OIDC で引き受けるロール。できるのは CDK の bootstrap のロールを引き受けることだけ
export class GitHubDeployStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props: GitHubDeployStackProps) {
    super(scope, id, props);

    // GitHub Actions が発行するトークンを信頼する（アカウントに1つだけ作れる）
    const provider = new iam.OidcProviderNative(this, 'GitHubOidc', {
      url: 'https://token.actions.githubusercontent.com',
      clientIds: ['sts.amazonaws.com'],
    });

    // このリポジトリの、この Environment のジョブだけが引き受けられる
    const role = new iam.Role(this, 'DeployRole', {
      description: 'GitHub Actions deploys task-api with CDK',
      maxSessionDuration: cdk.Duration.hours(1),
      assumedBy: new iam.WebIdentityPrincipal(provider.oidcProviderArn, {
        StringEquals: {
          'token.actions.githubusercontent.com:aud': 'sts.amazonaws.com',
          'token.actions.githubusercontent.com:sub': `repo:${props.repository}:environment:${props.environmentName}`,
        },
      }),
    });

    // 実際の作業は、cdk bootstrap が作ったロール（deploy・ファイルの置き場・lookup）がする
    const bootstrapRoles = `arn:aws:iam::${this.account}:role/cdk-hnb659fds-*-${this.account}-${this.region}`;
    role.addToPolicy(new iam.PolicyStatement({ actions: ['sts:AssumeRole'], resources: [bootstrapRoles] }));
    cdk.Validations.of(role).acknowledge({
      id: `AwsSolutions::AwsSolutions-IAM5[Resource::${bootstrapRoles}]`,
      reason: 'cdk bootstrap が作るロールに限っている',
    });

    new cdk.CfnOutput(this, 'DeployRoleArn', { value: role.roleArn });
  }
}
