#!/usr/bin/env python3
"""実験3: ノード障害時フォールバックテスト

目的:
  Node-B を意図的に強制終了させた際の
  「障害検知までの時間」「自動再起動・フォールバック完了までの秒数」
  「タスク再送の成功率」を計測する。

出力:
  data/exp3-failover-log.json に保存する。

起動モード:
  python scripts/exp3_failover_test.py        # フェイルオーバーテスト実行
  python scripts/exp3_failover_test.py --node-b  # Node-B(サーバー)単体起動

設計方針:
  127.0.0.1 のローカルループバックのみを使用し、外部ネットワークには接続しない。
  外部APIキー・秘密鍵を一切扱わない。
"""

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
OUT_JSON = os.path.join(DATA_DIR, "exp3-failover-log.json")

PORT_B = 18763
HEALTH_PATH = "/health"
RPC_PATH = "/rpc"
FAILURE_PATH = "/fail"


class NodeBHandler(http.server.BaseHTTPRequestHandler):
    """Node-B: JSON-RPC over HTTP サーバー(障害注入エンドポイント付き)"""

    def do_POST(self):
        if self.path == RPC_PATH:
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                req = json.loads(body)
            except Exception:
                self.send_response(400)
                self.end_headers()
                return
            result = {"echo": req.get("params", {}), "processed": 1}
            resp = {"jsonrpc": "2.0", "id": req.get("id"), "result": result}
            data = json.dumps(resp).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path == FAILURE_PATH:
            # 意図的なプロセス終了(障害シミュレーション)
            self.send_response(200)
            self.end_headers()
            os.kill(os.getpid(), signal.SIGTERM)
        else:
            self.send_response(404)
            self.end_headers()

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
    server = http.server.HTTPServer(("127.0.0.1", PORT_B), NodeBHandler)
    print(f"[exp3] Node-B listening on 127.0.0.1:{PORT_B}", flush=True)
    server.serve_forever()


def health_ok(timeout=0.2):
    try:
        urllib.request.urlopen(
            f"http://127.0.0.1:{PORT_B}{HEALTH_PATH}", timeout=timeout
        ).read()
        return True
    except Exception:
        return False


def json_rpc_call(method, params, timeout=3):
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


def run_failover_test():
    os.makedirs(DATA_DIR, exist_ok=True)

    # Node-B を子プロセスとして起動
    node_b_proc = subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "--node-b"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    # 起動待ち
    for _ in range(50):
        if health_ok():
            break
        time.sleep(0.1)
    else:
        node_b_proc.terminate()
        raise RuntimeError("Node-B 起動待ちタイムアウト")

    result = {
        "experiment": "exp3",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "detection_time_sec": None,
        "failover_time_sec": None,
        "resend_success_rate": None,
        "node_b_pid": node_b_proc.pid,
    }

    try:
        # --- 事前: 正常疎通確認 ---
        pre_ok = health_ok()
        print(f"[exp3] pre_health_ok={pre_ok}")

        # --- 障害注入: Node-B に強制終了を指示(POST) ---
        kill_sent = time.perf_counter()
        try:
            kill_req = urllib.request.Request(
                f"http://127.0.0.1:{PORT_B}{FAILURE_PATH}",
                data=b"",
                method="POST",
            )
            urllib.request.urlopen(kill_req, timeout=2).read()
        except Exception:
            pass  # サーバー終了によりエラーになるのが想定内

        # --- 障害検知: ヘルスチェックが失敗するまでの時間 ---
        detection_start = time.perf_counter()
        detected = False
        while time.perf_counter() - detection_start < 6:
            if not health_ok(timeout=0.2):
                detected = True
                break
            # サーバープロセスが既に終了している場合も検知とみなす
            if node_b_proc.poll() is not None:
                detected = True
                break
            time.sleep(0.05)
        detection_time = time.perf_counter() - detection_start
        result["detection_time_sec"] = round(detection_time, 4)
        print(f"[exp3] detection_time={detection_time:.4f}s detected={detected}")

        # プロセス終了待ち
        try:
            node_b_proc.wait(timeout=5)
        except Exception:
            node_b_proc.kill()

        # --- フォールバック: Node-B を再起動し、正常復帰までの時間 ---
        node_b_proc = subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), "--node-b"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        failover_start = time.perf_counter()
        recovered = False
        while time.perf_counter() - failover_start < 15:
            if health_ok(timeout=0.5):
                recovered = True
                break
            time.sleep(0.1)
        failover_time = time.perf_counter() - failover_start
        result["failover_time_sec"] = round(failover_time, 4)
        print(f"[exp3] failover_time={failover_time:.4f}s recovered={recovered}")

        # --- タスク再送: 成功率の計測(5回) ---
        success_count = 0
        total_count = 5
        for _ in range(total_count):
            try:
                json_rpc_call("execute_task", {"retry": True})
                success_count += 1
            except Exception:
                pass
        resend_rate = success_count / total_count * 100
        result["resend_success_rate"] = round(resend_rate, 2)
        print(f"[exp3] resend_success_rate={resend_rate:.0f}% ({success_count}/{total_count})")

    finally:
        try:
            node_b_proc.terminate()
            node_b_proc.wait(timeout=3)
        except Exception:
            try:
                node_b_proc.kill()
            except Exception:
                pass

    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"[exp3] result written to {OUT_JSON}")
    return result


if __name__ == "__main__":
    if "--node-b" in sys.argv:
        start_node_b_server()
    else:
        run_failover_test()
