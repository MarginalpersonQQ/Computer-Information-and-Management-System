"""SQLite database schema, migrations, security helpers, and initial seed data for 永暘電腦整合平台."""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / "platform.sqlite3"

ORDER_STATUSES = [
    "pending",          # 待接洽
    "ai_contacting",    # AI接洽中
    "quoted",           # 已確認配置
    "awaiting_payment", # 待付款
    "paid",             # 已付款備貨
    "building",         # 裝機測試中
    "completed",        # 已完成
    "cancelled",        # 已取消
]

ORDER_STATUS_LABELS = {
    "pending": "待接洽",
    "ai_contacting": "AI 接洽中",
    "quoted": "已確認配置",
    "awaiting_payment": "待付款",
    "paid": "已付款備貨",
    "building": "裝機測試中",
    "completed": "已完成",
    "cancelled": "已取消",
}

REPAIR_STATUSES = ["待檢測", "維修中", "待取件", "已完成待送回", "已結案"]

DEFAULT_SITE_CONFIG = {
    "company_name": "永暘電腦",
    "company_en": "YongYang Computer",
    "tagline": "專業維修保養 × 透明進度追蹤 × AI 智慧通路配機",
    "phone": "（請至後台設定門市電話）",
    "line_id": "（請至後台設定 LINE 官方帳號）",
    "email": "service@example.com",
    "address": "（請至後台設定門市地址）",
    "hours": "週一至週六 10:30 – 20:30（週日公休）",
    "bank_info": "示範銀行（000）帳號 0000-0000-0000-00（請於後台替換為正式帳戶）",
    "demo_notice": "目前通路價格與線上金流為示範資料，接上正式排程與金流金鑰後即自動切換為即時資料。",
}


class Connection(sqlite3.Connection):
    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.close()


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def today_str() -> str:
    return dt.date.today().isoformat()


def uid(n: int = 16) -> str:
    return secrets.token_urlsafe(n)


