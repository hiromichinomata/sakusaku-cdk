import type { SQSBatchItemFailure, SQSBatchResponse, SQSEvent, SQSRecord } from 'aws-lambda';
import { ConditionalCheckFailedException, DynamoDBClient } from '@aws-sdk/client-dynamodb';
import { DynamoDBDocumentClient, UpdateCommand } from '@aws-sdk/lib-dynamodb';

const TABLE_NAME = process.env.TABLE_NAME!;
const db = DynamoDBDocumentClient.from(new DynamoDBClient({}));

type TaskCreatedMessage = {
  type: 'task.created';
  taskId: string;
  title: string;
};

// 1件の通知。同じメッセージが2回届いても、通知は1回だけにする
async function notify(record: SQSRecord): Promise<void> {
  const message = JSON.parse(record.body) as TaskCreatedMessage;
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
  console.info({
    action: 'notification.sent',
    taskId: message.taskId,
    title: message.title,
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
