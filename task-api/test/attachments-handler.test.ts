import type { APIGatewayProxyEvent } from 'aws-lambda';
import { handler } from '../lambda/attachments';

function request(fileName: string): APIGatewayProxyEvent {
  return {
    httpMethod: 'POST',
    pathParameters: { id: 'task-1' },
    queryStringParameters: { fileName },
  } as unknown as APIGatewayProxyEvent;
}

beforeEach(() => {
  jest.spyOn(console, 'warn').mockImplementation(() => {});
});

test.each(['../secret.txt', 'a/b.txt', '.env', ''])('ファイル名 %p は 400', async (fileName) => {
  const response = await handler(request(fileName));
  expect(response.statusCode).toBe(400);
});