def sha256(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def password_hash(pw: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.scrypt(pw.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1)
    return f"{salt}:{dk.hex()}"


def password_valid(pw: str, stored: str) -> bool:
    try:
        salt, expected = stored.split(":", 1)
    except ValueError:
        return False
    dk = hashlib.scrypt(pw.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1).hex()
    return hmac.compare_digest(dk, expected)


def get_db(path: Path | None = None) -> Connection:
    target = path or DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(target, timeout=20, factory=Connection)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA journal_mode=WAL")
    return con


def initialize(path: Path | None = None, seed_demo: bool = True) -> None:
    with get_db(path) as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                password TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin', 'staff', 'viewer')),
                active INTEGER NOT NULL DEFAULT 1,
                created TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                csrf TEXT NOT NULL,
                expires REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS login_attempts (
                ip TEXT PRIMARY KEY,
                count INTEGER NOT NULL,
                until REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                at TEXT NOT NULL,
                actor TEXT NOT NULL,
                action TEXT NOT NULL,
                target TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            -- 電腦零組件目錄
            CREATE TABLE IF NOT EXISTS parts (
                id TEXT PRIMARY KEY,
                category TEXT NOT NULL CHECK(category IN ('CPU','COOLER','MB','RAM','GPU','SSD','PSU','CASE')),
                brand TEXT NOT NULL,
                name TEXT NOT NULL,
                spec_summary TEXT NOT NULL,
                socket TEXT NOT NULL DEFAULT '',
                ram_type TEXT NOT NULL DEFAULT '',
                form_factor TEXT NOT NULL DEFAULT '',
                tdp_watts INTEGER NOT NULL DEFAULT 0,
                wattage INTEGER NOT NULL DEFAULT 0,
                score_office INTEGER NOT NULL DEFAULT 50,
                score_gaming INTEGER NOT NULL DEFAULT 50,
                score_creator INTEGER NOT NULL DEFAULT 50,
                score_ai INTEGER NOT NULL DEFAULT 50,
                color TEXT NOT NULL DEFAULT 'black',
                tier TEXT NOT NULL DEFAULT 'mainstream',
                active INTEGER NOT NULL DEFAULT 1,
                notes TEXT NOT NULL DEFAULT ''
            );

            -- 通路即時/每日價格快照
            CREATE TABLE IF NOT EXISTS part_quotes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                part_id TEXT NOT NULL REFERENCES parts(id) ON DELETE CASCADE,
                retailer TEXT NOT NULL,
                price INTEGER NOT NULL CHECK(price > 0),
                in_stock INTEGER NOT NULL DEFAULT 1,
                source_url TEXT NOT NULL DEFAULT '',
                is_demo INTEGER NOT NULL DEFAULT 1,
                synced_date TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(part_id, retailer)
            );

            -- 歷史價格紀錄（趨勢圖用）
            CREATE TABLE IF NOT EXISTS price_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                part_id TEXT NOT NULL REFERENCES parts(id) ON DELETE CASCADE,
                synced_date TEXT NOT NULL,
                min_price INTEGER NOT NULL,
                avg_price INTEGER NOT NULL,
                retailer TEXT NOT NULL,
                UNIQUE(part_id, synced_date)
            );

            -- 每日 AI 比價同步執行紀錄
            CREATE TABLE IF NOT EXISTS price_sync_runs (
                id TEXT PRIMARY KEY,
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL,
                mode TEXT NOT NULL,
                parts_checked INTEGER NOT NULL,
                quotes_updated INTEGER NOT NULL,
                alerts_json TEXT NOT NULL,
                summary TEXT NOT NULL
            );

            -- 客戶配機訂單
            CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY,
                order_no TEXT UNIQUE NOT NULL,
                customer_name TEXT NOT NULL,
                contact_method TEXT NOT NULL,
                contact_value TEXT NOT NULL,
                delivery_method TEXT NOT NULL DEFAULT 'pickup',
                budget INTEGER NOT NULL DEFAULT 0,
                usage_tag TEXT NOT NULL DEFAULT '',
                customer_notes TEXT NOT NULL DEFAULT '',
                build_json TEXT NOT NULL,
                total_price INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                assigned_staff TEXT NOT NULL DEFAULT '',
                ai_assistant_enabled INTEGER NOT NULL DEFAULT 0,
                ai_tone TEXT NOT NULL DEFAULT 'warm',
                payment_method TEXT NOT NULL DEFAULT '',
                payment_status TEXT NOT NULL DEFAULT 'unpaid',
                payment_code TEXT NOT NULL DEFAULT '',
                payment_ref TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            -- 訂單溝通與 AI 助理接洽紀錄
            CREATE TABLE IF NOT EXISTS order_messages (
                id TEXT PRIMARY KEY,
                order_id TEXT NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                sender TEXT NOT NULL CHECK(sender IN ('customer','ai_assistant','staff','system')),
                channel TEXT NOT NULL DEFAULT 'web',
                body TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            -- 去識別化的公開維修查詢快照（供未接通正式 ERP Bridge 前展示／或做快取同步）
            CREATE TABLE IF NOT EXISTS repair_snapshot_devices (
                code TEXT PRIMARY KEY,
                phone_last4 TEXT NOT NULL,
                customer_masked TEXT NOT NULL,
                device_name TEXT NOT NULL,
                device_type TEXT NOT NULL,
                cpu TEXT NOT NULL DEFAULT '',
                ram TEXT NOT NULL DEFAULT '',
                storage TEXT NOT NULL DEFAULT '',
                gpu TEXT NOT NULL DEFAULT '',
                os TEXT NOT NULL DEFAULT '',
                serial_masked TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS repair_snapshot_records (
                id TEXT PRIMARY KEY,
                device_code TEXT NOT NULL REFERENCES repair_snapshot_devices(code) ON DELETE CASCADE,
                date TEXT NOT NULL,
                status TEXT NOT NULL,
                problem TEXT NOT NULL,
                items_json TEXT NOT NULL,
                public_note TEXT NOT NULL DEFAULT '',
                amount INTEGER NOT NULL DEFAULT 0,
                paid INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            """
        )

        # Ensure default site config exists
        if not con.execute("SELECT 1 FROM settings WHERE key='site_config'").fetchone():
            con.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?)",
                ("site_config", json.dumps(DEFAULT_SITE_CONFIG, ensure_ascii=False)),
            )

        if seed_demo:
            _seed_parts_if_empty(con)
            _seed_repair_snapshots_if_empty(con)
            _seed_orders_if_empty(con)


def get_site_config(con: Connection) -> dict:
    row = con.execute("SELECT value FROM settings WHERE key='site_config'").fetchone()
    if not row:
        return dict(DEFAULT_SITE_CONFIG)
    merged = dict(DEFAULT_SITE_CONFIG)
    merged.update(json.loads(row["value"]))
    return merged


def audit(con: Connection, actor: str, action: str, target: str) -> None:
    con.execute(
        "INSERT INTO audit_logs(at, actor, action, target) VALUES(?, ?, ?, ?)",
        (now_iso(), actor, action, target),
    )


# --- Curated Taiwan PC hardware catalog (demo reference prices in TWD) ---
SEED_PARTS = [
    # CPUs
    ("cpu-r5-5600", "CPU", "AMD", "Ryzen 5 5600", "6核12緒 / AM4 / 附原廠散熱器", "AM4", "DDR4", "", 65, 0, 82, 72, 62, 48, "black", "budget", 3690),
    ("cpu-r5-7500f", "CPU", "AMD", "Ryzen 5 7500F", "6核12緒 / AM5 / 高 CP 值無內顯", "AM5", "DDR5", "", 65, 0, 86, 86, 74, 58, "black", "mainstream", 5250),
    ("cpu-r7-7700", "CPU", "AMD", "Ryzen 7 7700", "8核16緒 / AM5 / 內顯 + 節能多工", "AM5", "DDR5", "", 65, 0, 92, 90, 86, 68, "black", "mainstream", 9290),
    ("cpu-r7-9800x3d", "CPU", "AMD", "Ryzen 7 9800X3D", "8核16緒 / AM5 / 3D V-Cache 遊戲旗艦", "AM5", "DDR5", "", 120, 0, 92, 100, 88, 72, "black", "enthusiast", 16450),
    ("cpu-r9-9950x", "CPU", "AMD", "Ryzen 9 9950X", "16核32緒 / AM5 / 創作與編譯旗艦", "AM5", "DDR5", "", 170, 0, 98, 92, 100, 88, "black", "enthusiast", 21490),
    ("cpu-i5-12400", "CPU", "Intel", "Core i5-12400", "6核12緒 / LGA1700 / 內顯穩定文書首選", "LGA1700", "DDR4", "", 65, 0, 88, 70, 64, 48, "black", "budget", 4490),
    ("cpu-i5-14500", "CPU", "Intel", "Core i5-14500", "14核20緒 / LGA1700 / 剪輯 QuickSync", "LGA1700", "DDR5", "", 65, 0, 94, 84, 86, 64, "black", "mainstream", 7690),
    ("cpu-i7-14700k", "CPU", "Intel", "Core i7-14700K", "20核28緒 / LGA1700 / 高頻多工", "LGA1700", "DDR5", "", 125, 0, 96, 94, 96, 78, "black", "high", 12990),

    # Coolers
    ("cool-stock", "COOLER", "原廠", "沿用原廠散熱器", "適合 65W 入門文書與輕度遊戲", "ALL", "", "", 0, 0, 70, 60, 55, 50, "black", "budget", 0),
    ("cool-ag400", "COOLER", "DeepCool", "AG400 單塔四熱導管", "安靜高性價比空冷 / 黑", "ALL", "", "", 5, 0, 85, 80, 76, 70, "black", "budget", 690),
    ("cool-pa120w", "COOLER", "Thermalright", "Peerless Assassin 120 SE 白", "雙塔雙風扇 / 壓制 150W 靜音推薦", "ALL", "", "", 8, 0, 90, 90, 90, 88, "white", "mainstream", 1390),
    ("cool-aio360", "COOLER", "Arctic", "Liquid Freezer III 360", "360 一體式水冷 / 旗艦 CPU 專用", "ALL", "", "", 18, 0, 92, 96, 98, 96, "black", "enthusiast", 3290),

    # Motherboards
    ("mb-am4-b550m", "MB", "MSI", "B550M PRO-VDH WIFI", "AM4 / M-ATX / DDR4 / 內建 Wi-Fi", "AM4", "DDR4", "M-ATX", 35, 0, 80, 74, 68, 60, "black", "budget", 3290),
    ("mb-lga1700-b760m-d4", "MB", "ASUS", "PRIME B760M-A WIFI D4", "LGA1700 / M-ATX / DDR4 / Wi-Fi 6", "LGA1700", "DDR4", "M-ATX", 35, 0, 86, 76, 74, 62, "black", "budget", 3990),
    ("mb-lga1700-b760m-d5", "MB", "MSI", "MAG B760M MORTAR WIFI II", "LGA1700 / M-ATX / DDR5 / 強化供電", "LGA1700", "DDR5", "M-ATX", 40, 0, 90, 88, 88, 78, "black", "mainstream", 5690),
    ("mb-am5-b650m", "MB", "ASRock", "B650M Pro RS WiFi", "AM5 / M-ATX / DDR5 / 銀白散熱片", "AM5", "DDR5", "M-ATX", 40, 0, 88, 88, 84, 78, "white", "mainstream", 4690),
    ("mb-am5-b850-tuf", "MB", "ASUS", "TUF GAMING B850-PLUS WIFI", "AM5 / ATX / DDR5 / PCIe 5.0 供電", "AM5", "DDR5", "ATX", 45, 0, 92, 95, 92, 88, "black", "high", 7290),
    ("mb-am5-x870-ice", "MB", "Gigabyte", "X870 AORUS ELITE WIFI7 ICE", "AM5 / ATX / DDR5 / 純白高階主機板", "AM5", "DDR5", "ATX", 50, 0, 94, 98, 96, 94, "white", "enthusiast", 9490),

    # RAM
    ("ram-d4-16", "RAM", "Kingston", "FURY Beast DDR4-3200 16GB (8G×2)", "雙通道文書／入門遊戲", "", "DDR4", "", 6, 0, 82, 70, 62, 50, "black", "budget", 1190),
    ("ram-d4-32", "RAM", "Crucial", "Pro DDR4-3200 32GB (16G×2)", "多開分頁與輕剪輯推薦", "", "DDR4", "", 8, 0, 92, 80, 78, 66, "black", "mainstream", 1990),
    ("ram-d5-32b", "RAM", "TeamGroup", "T-Create Expert DDR5-6000 32GB (16G×2) 黑", "CL30 低延遲 / 主流最佳解", "", "DDR5", "", 10, 0, 94, 92, 88, 78, "black", "mainstream", 3190),
    ("ram-d5-32w", "RAM", "TeamGroup", "T-Create Expert DDR5-6000 32GB (16G×2) 白", "CL30 低延遲 / 白化裝機首選", "", "DDR5", "", 10, 0, 94, 92, 88, 78, "white", "mainstream", 3290),
    ("ram-d5-64", "RAM", "Kingston", "FURY Beast DDR5-6000 64GB (32G×2)", "4K 剪輯 / 虛擬機 / 地端 AI 推薦", "", "DDR5", "", 14, 0, 98, 94, 98, 96, "black", "enthusiast", 6390),

    # GPUs
    ("gpu-igpu", "GPU", "內顯", "使用 CPU 內建顯示晶片", "文書辦公／影片播放最省電安靜", "", "", "", 0, 0, 95, 25, 42, 20, "black", "budget", 0),
    ("gpu-rtx4060", "GPU", "NVIDIA", "GeForce RTX 4060 8GB", "1080p 順跑 3A / 省電 115W", "", "", "", 115, 0, 82, 76, 74, 68, "black", "budget", 9990),
    ("gpu-rtx5060ti", "GPU", "NVIDIA", "GeForce RTX 5060 Ti 16GB", "16GB 大顯存 / 2K 遊戲與入門 AI 首選", "", "", "", 180, 0, 88, 86, 86, 88, "black", "mainstream", 15990),
    ("gpu-rx9070", "GPU", "AMD", "Radeon RX 9070 16GB", "2K 高幀率高性價比光柵表現", "", "", "", 220, 0, 84, 92, 82, 74, "black", "high", 19900),
    ("gpu-rtx5070ti", "GPU", "NVIDIA", "GeForce RTX 5070 Ti 16GB", "2K 滿幀／4K 暢玩與專業剪輯推薦", "", "", "", 300, 0, 90, 96, 94, 92, "white", "high", 28900),
    ("gpu-rtx5080", "GPU", "NVIDIA", "GeForce RTX 5080 16GB", "4K 光追旗艦 / 高效 AI 推論", "", "", "", 360, 0, 92, 100, 98, 96, "black", "enthusiast", 39900),

    # SSDs
    ("ssd-500g", "SSD", "Kioxia", "Exceria G2 500GB NVMe", "TLC 顆粒含快取 / 入門系統碟", "", "", "", 5, 0, 80, 68, 60, 55, "black", "budget", 1290),
    ("ssd-1tb", "SSD", "WD", "Black SN770 1TB PCIe 4.0", "讀寫 5150MB/s / 系統遊戲均衡首選", "", "", "", 6, 0, 90, 88, 82, 76, "black", "mainstream", 2190),
    ("ssd-2tb", "SSD", "Samsung", "990 EVO Plus 2TB PCIe 4.0", "大容量高速素材碟 / 穩定低溫", "", "", "", 8, 0, 94, 94, 94, 90, "black", "high", 4290),
    ("ssd-4tb", "SSD", "WD", "Black SN850X 4TB PCIe 4.0", "旗艦讀寫 / 4K 剪輯與 AI 模型庫", "", "", "", 10, 0, 98, 98, 100, 98, "black", "enthusiast", 9490),

    # PSUs
    ("psu-550", "PSU", "Seasonic", "B12 BC-550 550W 銅牌", "適合文書與 RTX 4060 入門主機", "", "", "", 0, 550, 86, 70, 68, 60, "black", "budget", 1790),
    ("psu-650", "PSU", "MSI", "MAG A650BN 650W 銅牌", "主流單卡穩壓 / 5 年保固", "", "", "", 0, 650, 88, 82, 80, 74, "black", "mainstream", 2090),
    ("psu-750", "PSU", "Seasonic", "Focus GX-750 750W 金牌 全模組", "ATX 3.1 / 安靜全日系電容", "", "", "", 0, 750, 92, 92, 90, 88, "black", "high", 3390),
    ("psu-850w", "PSU", "Corsair", "RM850e White 850W 金牌 全模組", "ATX 3.1 白化線材 / 旗艦顯卡推薦", "", "", "", 0, 850, 94, 96, 96, 96, "white", "enthusiast", 4190),
    ("psu-1000", "PSU", "Seasonic", "Vertex GX-1000 1000W 金牌 全模組", "高瓦數餘裕 / 5080 與多硬碟首選", "", "", "", 0, 1000, 96, 98, 100, 100, "black", "enthusiast", 5990),

    # Cases
    ("case-m-b", "CASE", "Fractal", "Pop Mini Air 黑", "M-ATX 透側 / 散熱網孔好整理", "", "", "M-ATX", 0, 0, 88, 84, 82, 80, "black", "budget", 2190),
    ("case-m-w", "CASE", "Jonsbo", "TK-1 白化海景房 M-ATX", "曲面玻璃美型展示 / 白化熱賣款", "", "", "M-ATX", 0, 0, 86, 90, 86, 82, "white", "mainstream", 2690),
    ("case-a-b", "CASE", "Lian Li", "Lancool 216 黑", "ATX 靜音強風道 / 支援 360 水冷", "", "", "ATX", 0, 0, 90, 94, 94, 92, "black", "high", 2990),
    ("case-a-w", "CASE", "NZXT", "H6 Flow 白", "雙艙海景白化 / ATX 大空間低溫", "", "", "ATX", 0, 0, 90, 96, 94, 92, "white", "enthusiast", 3490),
]

RETAILERS = [
    ("原價屋（示範）", 1.00),
    ("欣亞數位（示範）", 1.015),
    ("PChome 24h（示範）", 1.045),
    ("momo 購物網（示範）", 1.055),
]


def _seed_parts_if_empty(con: Connection) -> None:
    if con.execute("SELECT 1 FROM parts LIMIT 1").fetchone():
        return

    today = dt.date.today()
    ts = now_iso()
    import random

    rng = random.Random(20261227)  # deterministic demo prices
    for row in SEED_PARTS:
        (pid, cat, brand, name, spec, sock, ram_t, ff, tdp, watt, s_off, s_gam, s_cre, s_ai, color, tier, base_price) = row
        con.execute(
            """
            INSERT INTO parts(id, category, brand, name, spec_summary, socket, ram_type, form_factor,
                              tdp_watts, wattage, score_office, score_gaming, score_creator, score_ai,
                              color, tier, active, notes)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,'')
            """,
            (pid, cat, brand, name, spec, sock, ram_t, ff, tdp, watt, s_off, s_gam, s_cre, s_ai, color, tier),
        )
        if base_price == 0:
            continue

        min_today = None
        min_retailer = ""
        sum_today = 0
        for rname, mult in RETAILERS:
            jitter = rng.uniform(-0.02, 0.025)
            p = max(100, int(round((base_price * (mult + jitter)) / 10) * 10))
            in_stock = 1 if rng.random() > 0.06 else 0
            con.execute(
                """
                INSERT INTO part_quotes(part_id, retailer, price, in_stock, source_url, is_demo, synced_date, updated_at)
                VALUES(?,?,?,?,?,1,?,?)
                """,
                (pid, rname, p, in_stock, "", today.isoformat(), ts),
            )
            sum_today += p
            if min_today is None or p < min_today:
                min_today = p
                min_retailer = rname

        # 7 days price history for sparkline visualization
        for offset in range(6, -1, -1):
            d = (today - dt.timedelta(days=offset)).isoformat()
            drift = 1.0 + rng.uniform(-0.035, 0.04) if offset > 0 else 1.0
            hp_min = int(round((min_today * drift) / 10) * 10)
            hp_avg = int(round(((sum_today / len(RETAILERS)) * drift) / 10) * 10)
            con.execute(
                """
                INSERT OR REPLACE INTO price_history(part_id, synced_date, min_price, avg_price, retailer)
                VALUES(?,?,?,?,?)
                """,
                (pid, d, hp_min, hp_avg, min_retailer),
            )

    # Record initial seed sync run
    con.execute(
        """
        INSERT INTO price_sync_runs(id, started_at, finished_at, mode, parts_checked, quotes_updated, alerts_json, summary)
        VALUES(?,?,?,?,?,?,?,?)
        """,
        (
            uid(10),
            ts,
            ts,
            "demo_seed",
            sum(1 for r in SEED_PARTS if r[-1] > 0),
            sum(len(RETAILERS) for r in SEED_PARTS if r[-1] > 0),
            json.dumps(
                [
                    {"part": "GeForce RTX 5060 Ti 16GB", "type": "drop", "pct": -3.1, "note": "示範：通路較上週下調約 $500"},
                    {"part": "T-Create Expert DDR5-6000 32GB", "type": "rise", "pct": 2.4, "note": "示範：記憶體報價微幅上揚"},
                ],
                ensure_ascii=False,
            ),
            "已載入示範通路價格（待設定正式爬蟲／API 來源後自動排程同步）。",
        ),
    )


def _seed_repair_snapshots_if_empty(con: Connection) -> None:
    if con.execute("SELECT 1 FROM repair_snapshot_devices LIMIT 1").fetchone():
        return
    ts = now_iso()
    devices = [
        (
            "YY-26-A8F1C2",
            "1234",
            "陳〇明",
            "主力剪輯工作站",
            "桌上型電腦",
            "AMD Ryzen 7 7700",
            "DDR5 32GB",
            "NVMe 2TB",
            "RTX 4070",
            "Windows 11 Pro",
            "SN-****-9182",
            ts,
        ),
        (
            "YY-26-B4D7E9",
            "5678",
            "林〇庭",
            "商務輕薄筆電",
            "筆記型電腦",
            "Intel Core i5-1340P",
            "16GB",
            "SSD 512GB",
            "Iris Xe",
            "Windows 11 Home",
            "SN-****-4410",
            ts,
        ),
        (
            "YY-26-C9E2A4",
            "9012",
            "示範設計工作室",
            "會議室簡報主機",
            "桌上型電腦",
            "Intel Core i5-12400",
            "DDR4 16GB",
            "SSD 1TB",
            "UHD 730",
            "Windows 11 Pro",
            "SN-****-7733",
            ts,
        ),
    ]
    con.executemany(
        """
        INSERT INTO repair_snapshot_devices(
            code, phone_last4, customer_masked, device_name, device_type,
            cpu, ram, storage, gpu, os, serial_masked, updated_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        devices,
    )

    records = [
        (
            "rep-demo-1", "YY-26-A8F1C2", (dt.date.today() - dt.timedelta(days=1)).isoformat(),
            "維修中", "剪輯輸出時偶爾自動重開機，溫度偏高。",
            json.dumps(["除塵清潔", "更換散熱膏", "更換電源供應器"], ensure_ascii=False),
            "已確認舊電源高負載壓降，正進行 4 小時烤機測試中。", 3800, 0, ts,
        ),
        (
            "rep-demo-2", "YY-26-A8F1C2", (dt.date.today() - dt.timedelta(days=48)).isoformat(),
            "已結案", "擴充 2TB 素材碟並調整 Windows 系統優化。",
            json.dumps(["更換 SSD", "資料備份"], ensure_ascii=False),
            "已完成擴充並通過讀取速度檢測。", 4900, 1, ts,
        ),
        (
            "rep-demo-3", "YY-26-B4D7E9", dt.date.today().isoformat(),
            "已完成待送回", "開機藍畫面，需要保留桌面與文件資料並重灌。",
            json.dumps(["資料備份", "重灌系統", "驅動程式安裝"], ensure_ascii=False),
            "系統已重灌並還原重要文件，安排專人送回中。", 2200, 1, ts,
        ),
        (
            "rep-demo-4", "YY-26-C9E2A4", dt.date.today().isoformat(),
            "待取件", "年度清潔保養與 Office 軟體更新。",
            json.dumps(["除塵清潔", "風扇保養", "Office"], ensure_ascii=False),
            "已清潔完畢並測試穩定，歡迎於營業時間取件。", 1500, 0, ts,
        ),
    ]
    con.executemany(
        """
        INSERT INTO repair_snapshot_records(
            id, device_code, date, status, problem, items_json, public_note, amount, paid, created_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?)
        """,
        records,
    )


def _seed_orders_if_empty(con: Connection) -> None:
    if con.execute("SELECT 1 FROM orders LIMIT 1").fetchone():
        return
    ts = now_iso()
    today_tag = dt.date.today().strftime("%y%m%d")
    sample_build = {
        "items": [
            {"category": "CPU", "part_id": "cpu-r5-7500f", "name": "Ryzen 5 7500F", "price": 5250, "retailer": "原價屋（示範）"},
            {"category": "COOLER", "part_id": "cool-ag400", "name": "AG400 單塔四熱導管", "price": 690, "retailer": "原價屋（示範）"},
            {"category": "MB", "part_id": "mb-am5-b650m", "name": "B650M Pro RS WiFi", "price": 4690, "retailer": "原價屋（示範）"},
            {"category": "RAM", "part_id": "ram-d5-32b", "name": "T-Create Expert DDR5-6000 32GB (16G×2) 黑", "price": 3190, "retailer": "欣亞數位（示範）"},
            {"category": "GPU", "part_id": "gpu-rtx5060ti", "name": "GeForce RTX 5060 Ti 16GB", "price": 15990, "retailer": "原價屋（示範）"},
            {"category": "SSD", "part_id": "ssd-1tb", "name": "Black SN770 1TB PCIe 4.0", "price": 2190, "retailer": "欣亞數位（示範）"},
            {"category": "PSU", "part_id": "psu-650", "name": "MAG A650BN 650W 銅牌", "price": 2090, "retailer": "原價屋（示範）"},
            {"category": "CASE", "part_id": "case-m-b", "name": "Pop Mini Air 黑", "price": 2190, "retailer": "原價屋（示範）"},
        ],
        "estimated_watts": 314,
        "recommended_psu": 550,
        "compatibility_ok": True,
        "warnings": [],
        "summary": "2K 遊戲與輕創作均衡配置（示範單）",
    }
    oid1 = "ord-demo-01"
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
            oid1, f"ORD-{today_tag}-DEMO1", "王〇宇（示範客戶）", "LINE", "@demo_line_id", "pickup",
            38000, "2K 遊戲與剪輯", "希望機身安靜，週末方便來店自取。",
            json.dumps(sample_build, ensure_ascii=False), 36280, "pending",
            "", 0, "warm", "", "unpaid", "PAY-DEMO-001", "", ts, ts,
        ),
    )
    con.execute(
        """
        INSERT INTO order_messages(id, order_id, sender, channel, body, created_at)
        VALUES(?,?,?,?,?,?)
        """,
        (uid(10), oid1, "customer", "web", "已透過 AI 配機送出配機單（預算 NT$ 38,000），希望機身安靜，週末方便來店自取。", ts),
    )
