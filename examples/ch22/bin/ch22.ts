#!/usr/bin/env node
import * as cdk from 'aws-cdk-lib/core';
import { ArchiveStack } from '../lib/archive-stack';
import { ContainerStack } from '../lib/container-stack';
import { ReportsStack } from '../lib/reports-stack';
import { SiteStack } from '../lib/site-stack';
import { SolutionsSiteStack } from '../lib/solutions-site-stack';

const app = new cdk.App();
const env = { account: '000000000000', region: 'us-east-1' };

// 22.1：既存のテンプレートを取り込む（スタックの名前は、手で deploy したときと同じ）
new ReportsStack(app, 'ReportsStack', { env });

// 22.2：手で作ったキューを取り込む
new ArchiveStack(app, 'ArchiveStack', { env });

// 22.3：コンテナ（synth だけ。アカウントを決めないので、どこにも deploy しない）
new ContainerStack(app, 'ContainerStack');

// 22.4：静的サイト
new SiteStack(app, 'SiteStack', { env });

// 22.5：同じ静的サイトを AWS Solutions Constructs で（synth だけ）
new SolutionsSiteStack(app, 'SolutionsSiteStack');
