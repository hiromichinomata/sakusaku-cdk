import type { SQSEvent, SQSRecord } from 'aws-lambda';
import { handler } from '../lambda/notifier';

// キューから届くメッセージのうち、ハンドラーが読むところだけを作る
function record(messageId: string, body: string): SQSRecord {
  return { messageId, body, attributes: { ApproximateReceiveCount: '1' } } as unknown as SQSRecord;
}

beforeEach(() => {
  jest.spyOn(console, 'error').mockImplementation(() => {});
});

test('JSON でないメッセージは、失敗としてその id だけを返す', async () => {
  const event = { Records: [record('m-1', 'not json')] } as SQSEvent;
  const response = await handler(event);
  expect(response).toEqual({ batchItemFailures: [{ itemIdentifier: 'm-1' }] });
});
