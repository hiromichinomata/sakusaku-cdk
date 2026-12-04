import type { APIGatewayProxyHandler } from 'aws-lambda';

// GET /health … API が動いているかを返す
export const handler: APIGatewayProxyHandler = async () => {
  return {
    statusCode: 200,
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ status: 'ok', node: process.version }),
  };
};
