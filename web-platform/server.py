"""永暘電腦整合網站平台主程式。

包含：
- 品牌導覽首頁 / 服務介紹
- 客戶端維修紀錄查詢入口（透過安全唯讀 Bridge 或去識別化快照，不曝露內部 ERP）
- AI 電腦搭配網站（每日通路價格、相容性檢查、條件與對話式推薦、送出配機單）
- 工作人員後台（訂單總覽、指派 AI 助理接洽、付款流程管理、每日比價監控、網站設定）

啟動方式：
    python server.py --init-admin     # 建立管理員帳號
    python server.py --port 8090      # 啟動服務（預設 127.0.0.1:8090）
"""
from __future__ import annotations

import argparse
import datetime as dt
import hmac
import http.cookies
import json
import os
import re
import secrets
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import db
import pc_advisor
import price_sync
import repair_bridge

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8090").rstrip("/")
COOKIE_SECURE = BASE_URL.startswith("https://")
SESSION_COOKIE = "yy_web_session"

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
}

PAGE_ROUTES = {
    "/": "index.html",
    "/index.html": "index.html",
    "/repair": "repair.html",
    "/repair.html": "repair.html",
    "/builder": "builder.html",
    "/builder.html": "builder.html",
    "/staff": "staff.html",
    "/staff.html": "staff.html",
}


def clean_str(obj: dict, key: str, limit: int = 500, required: bool = False) -> str:
    val = obj.get(key, "")
    if not isinstance(val, str):
        raise ValueError(f"欄位格式錯誤：{key}")
    val = val.strip()
    if len(val) > limit:
        raise ValueError(f"欄位長度超過上限：{key}")
    if required and not val:
        raise ValueError(f"請填寫必要欄位：{key}")
    return val


def sanitize_order(row: sqlite3.Row | dict, include_messages: list[dict] | None = None) -> dict:
    d = dict(row)
    d["build"] = json.loads(d.pop("build_json"))
    d["ai_assistant_enabled"] = bool(d["ai_assistant_enabled"])
    d["status_label"] = db.ORDER_STATUS_LABELS.get(d["status"], d["status"])
    if include_messages is not None:
        d["messages"] = include_messages
    return d


