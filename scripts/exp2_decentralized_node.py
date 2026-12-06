#!/usr/bin/env python3
"""実験2: 分散型ノード間通信ベンチマーク (HTTP/JSON-RPC)

目的:
  ローカル環境(Mac / Linux)上で2つの独立したエージェントノード(Node-A / Node-B)を起動し、
  オープンな通信仕様(HTTP/JSON-RPC)でタスク依頼と結果返却を行う。

計測:
  通信往復時間(レイテンシ ms)と各プロセスのメモリ使用量(MB)を計測し、
  data/exp2-protocol-bench.csv に保存する。

起動モード:
  python scripts/exp2_decentralized_node.py        # ベンチマーク実行(クライアント + サーバー子プロセス)
  python scripts/exp2_decentralized_node.py --node-b  # Node-B(サーバー)単体起動

設計方針:
  127.0.0.1 のローカルループバックのみを使用し、外部ネットワークには接続しない。
  外部APIキー・秘密鍵を一切扱わない。
"""

import csv
import http.server
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SCRIPT_DIR)
DATA_DIR = os.path.join(ROOT_DIR, "data")
OUT_CSV = os.path.join(DATA_DIR, "exp2-protocol-bench.csv")

PORT_B = 18762
HEALTH_PATH = "/health"
RPC_PATH = "/rpc"


class NodeBHandler(http.server.BaseHTTPRequestHandler):
    """Node-B: JSON-RPC over HTTP サーバー"""

    def do_POST(self):
        if self.path != RPC_PATH:
            self.send_response(404)
            self.end_headers()
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length)
            req = json.loads(body)
        except Exception:
            self.send_response(400)
            self.end_headers()
            return
        method = req.get("method")
        params = req.get("params", {})
        # 仮想的な軽量処理(エコー＋サイズ計算)
        result = {"echo": params, "processed": len(str(params))}
        resp = {"jsonrpc": "2.0", "id": req.get("id"), "result": result}
        data = json.dumps(resp).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == HEALTH_PATH:
            data = b'{"status":"ok"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        pass


def start_node_b_server():
    """Node-B をフォアグラウンドで起動(--node-b モード用)"""
    server = http.server.HTTPServer(("127.0.0.1", PORT_B), NodeBHandler)
    print(f"[exp2] Node-B listening on 127.0.0.1:{PORT_B}", flush=True)
    server.serve_forever()


def get_rss_mb(pid):
    """ps コマンドでプロセスの RSS(MB) を取得。失敗時は None。"""
    try:
        out = subprocess.check_output(["ps", "-o", "rss=", "-p", str(pid)], text=True)
        kb = int(out.strip().split()[0])
        return round(kb / 1024, 2)
    except Exception:
        return None


def json_rpc_call(method, params, timeout=5):
    """Node-B へ JSON-RPC リクエストを送信し、往復時間(ms)を返す。"""
    payload = json.dumps({
        "jsonrpc": "2.0", "method": method, "params": params, "id": 1
    }).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{PORT_B}{RPC_PATH}",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    start = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp.read()
    return (time.perf_counter() - start) * 1000


def run_benchmark(iterations=10):
    os.makedirs(DATA_DIR, exist_ok=True)

    # Node-B を子プロセスとして起動(メモリ計測のため独立プロセスにする)
    node_b_proc = subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "--node-b"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    # サーバー起動待ち(ヘルスチェックで確実に)
    for _ in range(50):
        try:
            urllib.request.urlopen(
                f"http://127.0.0.1:{PORT_B}{HEALTH_PATH}", timeout=1
            ).read()
            break
        except Exception:
            time.sleep(0.1)
    else:
        node_b_proc.terminate()
        raise RuntimeError("Node-B 起動待ちタイムアウト")

    rows = []
    try:
        for i in range(1, iterations + 1):
            task = {
                "task_id": i,
                "payload": "分散型エージェント連携の検証タスク" * (i % 3 + 1),
            }
            latency_ms = json_rpc_call("execute_task", task)
            mem_a = get_rss_mb(os.getpid())   # Node-A(本プロセス)
            mem_b = get_rss_mb(node_b_proc.pid)  # Node-B(子プロセス)
            rows.append({
                "experiment": "exp2",
                "iteration": i,
                "node_a_rss_mb": mem_a,
                "node_b_rss_mb": mem_b,
                "latency_ms": round(latency_ms, 3),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })
            print(
                f"[exp2] iter={i} latency={latency_ms:.2f}ms "
                f"memA={mem_a}MB memB={mem_b}MB"
            )
    finally:
        node_b_proc.terminate()
        try:
            node_b_proc.wait(timeout=3)
        except Exception:
            node_b_proc.kill()

    file_exists = os.path.isfile(OUT_CSV)
    with open(OUT_CSV, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        if not file_exists:
            writer.writeheader()
        writer.writerows(rows)

    avg_latency = sum(r["latency_ms"] for r in rows) / len(rows)
    valid_b = [r["node_b_rss_mb"] for r in rows if r["node_b_rss_mb"] is not None]
    avg_mem_b = sum(valid_b) / len(valid_b) if valid_b else None
    print(f"[exp2] avg_latency={avg_latency:.2f}ms avg_memB={avg_mem_b}MB")
    return rows


if __name__ == "__main__":
    if "--node-b" in sys.argv:
        start_node_b_server()
    else:
        iters = int(sys.argv[1]) if len(sys.argv) > 1 else 10
        run_benchmark(iters)
