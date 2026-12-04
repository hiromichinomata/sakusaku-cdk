import type { DynamoDBRecord, DynamoDBStreamEvent } from 'aws-lambda';
import { handler } from '../lambda/task-events';

// ストリームから届く変更のうち、ハンドラーが読むところだけを作る
function change(oldStatus: string, newStatus: string, title = '報告書を書く'): DynamoDBRecord {
  return {
    eventID: 'e-1',
    eventName: 'MODIFY',
    dynamodb: {
      SequenceNumber: '100',
      OldImage: { id: { S: 'task-1' }, title: { S: title }, status: { S: oldStatus } },
      NewImage: { id: { S: 'task-1' }, title: { S: `${title}（第2版）` }, status: { S: newStatus } },
    },
  };
}

test('状態が変わらない更新では、イベントを出さずに成功する', async () => {
  const event: DynamoDBStreamEvent = { Records: [change('doing', 'doing')] };
  const response = await handler(event);
  expect(response).toEqual({ batchItemFailures: [] });
});
