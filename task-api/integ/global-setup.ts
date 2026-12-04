import { execSync } from 'node:child_process';
import { GetCallerIdentityCommand, STSClient } from '@aws-sdk/client-sts';
import { GetParameterCommand, SSMClient } from '@aws-sdk/client-ssm';

// 統合テストの前に1回だけ動く：Emulator を確かめてから deploy する
export default async function globalSetup(): Promise<void> {
  // 本物の AWS に deploy しないように、接続先とアカウントを確かめる
  const endpoint = process.env.AWS_ENDPOINT_URL ?? '';
  if (!endpoint.startsWith('https://127.0.0.1:')) {
    throw new Error('AWS_ENDPOINT_URL が Emulator ではありません。emulator-env.sh を読み込んでください');
  }
  const identity = await new STSClient({}).send(new GetCallerIdentityCommand({}));
  if (identity.Account !== '000000000000') {
    throw new Error(`Emulator のアカウントではありません: ${identity.Account}`);
  }

  // 通知の設定が入っているかを確かめる（Emulator を起動し直すと消える）
  try {
    await new SSMClient({}).send(
      new GetParameterCommand({ Name: '/task-api/dev/notification-channel' }),
    );
  } catch {
    throw new Error('通知の設定がありません。scripts/put-settings.sh dev を先に実行してください');
  }

  // deploy して、出力を cdk-outputs.json に書く（SKIP_DEPLOY=1 なら飛ばす）
  if (process.env.SKIP_DEPLOY !== '1') {
    execSync('npx cdk deploy --all --require-approval never --outputs-file cdk-outputs.json', {
      stdio: 'inherit',
    });
  }
}
