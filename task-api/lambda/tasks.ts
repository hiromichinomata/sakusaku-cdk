import type { APIGatewayProxyEvent, APIGatewayProxyResult } from 'aws-lambda';
import { randomUUID } from 'node:crypto';
import { ConditionalCheckFailedException, DynamoDBClient } from '@aws-sdk/client-dynamodb';
import {
  DeleteCommand,
  DynamoDBDocumentClient,
  GetCommand,
  PutCommand,
  ScanCommand,
  UpdateCommand,
} from '@aws-sdk/lib-dynamodb';
import { SendMessageCommand, SQSClient } from '@aws-sdk/client-sqs';

const TABLE_NAME = process.env.TABLE_NAME!;
const QUEUE_URL = process.env.QUEUE_URL!;
const db = DynamoDBDocumentClient.from(new DynamoDBClient({}));
const sqs = new SQSClient({});

type Task = {
  id: string;
  title: string;
  status: 'todo' | 'doing' | 'done' | 'expired';
  dueDate?: string; // 期限（YYYY-MM-DD）。なくてもよい
  createdAt: string;
  updatedAt: string;
};

// 呼び出し側に返すエラー（ステータスコードつき）
class HttpError extends Error {
  constructor(
    readonly statusCode: number,
    message: string,
  ) {
    super(message);
  }
}

function json(statusCode: number, body: unknown): APIGatewayProxyResult {
  return {
    statusCode,
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  };
}

function parseBody(event: APIGatewayProxyEvent): Record<string, unknown> {
  try {
    return JSON.parse(event.body ?? '{}');
  } catch {
    throw new HttpError(400, 'request body must be JSON');
  }
}

const STATUSES = ['todo', 'doing', 'done'] as const;

// API Gateway の検証をすり抜けた入力も、ここでもう一度確かめる
function readTitle(input: Record<string, unknown>): string {
  if (typeof input.title !== 'string' || input.title.trim() === '') {
    throw new HttpError(400, 'title is required');
  }
  return input.title;
}

function readDueDate(input: Record<string, unknown>): string | undefined {
  if (input.dueDate === undefined) return undefined;
  if (typeof input.dueDate !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(input.dueDate)) {
    throw new HttpError(400, 'dueDate must be YYYY-MM-DD');
  }
  return input.dueDate;
}

function readStatus(input: Record<string, unknown>): Task['status'] {
  const status = STATUSES.find((s) => s === input.status);
  if (!status) throw new HttpError(400, 'status must be todo, doing or done');
  return status;
}

async function route(event: APIGatewayProxyEvent): Promise<APIGatewayProxyResult> {
  const id = event.pathParameters?.id;
  const route = `${event.httpMethod} ${event.resource}`;

  switch (route) {
    case 'POST /tasks': {
      const input = parseBody(event);
      const title = readTitle(input);
      const dueDate = readDueDate(input);
      const now = new Date().toISOString();
      const task: Task = { id: randomUUID(), title, status: 'todo', ...(dueDate && { dueDate }), createdAt: now, updatedAt: now };
      await db.send(new PutCommand({ TableName: TABLE_NAME, Item: task }));
      // 通知は後回しにする（キューに入れるだけで、すぐに返事をする）
      await sqs.send(
        new SendMessageCommand({
          QueueUrl: QUEUE_URL,
          MessageBody: JSON.stringify({ type: 'task.created', taskId: task.id, title: task.title }),
        }),
      );
      console.info({ action: 'task.created', taskId: task.id });
      return json(201, task);
    }
    case 'GET /tasks': {
      const result = await db.send(new ScanCommand({ TableName: TABLE_NAME }));
      return json(200, { items: result.Items ?? [] });
    }
    case 'GET /tasks/{id}': {
      const result = await db.send(new GetCommand({ TableName: TABLE_NAME, Key: { id } }));
      if (!result.Item) throw new HttpError(404, 'task not found');
      return json(200, result.Item);
    }
    case 'PUT /tasks/{id}': {
      const input = parseBody(event);
      const title = readTitle(input);
      const status = readStatus(input);
      try {
        const result = await db.send(
          new UpdateCommand({
            TableName: TABLE_NAME,
            Key: { id },
            UpdateExpression: 'SET title = :title, #status = :status, updatedAt = :now',
            ConditionExpression: 'attribute_exists(id)',
            ExpressionAttributeNames: { '#status': 'status' },
            ExpressionAttributeValues: { ':title': title, ':status': status, ':now': new Date().toISOString() },
            ReturnValues: 'ALL_NEW',
          }),
        );
        console.info({ action: 'task.updated', taskId: id, status });
        return json(200, result.Attributes);
      } catch (error) {
        if (error instanceof ConditionalCheckFailedException) throw new HttpError(404, 'task not found');
        throw error;
      }
    }
    case 'DELETE /tasks/{id}': {
      await db.send(new DeleteCommand({ TableName: TABLE_NAME, Key: { id } }));
      console.info({ action: 'task.deleted', taskId: id });
      return { statusCode: 204, body: '' };
    }
    default:
      throw new HttpError(400, `unsupported route: ${route}`);
  }
}

// /tasks と /tasks/{id} の5つの操作を1つの関数で受ける
export const handler = async (event: APIGatewayProxyEvent): Promise<APIGatewayProxyResult> => {
  try {
    return await route(event);
  } catch (error) {
    if (error instanceof HttpError) {
      console.warn({ action: 'request.rejected', statusCode: error.statusCode, reason: error.message });
      return json(error.statusCode, { message: error.message });
    }
    console.error({ action: 'request.failed', error: String(error) });
    return json(500, { message: 'internal error' });
  }
};
