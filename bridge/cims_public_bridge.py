"""Drop-in read-only customer repair lookup Bridge API for
永暘電腦內部維修管理系統 (Computer-Information-and-Management-System).

目的：
讓原本僅限店內 LAN / WireGuard 的維修管理系統**維持完全隔離**，
只另外在內網開立一個極簡、唯讀、需驗證 Bearer Token 的查詢端口，
專供對外網站（yongyang-platform）伺服器對伺服器呼叫。

安全保證：
1. 永遠不讀取 `device_secrets`、`audit`、`users`、`sessions`。
2. 強制驗證客戶輸入的「設備編號 (`YY-XX-XXXXXX`)」+「登記電話後四碼」。
3. 姓名與序號皆做遮罩處理；不回傳地址、LINE ID、AnyDesk 編號與內部員工帳號。
4. 僅允許 `POST /api/public/repair-lookup`，且必須帶有 `REPAIR_API_TOKEN`。

啟動範例（與原系統指向同一個唯讀 SQLite 資料庫）：
    DATA_DIR=/path/to/yongyang/data \
    REPAIR_API_TOKEN="請填入高強度隨機字串" \
    HOST=127.0.0.1 PORT=8081 \
    python cims_public_bridge.py
"""
from __future__ import annotations

import hmac
import json
import os
import re
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

DATA_DIR = Path(os.environ.get("DATA_DIR", "./data"))
DB_FILE = DATA_DIR / "repair.sqlite3"
API_TOKEN = os.environ.get("REPAIR_API_TOKEN", "")


def mask_name(name: str) -> str:
    name = (name or "").strip()
    if len(name) <= 1:
        return name
    if len(name) == 2:
        return name[0] + "〇"
    return name[0] + "〇" * (len(name) - 2) + name[-1]


def mask_serial(serial: str) -> str:
    serial = (serial or "").strip()
    if not serial:
        return ""
    if len(serial) <= 4:
        return "****"
    return "****-" + serial[-4:]


def digits_only(s: str) -> str:
    return re.sub(r"\D+", "", s or "")


def query_device(code: str, phone_last4: str) -> dict | None:
    uri = f"file:{DB_FILE.resolve()}?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        row = con.execute(
            """
            SELECT d.id, d.code, d.name, d.type, d.cpu, d.ram, d.storage, d.gpu, d.os, d.serial,
                   c.name AS customer_name, c.company_name, c.customer_type, c.phone
            FROM devices d
            JOIN customers c ON c.id = d.customer_id
            WHERE upper(d.code) = ? AND d.archived = 0 AND c.archived = 0
            """,
            (code.upper(),),
        ).fetchone()
        if not row:
            return None

        phone_digits = digits_only(row["phone"])
        if len(phone_digits) < 4 or not hmac.compare_digest(phone_digits[-4:], phone_last4):
            return None

        repairs = []
        for r in con.execute(
            """
            SELECT id, date, status, problem, items, notes, amount, paid
            FROM repairs
            WHERE device_id = ?
            ORDER BY date DESC, created DESC
            """,
            (row["id"],),
        ):
            # 若內部備註想對客戶隱藏，可改為只回傳空字串或特定前綴（如「[公開]」）的內容
            raw_note = (r["notes"] or "").strip()
            public_note = raw_note[4:].strip() if raw_note.startswith("[公開]") else ""
            repairs.append(
                {
                    "id": r["id"],
                    "date": r["date"],
                    "status": r["status"],
                    "problem": r["problem"],
                    "items": json.loads(r["items"]),
                    "public_note": public_note,
                    "amount": r["amount"],
                    "paid": bool(r["paid"]),
                }
            )

        open_repairs = [r for r in repairs if r["status"] != "已結案"]
        display_owner = row["company_name"] if row["customer_type"] == "company" else row["customer_name"]
        return {
            "device": {
                "code": row["code"],
                "customer_masked": mask_name(display_owner),
                "name": row["name"],
                "type": row["type"],
                "cpu": row["cpu"],
                "ram": row["ram"],
                "storage": row["storage"],
                "gpu": row["gpu"],
                "os": row["os"],
                "serial_masked": mask_serial(row["serial"]),
            },
            "current_status": open_repairs[0]["status"] if open_repairs else "無待修案件",
            "open_count": len(open_repairs),
            "repairs": repairs,
        }
    finally:
        con.close()


class BridgeHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, obj: dict, status: int = 200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if urlsplit(self.path).path != "/api/public/repair-lookup":
            return self._send({"error": "Not found"}, 404)
        if not API_TOKEN:
            return self._send({"error": "Bridge token not configured"}, 503)
        auth = self.headers.get("Authorization", "")
        if not hmac.compare_digest(auth, f"Bearer {API_TOKEN}"):
            return self._send({"error": "Unauthorized"}, 401)
        size = int(self.headers.get("Content-Length", "0") or 0)
        if size <= 0 or size > 4096:
            return self._send({"error": "Bad request"}, 400)
        data = json.loads(self.rfile.read(size).decode("utf-8"))
        code = str(data.get("code", "")).strip().upper()
        last4 = str(data.get("phone_last4", "")).strip()
        if not re.fullmatch(r"YY-\d{2}-[A-Z0-9]{4,10}", code) or not re.fullmatch(r"\d{4}", last4):
            return self._send({"error": "Invalid lookup parameters"}, 400)
        res = query_device(code, last4)
        if not res:
            return self._send({"error": "Not found"}, 404)
        return self._send(res)


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8081"))
    if not API_TOKEN:
        raise SystemExit("請先設定環境變數 REPAIR_API_TOKEN 以保護唯讀 Bridge API。")
    if not DB_FILE.is_file():
        raise SystemExit(f"找不到資料庫檔案：{DB_FILE}")
    print(f"永暘電腦唯讀維修 Bridge 啟動：{host}:{port}", flush=True)
    ThreadingHTTPServer((host, port), BridgeHandler).serve_forever()
