import type { APIGatewayProxyEvent, APIGatewayProxyResult } from 'aws-lambda';
import { randomUUID } from 'node:crypto';
import { DynamoDBClient } from '@aws-sdk/client-dynamodb';
import {
  DeleteCommand,
  DynamoDBDocumentClient,
  GetCommand,
  PutCommand,
  ScanCommand,
  UpdateCommand,
} from '@aws-sdk/lib-dynamodb';

const TABLE_NAME = process.env.TABLE_NAME!;
const db = DynamoDBDocumentClient.from(new DynamoDBClient({}));

type Task = {
  id: string;
  title: string;
  status: 'todo' | 'doing' | 'done';
  createdAt: string;
  updatedAt: string;
};

function json(statusCode: number, body: unknown): APIGatewayProxyResult {
  return {
    statusCode,
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  };
}

// /tasks と /tasks/{id} の5つの操作を1つの関数で受ける
export const handler = async (event: APIGatewayProxyEvent): Promise<APIGatewayProxyResult> => {
  const id = event.pathParameters?.id;
  const route = `${event.httpMethod} ${event.resource}`;

  switch (route) {
    case 'POST /tasks': {
      const input = JSON.parse(event.body ?? '{}');
      const now = new Date().toISOString();
      const task: Task = { id: randomUUID(), title: input.title, status: 'todo', createdAt: now, updatedAt: now };
      await db.send(new PutCommand({ TableName: TABLE_NAME, Item: task }));
      return json(201, task);
    }
    case 'GET /tasks': {
      const result = await db.send(new ScanCommand({ TableName: TABLE_NAME }));
      return json(200, { items: result.Items ?? [] });
    }
    case 'GET /tasks/{id}': {
      const result = await db.send(new GetCommand({ TableName: TABLE_NAME, Key: { id } }));
      return result.Item ? json(200, result.Item) : json(404, { message: 'task not found' });
    }
    case 'PUT /tasks/{id}': {
      const input = JSON.parse(event.body ?? '{}');
      const result = await db.send(
        new UpdateCommand({
          TableName: TABLE_NAME,
          Key: { id },
          UpdateExpression: 'SET title = :title, #status = :status, updatedAt = :now',
          ConditionExpression: 'attribute_exists(id)',
          ExpressionAttributeNames: { '#status': 'status' },
          ExpressionAttributeValues: { ':title': input.title, ':status': input.status, ':now': new Date().toISOString() },
          ReturnValues: 'ALL_NEW',
        }),
      );
      return json(200, result.Attributes);
    }
    case 'DELETE /tasks/{id}': {
      await db.send(new DeleteCommand({ TableName: TABLE_NAME, Key: { id } }));
      return { statusCode: 204, body: '' };
    }
    default:
      return json(400, { message: `unsupported route: ${route}` });
  }
};