def render_payment_page(order: dict, site_config: dict) -> bytes:
    """Clean customer-facing payment confirmation page (ECPay/NewebPay/bank transfer ready)."""
    import html as _h

    items_html = "".join(
        f'<tr><td>{_h.escape(it["category"])}</td><td>{_h.escape(it["name"])}</td>'
        f'<td style="text-align:right">NT$ {int(it["price"]):,}</td></tr>'
        for it in order["build"].get("items", [])
    )
    paid = order["payment_status"] == "paid"
    badge_bg = "#e2f0ed" if paid else "#fbf1dd"
    badge_color = "#1f685c" if paid else "#9a7426"
    badge_text = "已確認付款" if paid else "等待付款確認"
    method_label = {
        "ecpay": "綠界 ECPay 線上刷卡 / ATM（示範流程）",
        "newebpay": "藍新 NewebPay 線上金流（示範流程）",
        "bank": "銀行轉帳匯款",
    }.get(order.get("payment_method") or "bank", "門市確認付款方式")

    action_block = (
        '<div class="notice ok">我們已收到您的款項，門市團隊正安排備貨與裝機測試！有任何疑問歡迎聯繫門市。</div>'
        if paid
        else f"""
        <div class="notice">
          <strong>匯款與金流說明（示範頁面）</strong><br>
          付款方式：{_h.escape(method_label)}<br>
          轉帳參考資訊：{_h.escape(site_config.get("bank_info",""))}<br>
          正式上線填入 ECPay／NewebPay 商店代號與金鑰後，此處將自動導向官方加密結帳頁。
        </div>
        """
    )

    page = f"""<!doctype html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>訂單付款資訊｜{_h.escape(order["order_no"])}｜{_h.escape(site_config["company_name"])}</title>
  <link rel="stylesheet" href="/style.css">
</head>
<body>
  <header class="site-header">
    <div class="container nav-inner">
      <a href="/" class="brand">
        <span class="brand-mark">永</span>
        <span><strong>{_h.escape(site_config["company_name"])}</strong><small>{_h.escape(site_config["company_en"])}</small></span>
      </a>
      <nav class="site-nav">
        <a href="/">首頁導覽</a>
        <a href="/repair">維修查詢</a>
        <a href="/builder">AI 配機</a>
      </nav>
    </div>
  </header>
  <main class="container section-sm" style="max-width:760px">
    <div class="card">
      <div class="row spread" style="margin-bottom:16px">
        <div>
          <span class="eyebrow">專屬付款確認頁</span>
          <h1 style="font-size:26px;margin:4px 0">{_h.escape(order["order_no"])}</h1>
          <p class="muted" style="margin:0">客戶：{_h.escape(order["customer_name"])}｜付款代碼：<code>{_h.escape(order["payment_code"])}</code></p>
        </div>
        <span class="badge" style="background:{badge_bg};color:{badge_color};font-size:13px;padding:7px 12px">{badge_text}</span>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>類別</th><th>零組件</th><th style="text-align:right">參考金額</th></tr></thead>
          <tbody>{items_html}</tbody>
          <tfoot><tr><th colspan="2" style="text-align:right">應付總計</th><th style="text-align:right;font-size:18px;color:#164c43">NT$ {int(order["total_price"]):,}</th></tr></tfoot>
        </table>
      </div>
      <div style="margin-top:20px">{action_block}</div>
      <div class="row" style="margin-top:20px">
        <a href="/" class="btn secondary">返回首頁</a>
        <a href="/builder" class="btn secondary">返回 AI 配機</a>
      </div>
    </div>
  </main>
</body>
</html>"""
    return page.encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "YongYangWeb/1.0"

    def log_message(self, fmt, *args):
        pass

    def send_response_data(
        self,
        data,
        status: int = 200,
        mime: str = "application/json; charset=utf-8",
        cookie: str | None = None,
    ) -> None:
        if mime.startswith("application/json"):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        elif isinstance(data, bytes):
            body = data
        else:
            body = str(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        )
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def make_cookie(self, token: str, max_age: int) -> str:
        flags = f"{SESSION_COOKIE}={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={max_age}"
        if COOKIE_SECURE:
            flags += "; Secure"
        return flags

    def get_session(self, con: db.Connection):
        try:
            jar = http.cookies.SimpleCookie(self.headers.get("Cookie", ""))
            raw_token = jar[SESSION_COOKIE].value
        except (KeyError, http.cookies.CookieError):
            return None
        return con.execute(
            """
            SELECT u.id, u.username, u.name, u.role, s.csrf
            FROM users u JOIN sessions s ON s.user_id = u.id
            WHERE s.token = ? AND s.expires > ? AND u.active = 1
            """,
            (db.sha256(raw_token), time.time()),
        ).fetchone()

    def do_GET(self):
        self._handle(write=False)

    def do_POST(self):
        self._handle(write=True)

    def _handle(self, write: bool):
        try:
            self._dispatch(write)
        except ValueError as exc:
            self.send_response_data({"error": str(exc)}, 400)
        except RuntimeError as exc:
            self.send_response_data({"error": str(exc)}, 502)
        except sqlite3.IntegrityError:
            self.send_response_data({"error": "資料重複或關聯異常，請重新整理後再試。"}, 409)
        except Exception:
            import traceback
            traceback.print_exc()
            self.send_response_data({"error": "伺服器暫時無法處理，請稍後再試。"}, 500)

    def _dispatch(self, write: bool):
        parsed = urlsplit(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        # Static HTML pages
        if not write and path in PAGE_ROUTES:
            file_path = STATIC / PAGE_ROUTES[path]
            return self.send_response_data(file_path.read_bytes(), mime="text/html; charset=utf-8")

        # Static assets
        if not write and path.startswith("/") and "/" not in path[1:]:
            ext = Path(path).suffix.lower()
            target = (STATIC / path[1:]).resolve()
            if ext in MIME_TYPES and ext != ".html" and target.is_file() and target.parent == STATIC.resolve():
                return self.send_response_data(target.read_bytes(), mime=MIME_TYPES[ext])

        # Public payment info page /pay/<payment_code>
        if not write and path.startswith("/pay/"):
            pcode = path[len("/pay/"):].strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{4,40}", pcode):
                return self.send_response_data("找不到付款連結", 404, mime="text/plain; charset=utf-8")
            with db.get_db() as con:
                row = con.execute("SELECT * FROM orders WHERE payment_code=?", (pcode,)).fetchone()
                if not row:
                    return self.send_response_data("找不到付款訂單或連結已失效", 404, mime="text/plain; charset=utf-8")
                order = sanitize_order(row)
                cfg = db.get_site_config(con)
                return self.send_response_data(render_payment_page(order, cfg), mime="text/html; charset=utf-8")

        # Parse JSON body for writes with same-origin guard
        body: dict = {}
        if write:
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                return self.send_response_data({"error": "來源不符"}, 403)
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                return self.send_response_data({"error": "來源不符"}, 403)
            size = int(self.headers.get("Content-Length", "0") or 0)
            if size < 0 or size > 200_000:
                return self.send_response_data({"error": "請求資料過大"}, 413)
            raw = self.rfile.read(size) if size else b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise ValueError("JSON 格式錯誤")
            if not isinstance(body, dict):
                raise ValueError("請求內容必須為 JSON 物件")

        with db.get_db() as con:
            # ================= PUBLIC APIs =================
            if path == "/api/public/site-info" and not write:
                cfg = db.get_site_config(con)
                last_sync = con.execute(
                    "SELECT finished_at, mode, parts_checked, quotes_updated, summary FROM price_sync_runs ORDER BY finished_at DESC LIMIT 1"
                ).fetchone()
                return self.send_response_data(
                    {
                        "site": cfg,
                        "repair_bridge": repair_bridge.bridge_status(),
                        "ai": pc_advisor.ai_status(),
                        "price_sync": dict(last_sync) if last_sync else None,
                    }
                )

            if path == "/api/public/repair-lookup" and write:
                # Light rate limit per IP for lookup security
                ip = self.client_address[0]
                att = con.execute("SELECT count, until FROM login_attempts WHERE ip=?", (f"rep:{ip}",)).fetchone()
                if att and att["until"] > time.time() and att["count"] >= 20:
                    return self.send_response_data({"error": "查詢次數過多，請稍後再試。"}, 429)
                code = clean_str(body, "code", 40, required=True)
                last4 = clean_str(body, "phone_last4", 4, required=True)
                result = repair_bridge.lookup_repair(con, code, last4)
                if not result:
                    cnt = att["count"] + 1 if att and att["until"] > time.time() else 1
                    con.execute("INSERT OR REPLACE INTO login_attempts VALUES(?,?,?)", (f"rep:{ip}", cnt, time.time() + 300))
                    return self.send_response_data({"error": "查無符合的設備編號或登記電話後四碼，請確認後再試。"}, 404)
                con.execute("DELETE FROM login_attempts WHERE ip=?", (f"rep:{ip}",))
                return self.send_response_data(result)

            if path == "/api/public/parts" and not write:
                parts = pc_advisor.load_catalog(con)
                last_sync = con.execute(
                    "SELECT finished_at, mode, summary FROM price_sync_runs ORDER BY finished_at DESC LIMIT 1"
                ).fetchone()
                return self.send_response_data(
                    {
                        "categories": pc_advisor.CATEGORIES,
                        "category_labels": pc_advisor.CATEGORY_LABELS,
                        "parts": parts,
                        "last_sync": dict(last_sync) if last_sync else None,
                        "ai": pc_advisor.ai_status(),
                    }
                )

            if path == "/api/public/check-build" and write:
                selection = body.get("selection", {})
                if not isinstance(selection, dict):
                    raise ValueError("配置格式不正確")
                catalog_map = {p["id"]: p for p in pc_advisor.load_catalog(con)}
                selected = {}
                for cat in pc_advisor.CATEGORIES:
                    pid = selection.get(cat)
                    if pid and pid in catalog_map:
                        selected[cat] = catalog_map[pid]
                return self.send_response_data({"compatibility": pc_advisor.check_compatibility(selected)})

            if path == "/api/public/recommend" and write:
                budget = int(body.get("budget", 35000))
                usage = clean_str(body, "usage", 40) or "gaming_2k"
                color = clean_str(body, "color", 20) or "any"
                cpu_brand = clean_str(body, "cpu_brand", 20) or "any"
                gpu_brand = clean_str(body, "gpu_brand", 20) or "any"
                rec = pc_advisor.recommend_build(con, budget, usage, color, cpu_brand, gpu_brand)
                return self.send_response_data(rec)

            if path == "/api/public/ai-chat" and write:
                msg = clean_str(body, "message", 1000, required=True)
                budget = int(body.get("budget", 35000) or 35000)
                rec = pc_advisor.chat_recommend(con, msg, current_budget=budget)
                return self.send_response_data(rec)

            if path == "/api/public/orders" and write:
                customer_name = clean_str(body, "customer_name", 80, required=True)
                contact_method = clean_str(body, "contact_method", 20, required=True)
                if contact_method not in ("LINE", "電話", "Email"):
                    raise ValueError("聯絡方式請選擇 LINE、電話或 Email")
                contact_value = clean_str(body, "contact_value", 120, required=True)
                delivery_method = clean_str(body, "delivery_method", 20) or "pickup"
                if delivery_method not in ("pickup", "shipping"):
                    raise ValueError("取貨方式不正確")
                usage_tag = clean_str(body, "usage_tag", 80) or "客製電腦配置"
                customer_notes = clean_str(body, "customer_notes", 1500)
                budget = max(0, min(500_000, int(body.get("budget", 0) or 0)))
                selection = body.get("selection", {})
                if not isinstance(selection, dict) or not selection:
                    raise ValueError("請先選擇至少一組電腦配置")

                # Re-price strictly on the server from authoritative catalog (never trust client price)
                catalog_map = {p["id"]: p for p in pc_advisor.load_catalog(con)}
                selected = {}
                items_snapshot = []
                for cat in pc_advisor.CATEGORIES:
                    pid = selection.get(cat)
                    if not pid or pid not in catalog_map:
                        raise ValueError(f"缺少或無效的零組件選擇：{pc_advisor.CATEGORY_LABELS[cat]}")
                    part = catalog_map[pid]
                    if part["category"] != cat:
                        raise ValueError("零組件類別不符")
                    selected[cat] = part
                    items_snapshot.append(
                        {
                            "category": cat,
                            "part_id": part["id"],
                            "name": part["name"],
                            "price": int(part["min_price"]),
                            "retailer": part["best_retailer"],
                        }
                    )
                compat = pc_advisor.check_compatibility(selected)
                if not compat["ok"]:
                    raise ValueError("配置尚有相容性問題，請先修正：" + " / ".join(compat["errors"]))

                oid = db.uid(12)
                order_no = f"ORD-{dt.date.today().strftime('%y%m%d')}-{secrets.token_hex(2).upper()}"
                pay_code = f"PAY-{secrets.token_hex(4).upper()}"
                ts = db.now_iso()
                build_doc = {
                    "items": items_snapshot,
                    "estimated_watts": compat["estimated_watts"],
                    "recommended_psu": compat["recommended_psu"],
                    "compatibility_ok": compat["ok"],
                    "warnings": compat["warnings"],
                    "summary": usage_tag,
                }
                con.execute(
                    """
                    INSERT INTO orders(
                        id, order_no, customer_name, contact_method, contact_value, delivery_method,
                        budget, usage_tag, customer_notes, build_json, total_price, status,
                        assigned_staff, ai_assistant_enabled, ai_tone, payment_method, payment_status,
                        payment_code, payment_ref, created_at, updated_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        oid, order_no, customer_name, contact_method, contact_value, delivery_method,
                        budget, usage_tag, customer_notes, json.dumps(build_doc, ensure_ascii=False),
                        compat["total_min_price"], "pending", "", 0, "warm", "", "unpaid",
                        pay_code, "", ts, ts,
                    ),
                )
                con.execute(
                    "INSERT INTO order_messages(id, order_id, sender, channel, body, created_at) VALUES(?,?,?,?,?,?)",
                    (
                        db.uid(10), oid, "customer", "web",
                        f"已送出配機單（{usage_tag}，預估 NT$ {compat['total_min_price']:,}）。備註：{customer_notes or '無'}",
                        ts,
                    ),
                )
                return self.send_response_data(
                    {
                        "ok": True,
                        "order_no": order_no,
                        "total_price": compat["total_min_price"],
                        "payment_url": f"/pay/{pay_code}",
                    },
                    201,
                )

            # ================= STAFF AUTH =================
            if path == "/api/auth/login" and write:
                ip = self.client_address[0]
                att = con.execute("SELECT count, until FROM login_attempts WHERE ip=?", (f"auth:{ip}",)).fetchone()
                if att and att["until"] > time.time() and att["count"] >= 8:
                    return self.send_response_data({"error": "登入嘗試次數過多，請於 15 分鐘後再試。"}, 429)
                username = clean_str(body, "username", 80, required=True)
                pw = clean_str(body, "password", 200, required=True)
                u = con.execute("SELECT * FROM users WHERE username=? AND active=1", (username,)).fetchone()
                if not u or not db.password_valid(pw, u["password"]):
                    cnt = att["count"] + 1 if att and att["until"] > time.time() else 1
                    con.execute("INSERT OR REPLACE INTO login_attempts VALUES(?,?,?)", (f"auth:{ip}", cnt, time.time() + 900))
                    return self.send_response_data({"error": "帳號或密碼不正確"}, 401)
                con.execute("DELETE FROM login_attempts WHERE ip=?", (f"auth:{ip}",))
                con.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
                token = db.uid(24)
                csrf = db.uid(18)
                con.execute("INSERT INTO sessions VALUES(?,?,?,?)", (db.sha256(token), u["id"], csrf, time.time() + 43200))
                db.audit(con, u["username"], "後台登入", u["id"])
                return self.send_response_data(
                    {"ok": True, "me": {"id": u["id"], "username": u["username"], "name": u["name"], "role": u["role"], "csrf": csrf}},
                    cookie=self.make_cookie(token, 43200),
                )

            if path == "/api/auth/logout" and write:
                try:
                    jar = http.cookies.SimpleCookie(self.headers.get("Cookie", ""))
                    raw_token = jar[SESSION_COOKIE].value
                    con.execute("DELETE FROM sessions WHERE token=?", (db.sha256(raw_token),))
                except (KeyError, http.cookies.CookieError):
                    pass
                return self.send_response_data({"ok": True}, cookie=self.make_cookie("", 0))

            # Everything below requires authenticated staff session
            if not path.startswith("/api/staff/"):
                return self.send_response_data({"error": "找不到資源"}, 404)

            user = self.get_session(con)
            if not user:
                return self.send_response_data({"error": "請先登入門市後台"}, 401)
            if write and not hmac.compare_digest(self.headers.get("X-CSRF-Token", ""), user["csrf"]):
                return self.send_response_data({"error": "CSRF 驗證已過期，請重新整理頁面"}, 403)

            # ================= STAFF APIs =================
            if path == "/api/staff/state" and not write:
                orders_rows = con.execute("SELECT * FROM orders ORDER BY created_at DESC").fetchall()
                orders = [sanitize_order(r) for r in orders_rows]
                sync_runs = [
                    {**dict(r), "alerts": json.loads(r["alerts_json"])}
                    for r in con.execute("SELECT * FROM price_sync_runs ORDER BY finished_at DESC LIMIT 10")
                ]
                parts = pc_advisor.load_catalog(con)
                stats = {
                    "total_orders": len(orders),
                    "pending": sum(1 for o in orders if o["status"] == "pending"),
                    "ai_contacting": sum(1 for o in orders if o["status"] == "ai_contacting"),
                    "awaiting_payment": sum(1 for o in orders if o["status"] == "awaiting_payment"),
                    "paid_revenue": sum(o["total_price"] for o in orders if o["payment_status"] == "paid"),
                }
                return self.send_response_data(
                    {
                        "me": {"id": user["id"], "username": user["username"], "name": user["name"], "role": user["role"], "csrf": user["csrf"]},
                        "stats": stats,
                        "status_labels": db.ORDER_STATUS_LABELS,
                        "statuses": db.ORDER_STATUSES,
                        "orders": orders,
                        "sync_runs": sync_runs,
                        "parts": parts,
                        "site_config": db.get_site_config(con),
                        "integrations": {
                            "ai": pc_advisor.ai_status(),
                            "repair_bridge": repair_bridge.bridge_status(),
                            "price_sync_mode": price_sync.sync_mode(),
                            "payment_gateway": "示範金流（可串接綠界 ECPay／藍新 NewebPay）",
                        },
                    }
                )

            if path == "/api/staff/order-detail" and not write:
                oid = (qs.get("id", [""])[0]).strip()
                row = con.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
                if not row:
                    return self.send_response_data({"error": "找不到訂單"}, 404)
                msgs = [
                    dict(m)
                    for m in con.execute("SELECT * FROM order_messages WHERE order_id=? ORDER BY created_at ASC", (oid,))
                ]
                return self.send_response_data({"order": sanitize_order(row, include_messages=msgs)})

            if not write:
                return self.send_response_data({"error": "找不到端點"}, 404)

            if user["role"] == "viewer":
                return self.send_response_data({"error": "唯讀帳號無法修改資料"}, 403)

            if path == "/api/staff/order/update":
                oid = clean_str(body, "id", 80, required=True)
                row = con.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
                if not row:
                    return self.send_response_data({"error": "找不到訂單"}, 404)
                status = clean_str(body, "status", 30) or row["status"]
                if status not in db.ORDER_STATUSES:
                    raise ValueError("訂單狀態不正確")
                assigned_staff = clean_str(body, "assigned_staff", 80) if "assigned_staff" in body else row["assigned_staff"]
                payment_method = clean_str(body, "payment_method", 30) if "payment_method" in body else row["payment_method"]
                payment_status = clean_str(body, "payment_status", 20) if "payment_status" in body else row["payment_status"]
                if payment_status not in ("unpaid", "pending", "paid", "refunded"):
                    raise ValueError("付款狀態不正確")
                payment_ref = clean_str(body, "payment_ref", 100) if "payment_ref" in body else row["payment_ref"]
                ts = db.now_iso()
                con.execute(
                    """
                    UPDATE orders
                    SET status=?, assigned_staff=?, payment_method=?, payment_status=?, payment_ref=?, updated_at=?
                    WHERE id=?
                    """,
                    (status, assigned_staff, payment_method, payment_status, payment_ref, ts, oid),
                )
                note = f"狀態更新為「{db.ORDER_STATUS_LABELS[status]}」，付款狀態：{payment_status}"
                if payment_ref:
                    note += f"（核對碼：{payment_ref}）"
                con.execute(
                    "INSERT INTO order_messages(id, order_id, sender, channel, body, created_at) VALUES(?,?,?,?,?,?)",
                    (db.uid(10), oid, "system", "staff", note, ts),
                )
                db.audit(con, user["username"], "更新訂單", oid)
                return self.send_response_data({"ok": True})

            if path == "/api/staff/order/ai-draft":
                oid = clean_str(body, "id", 80, required=True)
                tone = clean_str(body, "tone", 20) or "warm"
                row = con.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
                if not row:
                    return self.send_response_data({"error": "找不到訂單"}, 404)
                cfg = db.get_site_config(con)
                draft = pc_advisor.generate_staff_followup(dict(row), tone=tone, site_config=cfg)
                return self.send_response_data(draft)

            if path == "/api/staff/order/ai-assign":
                oid = clean_str(body, "id", 80, required=True)
                tone = clean_str(body, "tone", 20) or "warm"
                message_text = clean_str(body, "message", 2500, required=True)
                channel = clean_str(body, "channel", 30) or "LINE"
                row = con.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
                if not row:
                    return self.send_response_data({"error": "找不到訂單"}, 404)
                ts = db.now_iso()
                new_status = "ai_contacting" if row["status"] == "pending" else row["status"]
                con.execute(
                    """
                    UPDATE orders
                    SET ai_assistant_enabled=1, ai_tone=?, assigned_staff=?, status=?, updated_at=?
                    WHERE id=?
                    """,
                    (tone, row["assigned_staff"] or user["name"], new_status, ts, oid),
                )
                con.execute(
                    "INSERT INTO order_messages(id, order_id, sender, channel, body, created_at) VALUES(?,?,?,?,?,?)",
                    (db.uid(10), oid, "ai_assistant", channel, message_text, ts),
                )
                db.audit(con, user["username"], "指派 AI 助理接洽", oid)
                return self.send_response_data({"ok": True, "status": new_status})

            if path == "/api/staff/order/create-payment-link":
                oid = clean_str(body, "id", 80, required=True)
                method = clean_str(body, "payment_method", 20, required=True)
                if method not in ("ecpay", "newebpay", "bank"):
                    raise ValueError("不支援的付款方式")
                row = con.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
                if not row:
                    return self.send_response_data({"error": "找不到訂單"}, 404)
                pay_code = row["payment_code"] or f"PAY-{secrets.token_hex(4).upper()}"
                ts = db.now_iso()
                con.execute(
                    """
                    UPDATE orders
                    SET payment_method=?, payment_status='pending', payment_code=?, status='awaiting_payment', updated_at=?
                    WHERE id=?
                    """,
                    (method, pay_code, ts, oid),
                )
                pay_url = f"/pay/{pay_code}"
                label = {"ecpay": "綠界 ECPay（示範）", "newebpay": "藍新 NewebPay（示範）", "bank": "銀行轉帳匯款"}[method]
                con.execute(
                    "INSERT INTO order_messages(id, order_id, sender, channel, body, created_at) VALUES(?,?,?,?,?,?)",
                    (db.uid(10), oid, "system", "payment", f"已建立付款連結（{label}）：{pay_url}", ts),
                )
                db.audit(con, user["username"], "建立付款連結", oid)
                return self.send_response_data({"ok": True, "payment_code": pay_code, "payment_url": pay_url})

            if path == "/api/staff/price-sync":
                result = price_sync.run_price_sync(con)
                db.audit(con, user["username"], "執行通路比價同步", result["id"])
                return self.send_response_data(result)

            if path == "/api/staff/site-config":
                if user["role"] != "admin":
                    return self.send_response_data({"error": "僅限管理員修改網站設定"}, 403)
                cfg = db.get_site_config(con)
                for k in ("company_name", "company_en", "tagline", "phone", "line_id", "email", "address", "hours", "bank_info", "demo_notice"):
                    if k in body:
                        cfg[k] = clean_str(body, k, 300)
                con.execute(
                    "INSERT OR REPLACE INTO settings(key, value) VALUES('site_config', ?)",
                    (json.dumps(cfg, ensure_ascii=False),),
                )
                db.audit(con, user["username"], "更新網站設定", "site_config")
                return self.send_response_data({"ok": True, "site_config": cfg})

            return self.send_response_data({"error": "找不到操作"}, 404)


def main():
    parser = argparse.ArgumentParser(description="永暘電腦整合網站平台")
    parser.add_argument("--init-admin", action="store_true", help="互動式建立管理員帳號")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8090")))
    args = parser.parse_args()

    db.initialize(db.DB_PATH, seed_demo=True)

    if args.init_admin:
        import getpass
        with db.get_db() as con:
            if con.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                raise SystemExit("資料庫已有帳號，請勿重複初始化。")
            username = input("管理員帳號（英數字，至少 3 字）：").strip()
            pw = getpass.getpass("密碼（至少 10 字）：")
            confirm = getpass.getpass("再次輸入密碼：")
            if not re.fullmatch(r"[a-zA-Z0-9_.-]{3,80}", username) or len(pw) < 10 or pw != confirm:
                raise SystemExit("帳號或密碼格式錯誤，或兩次輸入不一致。")
            con.execute(
                "INSERT INTO users(id, username, name, password, role, active, created) VALUES(?,?,?,?,?,1,?)",
                (db.uid(12), username, "系統管理員", db.password_hash(pw), "admin", db.now_iso()),
            )
            print("管理員帳號已建立。")
        return

    print(f"永暘電腦整合平台啟動於 http://{args.host}:{args.port} (BASE_URL={BASE_URL})", flush=True)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
