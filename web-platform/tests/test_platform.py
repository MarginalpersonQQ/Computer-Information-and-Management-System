"""Automated tests for 永暘電腦整合網站平台 & CIMS 唯讀 Bridge."""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(REPO_ROOT / "bridge"))

import cims_public_bridge
import db
import pc_advisor
import price_sync
import repair_bridge
import server


class TestYongYangPlatform(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "platform.sqlite3"
        db.DB_PATH = self.db_path
        db.initialize(self.db_path, seed_demo=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_repair_lookup_privacy_and_validation(self):
        with db.get_db(self.db_path) as con:
            res = repair_bridge.lookup_repair(con, "YY-26-A8F1C2", "1234")
            self.assertIsNotNone(res)
            self.assertEqual(res["current_status"], "維修中")
            self.assertNotIn("phone_last4", json.dumps(res))
            self.assertNotIn("password", json.dumps(res))
            # Wrong last4 rejected
            self.assertIsNone(repair_bridge.lookup_repair(con, "YY-26-A8F1C2", "9999"))
            with self.assertRaises(ValueError):
                repair_bridge.lookup_repair(con, "INVALID", "1234")

    def test_cims_public_bridge_readonly(self):
        # Create a temp DB mimicking the exact schema of Computer-Information-and-Management-System
        cims_db = Path(self.tmp.name) / "repair.sqlite3"
        con = sqlite3.connect(cims_db)
        con.executescript(
            """
            CREATE TABLE customers(id TEXT PRIMARY KEY, name TEXT, phone TEXT, line TEXT, notes TEXT,
                                   archived INTEGER DEFAULT 0, customer_type TEXT DEFAULT 'personal',
                                   company_name TEXT DEFAULT '', line_id TEXT DEFAULT '', address TEXT DEFAULT '');
            CREATE TABLE devices(id TEXT PRIMARY KEY, code TEXT, customer_id TEXT, name TEXT, type TEXT,
                                 cpu TEXT, ram TEXT, storage TEXT, gpu TEXT, os TEXT, serial TEXT,
                                 notes TEXT, created TEXT, archived INTEGER DEFAULT 0, anydesk TEXT DEFAULT '');
            CREATE TABLE repairs(id TEXT PRIMARY KEY, device_id TEXT, date TEXT, status TEXT, problem TEXT,
                                 items TEXT, notes TEXT, amount INTEGER, paid INTEGER, author TEXT, created TEXT);
            CREATE TABLE device_secrets(device_id TEXT PRIMARY KEY, encrypted TEXT);
            INSERT INTO customers VALUES('c1','陳大明','0912-345-678','@secret_line','VIP',0,'personal','','secret_id','台北市秘密地址1號');
            INSERT INTO devices VALUES('d1','YY-26-XYZ123','c1','主力主機','桌上型電腦','i5','32G','1T','RTX','Win11','SN998877','內部備註','2026-01-01',0,'999888777');
            INSERT INTO repairs VALUES('r1','d1','2026-12-20','待取件','不開機','["更換電源供應器"]','[公開]已更換並測穩',2500,0,'tech','2026-12-20');
            INSERT INTO repairs VALUES('r2','d1','2026-11-01','已結案','重灌','["重灌系統"]','內部私密備註不應顯示',1000,1,'tech','2026-11-01');
            INSERT INTO device_secrets VALUES('d1','SUPER_SECRET_FERNET_TOKEN');
            """
        )
        con.commit()
        con.close()

        orig_file = cims_public_bridge.DB_FILE
        cims_public_bridge.DB_FILE = cims_db
        try:
            found = cims_public_bridge.query_device("YY-26-XYZ123", "5678")
            self.assertIsNotNone(found)
            raw = json.dumps(found, ensure_ascii=False)
            # Masked values & strict leakage checks
            self.assertEqual(found["device"]["customer_masked"], "陳〇明")
            self.assertEqual(found["device"]["serial_masked"], "****-8877")
            self.assertNotIn("台北市秘密地址", raw)
            self.assertNotIn("secret_id", raw)
            self.assertNotIn("999888777", raw)
            self.assertNotIn("SUPER_SECRET", raw)
            self.assertNotIn("內部私密備註不應顯示", raw)
            self.assertIn("已更換並測穩", raw)
            self.assertIsNone(cims_public_bridge.query_device("YY-26-XYZ123", "0000"))
        finally:
            cims_public_bridge.DB_FILE = orig_file

    def test_compatibility_checks(self):
        with db.get_db(self.db_path) as con:
            by_id = {p["id"]: p for p in pc_advisor.load_catalog(con)}
            # Incompatible socket (AM5 CPU + LGA1700 MB)
            bad = pc_advisor.check_compatibility(
                {"CPU": by_id["cpu-r5-7500f"], "MB": by_id["mb-lga1700-b760m-d5"], "GPU": by_id["gpu-igpu"]}
            )
            self.assertFalse(bad["ok"])
            self.assertTrue(len(bad["errors"]) >= 2)  # socket + 7500F needs GPU

    def test_ai_chat_recommend_and_price_sync(self):
        with db.get_db(self.db_path) as con:
            rec = pc_advisor.chat_recommend(con, "預算 4 萬 5，想玩 2K 黑神話，希望白色海景機殼")
            self.assertTrue(rec["compatibility"]["ok"])
            self.assertEqual(rec["intent"]["budget"], 45000)
            self.assertEqual(rec["intent"]["color"], "white")
            self.assertLessEqual(rec["compatibility"]["total_min_price"], 45000)

            sync_res = price_sync.run_price_sync(con)
            self.assertGreater(sync_res["parts_checked"], 20)
            self.assertGreater(sync_res["quotes_updated"], 80)

    def test_http_end_to_end_order_and_staff_workflow(self):
        with db.get_db(self.db_path) as con:
            con.execute(
                "INSERT INTO users(id,username,name,password,role,active,created) VALUES(?,?,?,?,?,1,?)",
                ("u1", "admin_test", "測試管理員", db.password_hash("StrongPass!234"), "admin", db.now_iso()),
            )
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{port}"

        def req(method, path, body=None, headers=None):
            h = headers or {}
            data = None
            if body is not None:
                data = json.dumps(body).encode("utf-8")
                h["Content-Type"] = "application/json"
            r = urllib.request.Request(base + path, data=data, headers=h, method=method)
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, resp.headers, json.loads(resp.read().decode("utf-8"))

        try:
            # 1. Public recommendation
            st, _, rec = req("POST", "/api/public/recommend", {"budget": 40000, "usage": "gaming_2k"})
            self.assertEqual(st, 200)
            self.assertTrue(rec["compatibility"]["ok"])

            # 2. Public order submission (server recomputes authoritative total)
            st, _, created = req(
                "POST",
                "/api/public/orders",
                {
                    "customer_name": "測試買家",
                    "contact_method": "LINE",
                    "contact_value": "@test_buyer",
                    "delivery_method": "pickup",
                    "budget": 40000,
                    "usage_tag": "2K 電競",
                    "selection": rec["selection"],
                },
            )
            self.assertEqual(st, 201)
            self.assertEqual(created["total_price"], rec["compatibility"]["total_min_price"])

            # 3. Unauthenticated staff access denied
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                req("GET", "/api/staff/state")
            self.assertEqual(ctx.exception.code, 401)

            # 4. Login & get CSRF + Cookie
            st, hdrs, auth = req("POST", "/api/auth/login", {"username": "admin_test", "password": "StrongPass!234"})
            self.assertEqual(st, 200)
            cookie = hdrs.get("Set-Cookie").split(";", 1)[0]
            csrf = auth["me"]["csrf"]
            ah = {"Cookie": cookie, "X-CSRF-Token": csrf}

            # 5. Missing CSRF blocked
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                req("POST", "/api/staff/price-sync", {}, {"Cookie": cookie})
            self.assertEqual(ctx.exception.code, 403)

            # 6. Fetch staff state & find created order
            st, _, state = req("GET", "/api/staff/state", headers={"Cookie": cookie})
            self.assertEqual(st, 200)
            target = next(o for o in state["orders"] if o["order_no"] == created["order_no"])

            # 7. AI draft + assign + create payment link
            st, _, draft = req("POST", "/api/staff/order/ai-draft", {"id": target["id"], "tone": "warm"}, ah)
            self.assertEqual(st, 200)
            self.assertIn("測試買家", draft["body"])

            st, _, assigned = req(
                "POST",
                "/api/staff/order/ai-assign",
                {"id": target["id"], "tone": "warm", "channel": "LINE", "message": draft["body"]},
                ah,
            )
            self.assertEqual(st, 200)
            self.assertEqual(assigned["status"], "ai_contacting")

            st, _, pay = req(
                "POST",
                "/api/staff/order/create-payment-link",
                {"id": target["id"], "payment_method": "ecpay"},
                ah,
            )
            self.assertEqual(st, 200)
            with urllib.request.urlopen(base + pay["payment_url"], timeout=5) as resp:
                html = resp.read().decode("utf-8")
                self.assertIn(created["order_no"], html)
                self.assertIn("等待付款確認", html)
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
