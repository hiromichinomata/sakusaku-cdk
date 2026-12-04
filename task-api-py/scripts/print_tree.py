# cdk.out/tree.json から Construct の木を表示する
# 使い方: cdk synth > /dev/null && python3 scripts/print_tree.py
import json
from pathlib import Path

tree = json.loads(Path("cdk.out/tree.json").read_text(encoding="utf-8"))["tree"]


def walk(node: dict, depth: int) -> None:
    fqn = node.get("constructInfo", {}).get("fqn", "")
    print(f"{'  ' * depth}{node['id']}  ({fqn})")
    for child in node.get("children", {}).values():
        walk(child, depth + 1)


walk(tree, 0)
