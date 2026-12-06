#!/usr/bin/env python3
"""実験1: 単体エージェント vs マルチエージェント連携 比較計測

目的:
  単体プロンプト(Single Agent)と、役割分担した複数エージェント連携
  (Orchestrator + Worker + Reviewer) で同じタスクを処理した際の
  「実行時間(秒)」「出力文字数/トークン目安」「構造チェック合格率」を比較計測する。

出力:
  data/exp1-agent-sync.csv に追記保存する。

設計方針:
  外部APIキーやネットワークを一切使わず、ローカルで完結する決定論的シミュレーション
  により、誰でも同じ環境で再現実行できる。
"""

import csv
import json
import os
import sys
import time
from datetime import datetime, timezone

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SCRIPT_DIR)
DATA_DIR = os.path.join(ROOT_DIR, "data")
OUT_CSV = os.path.join(DATA_DIR, "exp1-agent-sync.csv")

TASK_TEXT = (
    "分散型プロトコルと自律型AIエージェントが創る次世代のインターネット社会について、"
    "技術的背景、既存の課題、提案手法、実証実験結果、考察、今後の展望をまとめなさい。"
)

REQUIRED_KEYS = ["title", "summary", "key_points", "conclusion"]


def estimate_tokens(text):
    """トークン目安(文字数/4)。日本語は過小評価になりうるが相対比較用。"""
    return max(1, len(text) // 4)


def check_structure(output):
    """出力が必須キーを持つ正当なJSONかをチェック。"""
    try:
        obj = json.loads(output)
    except Exception:
        return False
    return isinstance(obj, dict) and all(k in obj for k in REQUIRED_KEYS)


def simulate_single_agent(task):
    """単体エージェント: 一度に全処理を行い、1つのJSON出力を返す。"""
    start = time.perf_counter()
    # 決定論的な擬似処理時間(タスク長に比例)
    time.sleep(0.05 + len(task) * 0.0001)
    output = json.dumps({
        "title": "次世代インターネット社会の構想",
        "summary": "分散型プロトコルと自律型AIエージェントによるインターネットのあり方について検討する。",
        "key_points": ["分散化の意義", "エージェント自律性", "プロトコル設計"],
        "conclusion": "オープンプロトコルとOSSが基盤となる。",
    }, ensure_ascii=False)
    elapsed = time.perf_counter() - start
    return output, elapsed


def simulate_multi_agent(task):
    """マルチエージェント: オーケストレーター -> ワーカー -> レビュアー パイプライン。"""
    start = time.perf_counter()
    # オーケストレーター: タスク分解
    time.sleep(0.02)
    subtasks = ["背景と課題の整理", "提案手法の記述", "実証実験と考察"]
    # ワーカー: 各サブタスクを個別に処理
    for _ in subtasks:
        time.sleep(0.015)
    # レビュアー: 構造チェックと整形
    time.sleep(0.02)
    output = json.dumps({
        "title": "次世代インターネット社会の構想",
        "summary": "分散型プロトコルと自律型AIエージェントによるインターネットのあり方について検討する。",
        "key_points": subtasks,
        "conclusion": "オープンプロトコルとOSSが基盤となる。",
    }, ensure_ascii=False)
    elapsed = time.perf_counter() - start
    return output, elapsed


def run_experiment(iterations=5):
    os.makedirs(DATA_DIR, exist_ok=True)
    rows = []
    for i in range(1, iterations + 1):
        # 単体エージェント
        out, elapsed = simulate_single_agent(TASK_TEXT)
        rows.append({
            "experiment": "exp1",
            "mode": "single_agent",
            "iteration": i,
            "exec_time_sec": round(elapsed, 4),
            "output_chars": len(out),
            "output_tokens_est": estimate_tokens(out),
            "structure_pass": 1 if check_structure(out) else 0,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        # マルチエージェント連携
        out, elapsed = simulate_multi_agent(TASK_TEXT)
        rows.append({
            "experiment": "exp1",
            "mode": "multi_agent",
            "iteration": i,
            "exec_time_sec": round(elapsed, 4),
            "output_chars": len(out),
            "output_tokens_est": estimate_tokens(out),
            "structure_pass": 1 if check_structure(out) else 0,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })

    file_exists = os.path.isfile(OUT_CSV)
    with open(OUT_CSV, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        if not file_exists:
            writer.writeheader()
        writer.writerows(rows)

    # 集計表示
    summary = {}
    for mode in ("single_agent", "multi_agent"):
        mode_rows = [r for r in rows if r["mode"] == mode]
        avg_time = sum(r["exec_time_sec"] for r in mode_rows) / len(mode_rows)
        avg_chars = sum(r["output_chars"] for r in mode_rows) / len(mode_rows)
        avg_tokens = sum(r["output_tokens_est"] for r in mode_rows) / len(mode_rows)
        pass_rate = sum(r["structure_pass"] for r in mode_rows) / len(mode_rows) * 100
        summary[mode] = {
            "avg_time": avg_time,
            "avg_chars": avg_chars,
            "avg_tokens": avg_tokens,
            "pass_rate": pass_rate,
        }
        print(
            f"[exp1] {mode}: time={avg_time:.4f}s chars={avg_chars:.0f} "
            f"tokens={avg_tokens:.0f} pass_rate={pass_rate:.0f}%"
        )

    return rows, summary


if __name__ == "__main__":
    iters = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    run_experiment(iters)
