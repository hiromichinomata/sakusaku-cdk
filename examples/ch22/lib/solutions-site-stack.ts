import * as cdk from 'aws-cdk-lib/core';
import { CloudFrontToS3 } from '@aws-solutions-constructs/aws-cloudfront-s3';
import { Construct } from 'constructs';

// 22.4 と同じ静的サイトを、AWS Solutions Constructs の1行で作る
export class SolutionsSiteStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    new CloudFrontToS3(this, 'Site', {});
  }
}
