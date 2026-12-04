import type { SQSBatchItemFailure, SQSBatchResponse, SQSEvent, SQSRecord } from 'aws-lambda';
import { ConditionalCheckFailedException, DynamoDBClient } from '@aws-sdk/client-dynamodb';
import { DynamoDBDocumentClient, UpdateCommand } from '@aws-sdk/lib-dynamodb';
import { GetParameterCommand, SSMClient } from '@aws-sdk/client-ssm';
import { GetSecretValueCommand, SecretsManagerClient } from '@aws-sdk/client-secrets-manager';

const TABLE_NAME = process.env.TABLE_NAME!;
const CHANNEL_PARAMETER_NAME = process.env.CHANNEL_PARAMETER_NAME!;
const WEBHOOK_SECRET_NAME = process.env.WEBHOOK_SECRET_NAME!;
const db = DynamoDBDocumentClient.from(new DynamoDBClient({}));
const ssm = new SSMClient({});
const secrets = new SecretsManagerClient({});

type NotificationSettings = { channel: string; webhookUrl: string };

// 設定は1分だけ覚えておく（呼び出しのたびに読みに行かない）
const SETTINGS_TTL_MS = 60_000;
let cached: { settings: NotificationSettings; expiresAt: number } | undefined;

async function loadSettings(): Promise<NotificationSettings> {
  if (cached && cached.expiresAt > Date.now()) {
    return cached.settings;
  }
  const [parameter, secret] = await Promise.all([
    ssm.send(new GetParameterCommand({ Name: CHANNEL_PARAMETER_NAME })),
    secrets.send(new GetSecretValueCommand({ SecretId: WEBHOOK_SECRET_NAME })),
  ]);
  const { url } = JSON.parse(secret.SecretString!) as { url: string };
  const settings = { channel: parameter.Parameter!.Value!, webhookUrl: url };
  cached = { settings, expiresAt: Date.now() + SETTINGS_TTL_MS };
  return settings;
}

type TaskCreatedMessage = {
  type: 'task.created';
  taskId: string;
  title: string;
};

// 1件の通知。同じメッセージが2回届いても、通知は1回だけにする
async function notify(record: SQSRecord): Promise<void> {
  const message = JSON.parse(record.body) as TaskCreatedMessage;
  const settings = await loadSettings();
  try {
    // まだ通知していないタスクにだけ、通知した時刻を書く
    await db.send(
      new UpdateCommand({
        TableName: TABLE_NAME,
        Key: { id: message.taskId },
        UpdateExpression: 'SET notifiedAt = :now',
        ConditionExpression: 'attribute_exists(id) AND attribute_not_exists(notifiedAt)',
        ExpressionAttributeValues: { ':now': new Date().toISOString() },
      }),
    );
  } catch (error) {
    if (error instanceof ConditionalCheckFailedException) {
      console.info({ action: 'notification.skipped', taskId: message.taskId, messageId: record.messageId });
      return;
    }
    throw error;
  }
  // 本書では、通知の代わりにログを出す（メールやチャットへの送信は第10章の SNS で）
  // Webhook の URL は秘密なので、ログにはホスト名だけを出す
  console.info({
    action: 'notification.sent',
    taskId: message.taskId,
    title: message.title,
    channel: settings.channel,
    webhookHost: new URL(settings.webhookUrl).host,
    receiveCount: record.attributes.ApproximateReceiveCount,
  });
}

// キューから届いたメッセージをまとめて処理し、失敗したものだけを返す
export const handler = async (event: SQSEvent): Promise<SQSBatchResponse> => {
  const batchItemFailures: SQSBatchItemFailure[] = [];
  for (const record of event.Records) {
    try {
      await notify(record);
    } catch (error) {
      console.error({ action: 'notification.failed', messageId: record.messageId, error: String(error) });
      batchItemFailures.push({ itemIdentifier: record.messageId });
    }
  }
  return { batchItemFailures };
};
