import type { APIGatewayProxyEvent, APIGatewayProxyResult } from 'aws-lambda';
import { GetObjectCommand, PutObjectCommand, S3Client } from '@aws-sdk/client-s3';
import { getSignedUrl } from '@aws-sdk/s3-request-presigner';
import { DynamoDBClient } from '@aws-sdk/client-dynamodb';
import { DynamoDBDocumentClient, GetCommand } from '@aws-sdk/lib-dynamodb';

const BUCKET_NAME = process.env.BUCKET_NAME!;
const TABLE_NAME = process.env.TABLE_NAME!;
const URL_EXPIRES_IN = 300; // 署名付き URL の有効期限（秒）

const s3 = new S3Client({
  // アップロードする中身のチェックサムを URL に入れない（中身は後から送るため）
  requestChecksumCalculation: 'WHEN_REQUIRED',
  // Emulator では、手元から届くホストで URL を作る
  ...(process.env.S3_PUBLIC_ENDPOINT && { endpoint: process.env.S3_PUBLIC_ENDPOINT, forcePathStyle: true }),
});
const db = DynamoDBDocumentClient.from(new DynamoDBClient({}));

function json(statusCode: number, body: unknown): APIGatewayProxyResult {
  return {
    statusCode,
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  };
}

// ファイル名に使ってよい文字だけを許す（パスの区切りなどを入れさせない）
function isSafeFileName(name: string | undefined): name is string {
  return name !== undefined && /^[A-Za-z0-9._-]{1,100}$/.test(name) && !name.startsWith('.');
}

// POST /tasks/{id}/attachments?fileName=… … アップロード用の URL
// GET  /tasks/{id}/attachments?fileName=… … ダウンロード用の URL
export const handler = async (event: APIGatewayProxyEvent): Promise<APIGatewayProxyResult> => {
  const taskId = event.pathParameters?.id;
  const fileName = event.queryStringParameters?.fileName;
  if (!isSafeFileName(fileName)) {
    console.warn({ action: 'request.rejected', statusCode: 400, reason: 'invalid file name' });
    return json(400, { message: 'fileName may contain only letters, digits, ".", "_" and "-"' });
  }

  const task = await db.send(new GetCommand({ TableName: TABLE_NAME, Key: { id: taskId } }));
  if (!task.Item) {
    console.warn({ action: 'request.rejected', statusCode: 404, reason: 'task not found' });
    return json(404, { message: 'task not found' });
  }

  const key = `tasks/${taskId}/${fileName}`;
  if (event.httpMethod === 'POST') {
    const uploadUrl = await getSignedUrl(s3, new PutObjectCommand({ Bucket: BUCKET_NAME, Key: key }), {
      expiresIn: URL_EXPIRES_IN,
    });
    console.info({ action: 'attachment.upload-url', taskId, key });
    return json(200, { key, uploadUrl, expiresIn: URL_EXPIRES_IN });
  }
  const downloadUrl = await getSignedUrl(s3, new GetObjectCommand({ Bucket: BUCKET_NAME, Key: key }), {
    expiresIn: URL_EXPIRES_IN,
  });
  console.info({ action: 'attachment.download-url', taskId, key });
  return json(200, { key, downloadUrl, expiresIn: URL_EXPIRES_IN });
};
