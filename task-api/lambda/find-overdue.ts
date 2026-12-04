import { DynamoDBClient } from '@aws-sdk/client-dynamodb';
import { DynamoDBDocumentClient, QueryCommand } from '@aws-sdk/lib-dynamodb';

const TABLE_NAME = process.env.TABLE_NAME!;
const INDEX_NAME = process.env.INDEX_NAME!;
const db = DynamoDBDocumentClient.from(new DynamoDBClient({}));

type OverdueTask = { id: string; status: string; dueDate: string };

// 日本時間の今日（YYYY-MM-DD）。日本には夏時間がないので、UTC に9時間足せばよい
export function todayInTokyo(now: Date): string {
  return new Date(now.getTime() + 9 * 60 * 60 * 1000).toISOString().slice(0, 10);
}

// 期限（dueDate）が今日より前で、まだ終わっていないタスクを探す
export const handler = async (input: { today?: string }): Promise<{ today: string; tasks: OverdueTask[] }> => {
  const today = input.today ?? todayInTokyo(new Date());
  const tasks: OverdueTask[] = [];
  for (const status of ['todo', 'doing']) {
    const result = await db.send(
      new QueryCommand({
        TableName: TABLE_NAME,
        IndexName: INDEX_NAME,
        KeyConditionExpression: '#status = :status AND dueDate < :today',
        ExpressionAttributeNames: { '#status': 'status' },
        ExpressionAttributeValues: { ':status': status, ':today': today },
      }),
    );
    tasks.push(...((result.Items ?? []) as OverdueTask[]));
  }
  console.info({ action: 'overdue.found', today, count: tasks.length });
  return { today, tasks };
};
