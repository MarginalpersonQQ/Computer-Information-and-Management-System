"""Daily AI retailer price synchronization engine for 永暘電腦.

Designed with pluggable provider adapters so real retailer APIs / authorized feeds
can be dropped in later. Out of the box, runs a realistic demo-price refresh that
updates `part_quotes`, records `price_history`, and logs anomaly alerts (>2.5% swing).

Run manually or via systemd timer / cron:
    python price_sync.py --run
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random

from db import DB_PATH, Connection, get_db, initialize, now_iso, uid


def sync_mode() -> str:
    if os.environ.get("PRICE_FEED_URL"):
        return "live_feed"
    return "demo_simulation"


def run_price_sync(con: Connection) -> dict:
    """Execute one price sync cycle and persist quotes, history, and change alerts."""
    started = now_iso()
    today = dt.date.today().isoformat()
    mode = sync_mode()

    if mode == "live_feed":
        # Hook for authorized external JSON feed / crawler service returning:
        # [{"part_id": "...", "retailer": "...", "price": 12340, "in_stock": true, "source_url": "..."}]
        import urllib.request

        req = urllib.request.Request(os.environ["PRICE_FEED_URL"])
        token = os.environ.get("PRICE_FEED_TOKEN")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        with urllib.request.urlopen(req, timeout=30) as resp:
            feed_items = json.loads(resp.read().decode("utf-8"))

        updated = 0
        part_ids = set()
        alerts: list[dict] = []
        for item in feed_items:
            pid = item.get("part_id")
            retailer = item.get("retailer")
            price = int(item.get("price", 0))
            if not pid or not retailer or price <= 0:
                continue
            old = con.execute(
                "SELECT price FROM part_quotes WHERE part_id=? AND retailer=?",
                (pid, retailer),
            ).fetchone()
            con.execute(
                """
                INSERT INTO part_quotes(part_id, retailer, price, in_stock, source_url, is_demo, synced_date, updated_at)
                VALUES(?,?,?,?,?,0,?,?)
                ON CONFLICT(part_id, retailer) DO UPDATE SET
                    price=excluded.price, in_stock=excluded.in_stock, source_url=excluded.source_url,
                    is_demo=0, synced_date=excluded.synced_date, updated_at=excluded.updated_at
                """,
                (pid, retailer, price, int(bool(item.get("in_stock", True))), item.get("source_url", ""), today, started),
            )
            if old and old["price"] > 0:
                pct = ((price - old["price"]) / old["price"]) * 100
                if abs(pct) >= 3.0:
                    pname = con.execute("SELECT name FROM parts WHERE id=?", (pid,)).fetchone()
                    alerts.append(
                        {
                            "part": pname["name"] if pname else pid,
                            "type": "drop" if pct < 0 else "rise",
                            "pct": round(pct, 1),
                            "note": f"{retailer} 價格變動：NT$ {old['price']:,} → NT$ {price:,}",
                        }
                    )
            updated += 1
            part_ids.add(pid)
        summary = f"已完成正式資料來源同步：{len(part_ids)} 項零組件、{updated} 筆通路報價。"
    else:
        # Demo simulation: gently move quotes +/- 0.5% to 3.5% and detect significant swings
        rng = random.Random()
        rows = con.execute(
            """
            SELECT q.id, q.part_id, q.retailer, q.price, q.in_stock, p.name AS part_name
            FROM part_quotes q JOIN parts p ON p.id = q.part_id
            WHERE q.price > 0
            """
        ).fetchall()
        updated = 0
        part_ids = set()
        alerts = []
        seen_alert_parts = set()

        for r in rows:
            # Small realistic daily drift
            delta = rng.uniform(-0.028, 0.028)
            new_price = max(100, int(round((r["price"] * (1 + delta)) / 10) * 10))
            in_stock = 1 if rng.random() > 0.04 else 0
            con.execute(
                """
                UPDATE part_quotes
                SET price=?, in_stock=?, is_demo=1, synced_date=?, updated_at=?
                WHERE id=?
                """,
                (new_price, in_stock, today, started, r["id"]),
            )
            pct = ((new_price - r["price"]) / r["price"]) * 100
            if abs(pct) >= 2.2 and r["part_id"] not in seen_alert_parts:
                seen_alert_parts.add(r["part_id"])
                alerts.append(
                    {
                        "part": r["part_name"],
                        "type": "drop" if pct < 0 else "rise",
                        "pct": round(pct, 1),
                        "note": f"示範模擬：{r['retailer']} NT$ {r['price']:,} → NT$ {new_price:,}",
                    }
                )
            updated += 1
            part_ids.add(r["part_id"])

        summary = f"已完成示範比價同步（模擬通路波動）：更新 {len(part_ids)} 項零件、{updated} 筆通路報價，偵測 {len(alerts)} 筆波動提醒。"

    # Roll up min & avg prices into price_history for today
    for pid in part_ids:
        agg = con.execute(
            """
            SELECT MIN(price) AS min_p, CAST(ROUND(AVG(price)) AS INTEGER) AS avg_p
            FROM part_quotes WHERE part_id=? AND price>0
            """,
            (pid,),
        ).fetchone()
        best = con.execute(
            "SELECT retailer FROM part_quotes WHERE part_id=? AND price=? LIMIT 1",
            (pid, agg["min_p"]),
        ).fetchone()
        if agg and agg["min_p"]:
            con.execute(
                """
                INSERT INTO price_history(part_id, synced_date, min_price, avg_price, retailer)
                VALUES(?,?,?,?,?)
                ON CONFLICT(part_id, synced_date) DO UPDATE SET
                    min_price=excluded.min_price, avg_price=excluded.avg_price, retailer=excluded.retailer
                """,
                (pid, today, agg["min_p"], agg["avg_p"], best["retailer"] if best else ""),
            )

    finished = now_iso()
    run_id = uid(10)
    con.execute(
        """
        INSERT INTO price_sync_runs(id, started_at, finished_at, mode, parts_checked, quotes_updated, alerts_json, summary)
        VALUES(?,?,?,?,?,?,?,?)
        """,
        (run_id, started, finished, mode, len(part_ids), updated, json.dumps(alerts[:8], ensure_ascii=False), summary),
    )
    return {
        "id": run_id,
        "mode": mode,
        "parts_checked": len(part_ids),
        "quotes_updated": updated,
        "alerts": alerts[:8],
        "summary": summary,
        "finished_at": finished,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="永暘電腦每日通路價格同步腳本")
    parser.add_argument("--run", action="store_true", help="執行一次價格同步")
    args = parser.parse_args()
    initialize(DB_PATH, seed_demo=True)
    if args.run:
        with get_db() as con:
            result = run_price_sync(con)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        parser.print_help()
