"""Read-only bridge adapter connecting the public customer portal to
永暘電腦's internal Computer-Information-and-Management-System (CIMS).

Modes:
1. Live Bridge Mode (when REPAIR_API_URL is set):
   Sends server-to-server request to the internal CIMS read-only endpoint
   with Bearer token (`REPAIR_API_TOKEN`). Internal ERP remains behind LAN/VPN.
2. Sanitized Snapshot Mode (default when REPAIR_API_URL is unset):
   Reads strictly sanitized demo/snapshot rows from local SQLite so the
   customer portal works out-of-the-box without exposing real ERP data.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import urllib.error
import urllib.request

from db import Connection


def bridge_status() -> dict:
    url = os.environ.get("REPAIR_API_URL", "").strip()
    if url:
        return {
            "mode": "live_bridge",
            "configured": True,
            "label": "已設定正式維修系統唯讀 Bridge API",
        }
    return {
        "mode": "snapshot_demo",
        "configured": False,
        "label": "目前使用去識別化示範快照（可隨時填入 REPAIR_API_URL 串接正式系統）",
    }


def lookup_repair(con: Connection, code: str, phone_last4: str) -> dict | None:
    """Lookup sanitized customer repair info using device code + phone last 4 digits."""
    code = (code or "").strip().upper()
    last4 = (phone_last4 or "").strip()
    if not re.fullmatch(r"YY-\d{2}-[A-Z0-9]{4,10}", code):
        raise ValueError("設備編號格式不正確，範例：YY-26-A8F1C2")
    if not re.fullmatch(r"\d{4}", last4):
        raise ValueError("請輸入登記手機／電話後四碼（4 位數字）")

    bridge_url = os.environ.get("REPAIR_API_URL", "").strip().rstrip("/")
    if bridge_url:
        token = os.environ.get("REPAIR_API_TOKEN", "")
        payload = json.dumps({"code": code, "phone_last4": last4}).encode("utf-8")
        req = urllib.request.Request(
            f"{bridge_url}/api/public/repair-lookup",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}" if token else "",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                data["source"] = "live_bridge"
                return data
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            raise RuntimeError("目前無法連線至內部維修系統，請稍後再試或聯繫門市。")
        except Exception as exc:
            raise RuntimeError("目前無法連線至內部維修系統，請稍後再試或聯繫門市。") from exc

    # Local sanitized snapshot mode
    dev = con.execute(
        "SELECT * FROM repair_snapshot_devices WHERE upper(code)=?",
        (code,),
    ).fetchone()
    if not dev or not hmac.compare_digest(dev["phone_last4"], last4):
        return None

    rows = con.execute(
        """
        SELECT id, date, status, problem, items_json, public_note, amount, paid, created_at
        FROM repair_snapshot_records
        WHERE device_code=?
        ORDER BY date DESC, created_at DESC
        """,
        (dev["code"],),
    ).fetchall()

    repairs = []
    for r in rows:
        repairs.append(
            {
                "id": r["id"],
                "date": r["date"],
                "status": r["status"],
                "problem": r["problem"],
                "items": json.loads(r["items_json"]),
                "public_note": r["public_note"],
                "amount": r["amount"],
                "paid": bool(r["paid"]),
            }
        )

    open_repairs = [r for r in repairs if r["status"] != "已結案"]
    return {
        "source": "snapshot_demo",
        "device": {
            "code": dev["code"],
            "customer_masked": dev["customer_masked"],
            "name": dev["device_name"],
            "type": dev["device_type"],
            "cpu": dev["cpu"],
            "ram": dev["ram"],
            "storage": dev["storage"],
            "gpu": dev["gpu"],
            "os": dev["os"],
            "serial_masked": dev["serial_masked"],
        },
        "current_status": open_repairs[0]["status"] if open_repairs else "無待修案件",
        "open_count": len(open_repairs),
        "repairs": repairs,
    }
