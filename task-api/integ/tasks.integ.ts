import { DynamoDBClient } from '@aws-sdk/client-dynamodb';
import { DynamoDBDocumentClient, GetCommand } from '@aws-sdk/lib-dynamodb';
import {
  DeleteMessageCommand,
  GetQueueAttributesCommand,
  ReceiveMessageCommand,
  SendMessageCommand,
  SQSClient,
} from '@aws-sdk/client-sqs';
import { apiUrl, stackOutputs, waitFor } from './helpers';

const outputs = stackOutputs();
const api = apiUrl();
const db = DynamoDBDocumentClient.from(new DynamoDBClient({}));
const sqs = new SQSClient({});

// このテストで作ったタスク（最後に消す）
const createdIds: string[] = [];

async function createTask(title: string) {
  const response = await fetch(`${api}/tasks`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ title }),
  });
  expect(response.status).toBe(201);
  const task = (await response.json()) as { id: string; title: string };
  createdIds.push(task.id);
  return task;
}

async function getItem(id: string) {
  const result = await db.send(new GetCommand({ TableName: outputs.TableName, Key: { id } }));
  return result.Item;
}

afterAll(async () => {
  // 作ったタスクを消す（Emulator のデータはメモリにあり、止めるまで残る）
  for (const id of createdIds) {
    await fetch(`${api}/tasks/${id}`, { method: 'DELETE' });
  }
});

describe('タスクの API', () => {
  test('登録したタスクが、API でもテーブルでも読める', async () => {
    const task = await createTask('統合テストのタスク');

    const response = await fetch(`${api}/tasks/${task.id}`);
    expect(response.status).toBe(200);
    expect(await response.json()).toMatchObject({ id: task.id, status: 'todo' });

    // テーブルを直接読んでも、同じタスクがある
    expect(await getItem(task.id)).toMatchObject({ title: '統合テストのタスク' });
  });

  test('題名のない登録は、API Gateway が 400 で断る', async () => {
    const response = await fetch(`${api}/tasks`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({}),
    });
    expect(response.status).toBe(400);
  });

  test('消したタスクは 404 になる', async () => {
    const task = await createTask('すぐ消すタスク');
    expect((await fetch(`${api}/tasks/${task.id}`, { method: 'DELETE' })).status).toBe(204);
    expect((await fetch(`${api}/tasks/${task.id}`)).status).toBe(404);
  });
});

describe('非同期の処理', () => {
  test('登録すると、キューを通って通知され notifiedAt が付く', async () => {
    const task = await createTask('通知を待つタスク');
    const item = await waitFor(async () => {
      const item = await getItem(task.id);
      return item?.notifiedAt ? item : undefined;
    });
    expect(item.notifiedAt).toEqual(expect.any(String));
  });

  test('同じ通知のメッセージが2回届いても、notifiedAt は変わらない', async () => {
    const task = await createTask('通知が重なるタスク');
    const first = await waitFor(async () => (await getItem(task.id))?.notifiedAt);

    // 同じ内容のメッセージを、もう一度キューに送る
    await sqs.send(
      new SendMessageCommand({
        QueueUrl: outputs.QueueUrl,
        MessageBody: JSON.stringify({ type: 'task.created', taskId: task.id, title: task.title }),
      }),
    );
    // キューが空になる（Lambda が受け取って処理を終える）まで待つ
    await waitFor(async () => {
      const { Attributes } = await sqs.send(
        new GetQueueAttributesCommand({
          QueueUrl: outputs.QueueUrl,
          AttributeNames: ['ApproximateNumberOfMessages', 'ApproximateNumberOfMessagesNotVisible'],
        }),
      );
      const left =
        Number(Attributes?.ApproximateNumberOfMessages) +
        Number(Attributes?.ApproximateNumberOfMessagesNotVisible);
      return left === 0 ? true : undefined;
    });
    expect((await getItem(task.id))?.notifiedAt).toBe(first);
  });

  test('完了にすると、イベントが SNS を通って完了のキューに届く', async () => {
    const task = await createTask('完了させるタスク');
    await fetch(`${api}/tasks/${task.id}`, {
      method: 'PUT',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ title: task.title, status: 'done' }),
    });

    // 届いたメッセージを受け取っては消し、このタスクのものが来るまで待つ
    const event = await waitFor(async () => {
      const { Messages = [] } = await sqs.send(
        new ReceiveMessageCommand({
          QueueUrl: outputs.CompletedTasksQueueUrl,
          MaxNumberOfMessages: 10,
          WaitTimeSeconds: 1,
        }),
      );
      for (const message of Messages) {
        await sqs.send(
          new DeleteMessageCommand({
            QueueUrl: outputs.CompletedTasksQueueUrl,
            ReceiptHandle: message.ReceiptHandle,
          }),
        );
      }
      return Messages.map((message) => JSON.parse(message.Body!)).find(
        (body) => body.taskId === task.id,
      );
    });
    expect(event).toMatchObject({ from: 'todo', to: 'done' });
  });
});
