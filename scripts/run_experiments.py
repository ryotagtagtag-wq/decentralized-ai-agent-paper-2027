#!/usr/bin/env python3
"""実験一括実行スクリプト

機能:
  1. scripts/exp1_agent_comparison.py  を実行し data/exp1-agent-sync.csv を出力
  2. scripts/exp2_decentralized_node.py を実行し data/exp2-protocol-bench.csv を出力
  3. scripts/exp3_failover_test.py     を実行し data/exp3-failover-log.json を出力
  4. 各結果を集計し、paper.md 第4章「実証実験と評価」の表を自動更新する

設計方針:
  すべてローカルで完結。外部API・ネットワーク・秘密鍵を使用しない。
"""

import json
import os
import re
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SCRIPT_DIR)
DATA_DIR = os.path.join(ROOT_DIR, "data")
PAPER_MD = os.path.join(ROOT_DIR, "paper.md")


def run(cmd):
    print(f"[run] {' '.join(cmd)}")
    subprocess.run(cmd, check=True)


def read_csv(path):
    import csv
    rows = []
    if not os.path.isfile(path):
        return rows
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            rows.append(row)
    return rows


def avg(rows, key, cast=float):
    vals = [cast(r[key]) for r in rows if r.get(key) not in (None, "") and r[key] != "None"]
    return sum(vals) / len(vals) if vals else None


def main():
    os.makedirs(DATA_DIR, exist_ok=True)

    # 1. 実験1
    run([sys.executable, os.path.join(SCRIPT_DIR, "exp1_agent_comparison.py"), "5"])
    # 2. 実験2
    run([sys.executable, os.path.join(SCRIPT_DIR, "exp2_decentralized_node.py"), "10"])
    # 3. 実験3
    run([sys.executable, os.path.join(SCRIPT_DIR, "exp3_failover_test.py")])

    # --- 集計 ---
    exp1 = read_csv(os.path.join(DATA_DIR, "exp1-agent-sync.csv"))
    exp2 = read_csv(os.path.join(DATA_DIR, "exp2-protocol-bench.csv"))
    with open(os.path.join(DATA_DIR, "exp3-failover-log.json"), encoding="utf-8") as f:
        exp3 = json.load(f)

    single = [r for r in exp1 if r.get("mode") == "single_agent"]
    multi = [r for r in exp1 if r.get("mode") == "multi_agent"]

    single_avg_time = avg(single, "exec_time_sec")
    multi_avg_time = avg(multi, "exec_time_sec")
    single_pass = avg(single, "structure_pass", cast=float) * 100
    multi_pass = avg(multi, "structure_pass", cast=float) * 100

    avg_latency = avg(exp2, "latency_ms")
    avg_mem_b = avg(exp2, "node_b_rss_mb")

    det_time = exp3.get("detection_time_sec")
    fail_time = exp3.get("failover_time_sec")
    resend_rate = exp3.get("resend_success_rate")

    # スループット目安: 反復数 / 総実行時間
    single_total = sum(float(r["exec_time_sec"]) for r in single)
    multi_total = sum(float(r["exec_time_sec"]) for r in multi)
    single_tps = len(single) / single_total if single_total else None
    multi_tps = len(multi) / multi_total if multi_total else None

    # --- 第4章 セクションを再生成 ---
    chapter = f"""## 5. 第4章：実証実験と評価

### 計測表（Mac環境）

| 項目 | 測定値 | 備考 |
|------|--------|------|
| レイテンシ | {avg_latency:.2f} ms | exp2 平均(HTTP/JSON-RPC, Node-A -> Node-B) |
| スループット | {single_tps:.2f} タスク/秒(単体), {multi_tps:.2f} タスク/秒(マルチ) | exp1 平均 |
| 消費電力 | 未計測 | Mac 環境での消費電力計測は別途実施予定 |

<!-- Mac 環境での計測結果を記入 -->

### 計測表（サーバー環境）

| 項目 | 測定値 | 備考 |
|------|--------|------|
| レイテンシ | {avg_latency:.2f} ms | exp2 平均(Node-B プロセス) |
| スループット | {multi_tps:.2f} タスク/秒 | exp1 マルチエージェント平均 |
| 消費電力 | 未計測 | サーバー環境での消費電力計測は別途実施予定 |

<!-- サーバー環境での計測結果を記入 -->

### 補足：実験詳細（自動生成）

#### 実験1：単体 vs マルチエージェント比較

| モード | 平均実行時間 | 平均出力文字数 | 構造チェック合格率 |
|--------|-------------|---------------|-------------------|
| 単体エージェント | {single_avg_time:.4f} 秒 | {avg(single,'output_chars'):.0f} 文字 | {single_pass:.0f}% |
| マルチエージェント | {multi_avg_time:.4f} 秒 | {avg(multi,'output_chars'):.0f} 文字 | {multi_pass:.0f}% |

出力: `data/exp1-agent-sync.csv`

#### 実験2：分散型ノード間通信ベンチマーク

| 項目 | 測定値 |
|------|--------|
| 平均レイテンシ | {avg_latency:.2f} ms |
| Node-B 平均メモリ使用量 | {avg_mem_b:.2f} MB |
| 反復回数 | {len(exp2)} 回 |

出力: `data/exp2-protocol-bench.csv`

#### 実験3：ノード障害時フォールバックテスト

| 項目 | 測定値 |
|------|--------|
| 障害検知までの時間 | {det_time:.4f} 秒 |
| フォールバック完了までの時間 | {fail_time:.4f} 秒 |
| タスク再送成功率 | {resend_rate:.0f}% |

出力: `data/exp3-failover-log.json`

"""

    with open(PAPER_MD, encoding="utf-8") as f:
        content = f.read()

    # 第4章セクションを置換(## 5. から ## 6. まで)
    pattern = re.compile(
        r"## 5\. 第4章：実証実験と評価.*?(?=\n---\n\n## 6\. 第5章：考察)",
        re.DOTALL,
    )
    new_content, count = pattern.subn(chapter.rstrip("\n"), content)
    if count != 1:
        raise RuntimeError("paper.md の第4章セクションが見つかりませんでした")

    with open(PAPER_MD, "w", encoding="utf-8") as f:
        f.write(new_content)

    print("[run] paper.md 第4章を更新しました")
    print(f"[run] exp1 single_avg_time={single_avg_time:.4f}s multi_avg_time={multi_avg_time:.4f}s")
    print(f"[run] exp2 avg_latency={avg_latency:.2f}ms avg_memB={avg_mem_b:.2f}MB")
    print(f"[run] exp3 detection={det_time}s failover={fail_time}s resend={resend_rate}%")


if __name__ == "__main__":
    main()
