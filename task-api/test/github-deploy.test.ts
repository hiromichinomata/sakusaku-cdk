import * as cdk from 'aws-cdk-lib/core';
import { Match, Template } from 'aws-cdk-lib/assertions';
import { GitHubDeployStack } from '../lib/github-deploy-stack';
import { loadConfig } from '../lib/config';

function synth(): Template {
  const app = new cdk.App();
  const stack = new GitHubDeployStack(app, 'GitHubDeployStack', {
    env: { account: '123456789012', region: 'ap-northeast-1' },
    repository: 'your-name/sakusaku-cdk',
    environmentName: 'production',
  });
  return Template.fromStack(stack);
}

test('引き受けられるのは、このリポジトリの production のジョブだけ', () => {
  synth().hasResourceProperties('AWS::IAM::Role', {
    AssumeRolePolicyDocument: {
      Statement: [
        Match.objectLike({
          Action: 'sts:AssumeRoleWithWebIdentity',
          Condition: {
            StringEquals: {
              'token.actions.githubusercontent.com:aud': 'sts.amazonaws.com',
              'token.actions.githubusercontent.com:sub': 'repo:your-name/sakusaku-cdk:environment:production',
            },
          },
        }),
      ],
    },
  });
});

test('できるのは、cdk bootstrap のロールを引き受けることだけ', () => {
  synth().hasResourceProperties('AWS::IAM::Policy', {
    PolicyDocument: {
      Statement: [
        {
          Action: 'sts:AssumeRole',
          Effect: 'Allow',
          Resource: 'arn:aws:iam::123456789012:role/cdk-hnb659fds-*-123456789012-ap-northeast-1',
        },
      ],
    },
  });
});

test('GitHub から deploy するのは本番だけ', () => {
  expect(loadConfig('dev').githubRepository).toBeUndefined();
  expect(loadConfig('prod').githubRepository).toBeDefined();
});
