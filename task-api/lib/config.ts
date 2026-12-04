// 環境ごとの設定。cdk deploy -c env=prod のように選ぶ（初期値は dev）
export interface TaskApiConfig {
  /** 環境の名前 */
  readonly envName: string;
  /** deploy 先のアカウントとリージョン */
  readonly env: { readonly account: string; readonly region: string };
  /** スタックを消したら、テーブルとバケットの中身も消す（開発用だけ） */
  readonly destroyDataWithStack: boolean;
  /** 添付ファイルをブラウザーから直接読み書きする画面のオリジン */
  readonly corsOrigins: string[];
  /** Emulator の接続先（Emulator で動かすときだけ） */
  readonly emulatorEndpoint?: string;
  /** GitHub Actions から deploy するリポジトリ（`持ち主/名前`。本番だけ） */
  readonly githubRepository?: string;
}

const configs: Record<string, TaskApiConfig> = {
  // 開発：AWS Emulator
  dev: {
    envName: 'dev',
    env: { account: '000000000000', region: 'us-east-1' },
    destroyDataWithStack: true,
    corsOrigins: ['http://localhost:5173'],
    emulatorEndpoint: 'https://127.0.0.1:9297',
  },
  // 本番：本物の AWS（account・corsOrigins・githubRepository を自分のものに書き換える）
  prod: {
    envName: 'prod',
    env: { account: '123456789012', region: 'ap-northeast-1' },
    destroyDataWithStack: false,
    corsOrigins: ['https://tasks.example.com'],
    githubRepository: 'your-name/sakusaku-cdk',
  },
};

export function loadConfig(envName: string): TaskApiConfig {
  const config = configs[envName];
  if (!config) {
    throw new Error(`環境 ${envName} の設定がありません（${Object.keys(configs).join(', ')} のどれか）`);
  }
  return config;
}
