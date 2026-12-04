import { readFileSync } from 'node:fs';

// cdk deploy --outputs-file で書いた出力を読む
export function stackOutputs(): Record<string, string> {
  const all = JSON.parse(readFileSync('cdk-outputs.json', 'utf8'));
  return all.TaskApiStack;
}

// Emulator での API の URL（https://127.0.0.1:9297/_aws/execute-api/{ApiId}/prod）
export function apiUrl(): string {
  return `${process.env.AWS_ENDPOINT_URL}/_aws/execute-api/${stackOutputs().ApiId}/prod`;
}

// 条件がそろうまで、少しずつ待ちながら何度も確かめる
export async function waitFor<T>(
  check: () => Promise<T | undefined>,
  { timeoutMs = 20_000, intervalMs = 500 } = {},
): Promise<T> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const result = await check();
    if (result !== undefined) return result;
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
  throw new Error(`${timeoutMs}ミリ秒待っても、条件がそろいませんでした`);
}
