// cdk.out/tree.json から Construct の木を表示する
// 使い方: npx cdk synth > /dev/null && node scripts/print-tree.mjs
import { readFileSync } from 'node:fs';

const { tree } = JSON.parse(readFileSync('cdk.out/tree.json', 'utf8'));

function walk(node, depth) {
  const fqn = node.constructInfo?.fqn ?? '';
  console.log(`${'  '.repeat(depth)}${node.id}  (${fqn})`);
  for (const child of Object.values(node.children ?? {})) {
    walk(child, depth + 1);
  }
}

walk(tree, 0);
