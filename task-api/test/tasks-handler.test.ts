import type { APIGatewayProxyEvent } from 'aws-lambda';
import { handler } from '../lambda/tasks';

// API Gateway から届くイベントのうち、ハンドラーが読むところだけを作る
function request(httpMethod: string, resource: string, body: string | null): APIGatewayProxyEvent {
  return { httpMethod, resource, body, pathParameters: { id: 'task-1' } } as unknown as APIGatewayProxyEvent;
}

beforeEach(() => {
  jest.spyOn(console, 'warn').mockImplementation(() => {});
});

test('JSON でない本文は 400', async () => {
  const response = await handler(request('POST', '/tasks', 'not json'));
  expect(response.statusCode).toBe(400);
  expect(JSON.parse(response.body)).toEqual({ message: 'request body must be JSON' });
});

test('title が空なら 400', async () => {
  const response = await handler(request('POST', '/tasks', '{"title":"  "}'));
  expect(response.statusCode).toBe(400);
  expect(JSON.parse(response.body)).toEqual({ message: 'title is required' });
});

test('status が決まった値でなければ 400', async () => {
  const response = await handler(request('PUT', '/tasks/{id}', '{"title":"牛乳を買う","status":"finished"}'));
  expect(response.statusCode).toBe(400);
  expect(JSON.parse(response.body)).toEqual({ message: 'status must be todo, doing or done' });
});
