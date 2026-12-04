import type {
  DynamoDBBatchItemFailure,
  DynamoDBBatchResponse,
  DynamoDBRecord,
  DynamoDBStreamEvent,
  StreamRecord,
} from 'aws-lambda';
import { EventBridgeClient, PutEventsCommand } from '@aws-sdk/client-eventbridge';

const EVENT_BUS_NAME = process.env.EVENT_BUS_NAME!;
const eventBridge = new EventBridgeClient({});

type TaskImage = { id: string; title: string; status: string };

// ストリームの項目は型つき（{ "S": "todo" }）なので、使う属性だけ取り出す
function image(raw: StreamRecord['NewImage']): TaskImage | undefined {
  if (!raw) return undefined;
  return { id: raw.id?.S ?? '', title: raw.title?.S ?? '', status: raw.status?.S ?? '' };
}

// 1件の変更。状態（status）が変わったときだけイベントを出す
async function publish(record: DynamoDBRecord): Promise<void> {
  const before = image(record.dynamodb?.OldImage);
  const after = image(record.dynamodb?.NewImage);
  if (!before || !after || before.status === after.status) return;

  const result = await eventBridge.send(
    new PutEventsCommand({
      Entries: [
        {
          EventBusName: EVENT_BUS_NAME,
          Source: 'task-api',
          DetailType: 'TaskStatusChanged',
          Detail: JSON.stringify({
            changeId: record.eventID, // 同じ変更かどうかを見分ける印
            taskId: after.id,
            title: after.title,
            from: before.status,
            to: after.status,
          }),
        },
      ],
    }),
  );
  if (result.FailedEntryCount) throw new Error(`PutEvents failed: ${JSON.stringify(result.Entries)}`);
  console.info({ action: 'task-event.published', taskId: after.id, from: before.status, to: after.status });
}

// テーブルの変更をまとめて受け取り、失敗したものだけを返す
export const handler = async (event: DynamoDBStreamEvent): Promise<DynamoDBBatchResponse> => {
  const batchItemFailures: DynamoDBBatchItemFailure[] = [];
  for (const record of event.Records) {
    try {
      await publish(record);
    } catch (error) {
      console.error({ action: 'task-event.failed', eventId: record.eventID, error: String(error) });
      batchItemFailures.push({ itemIdentifier: record.dynamodb!.SequenceNumber! });
      break; // ストリームは順番を守るため、失敗した以降は次の呼び出しでやり直す
    }
  }
  return { batchItemFailures };
};
