"""AI PC Build Advisor, compatibility engine, and staff follow-up assistant for 永暘電腦.

Supports any OpenAI-compatible endpoint (via AI_BASE_URL / AI_API_KEY / AI_MODEL)
or Gemini REST API (via GEMINI_API_KEY), with a deterministic smart fallback engine
so recommendations and staff AI outreach work smoothly even without API keys.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

from db import Connection

CATEGORIES = ["CPU", "COOLER", "MB", "RAM", "GPU", "SSD", "PSU", "CASE"]
CATEGORY_LABELS = {
    "CPU": "處理器 CPU",
    "COOLER": "散熱器",
    "MB": "主機板",
    "RAM": "記憶體",
    "GPU": "顯示卡",
    "SSD": "固態硬碟",
    "PSU": "電源供應器",
    "CASE": "機殼",
}


def ai_status() -> dict:
    if os.environ.get("GEMINI_API_KEY"):
        return {
            "provider": "gemini",
            "configured": True,
            "model": os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
            "label": "已連接 Gemini API",
        }
    if os.environ.get("AI_API_KEY"):
        return {
            "provider": "openai_compatible",
            "configured": True,
            "model": os.environ.get("AI_MODEL", "gpt-4o-mini"),
            "label": "已連接 OpenAI 相容 LLM API",
        }
    return {
        "provider": "local_rules",
        "configured": False,
        "model": "deterministic-pc-advisor-v1",
        "label": "內建智慧配機規則引擎（設定 API Key 後可啟用生成式 LLM）",
    }


def _call_llm(system_prompt: str, user_prompt: str, temperature: float = 0.5) -> str | None:
    """Optional external LLM call. Returns None if not configured or on error."""
    gemini_key = os.environ.get("GEMINI_API_KEY")
    if gemini_key:
        model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": 900},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=18) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return data["candidates"][0]["content"]["parts"][0]["text"].strip()
        except Exception:
            return None

    api_key = os.environ.get("AI_API_KEY")
    if api_key:
        base_url = os.environ.get("AI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        model = os.environ.get("AI_MODEL", "gpt-4o-mini")
        payload = {
            "model": model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        req = urllib.request.Request(
            f"{base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=18) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return data["choices"][0]["message"]["content"].strip()
        except Exception:
            return None
    return None


def load_catalog(con: Connection) -> list[dict]:
    parts = [dict(r) for r in con.execute("SELECT * FROM parts WHERE active=1 ORDER BY category, id")]
    quotes_by_part: dict[str, list[dict]] = {}
    for q in con.execute("SELECT * FROM part_quotes ORDER BY price ASC"):
        quotes_by_part.setdefault(q["part_id"], []).append(dict(q))
    history_by_part: dict[str, list[dict]] = {}
    for h in con.execute("SELECT * FROM price_history ORDER BY synced_date ASC"):
        history_by_part.setdefault(h["part_id"], []).append(
            {"date": h["synced_date"], "min": h["min_price"], "avg": h["avg_price"]}
        )

    for p in parts:
        qs = quotes_by_part.get(p["id"], [])
        in_stock = [q for q in qs if q["in_stock"]] or qs
        p["quotes"] = qs
        p["history"] = history_by_part.get(p["id"], [])
        if in_stock:
            best = min(in_stock, key=lambda x: x["price"])
            p["min_price"] = best["price"]
            p["best_retailer"] = best["retailer"]
            p["avg_price"] = int(round(sum(q["price"] for q in qs) / len(qs)))
            p["max_price"] = max(q["price"] for q in qs)
            p["is_demo"] = bool(best["is_demo"])
            p["synced_date"] = best["synced_date"]
        else:
            p["min_price"] = 0
            p["best_retailer"] = "內含 / 無需另購"
            p["avg_price"] = 0
            p["max_price"] = 0
            p["is_demo"] = True
            p["synced_date"] = ""
    return parts


def check_compatibility(selected: dict[str, dict]) -> dict:
    """Validate hardware compatibility and estimate total wattage headroom."""
    warnings: list[str] = []
    errors: list[str] = []
    cpu = selected.get("CPU")
    mb = selected.get("MB")
    ram = selected.get("RAM")
    gpu = selected.get("GPU")
    psu = selected.get("PSU")
    case = selected.get("CASE")
    cooler = selected.get("COOLER")

    if cpu and mb and cpu["socket"] != mb["socket"]:
        errors.append(f"腳位不相容：{cpu['name']} ({cpu['socket']}) 無法安裝於 {mb['name']} ({mb['socket']})。")
    if mb and ram and mb["ram_type"] != ram["ram_type"]:
        errors.append(f"記憶體世代不相容：{mb['name']} 僅支援 {mb['ram_type']}，請更換 {mb['ram_type']} 記憶體。")
    if mb and case and mb["form_factor"] == "ATX" and case["form_factor"] == "M-ATX":
        errors.append(f"機殼尺寸過小：ATX 主機板 {mb['name']} 無法裝入 M-ATX 機殼 {case['name']}。")

    if cpu and cooler and cooler["id"] == "cool-stock" and cpu["tdp_watts"] > 65:
        warnings.append(f"{cpu['name']} 功耗 {cpu['tdp_watts']}W 較高，建議改選塔式空冷或水冷以降低噪音與降頻風險。")
    if cpu and gpu and gpu["id"] == "gpu-igpu" and cpu["id"] == "cpu-r5-7500f":
        errors.append("Ryzen 5 7500F 無內建顯示晶片，必須搭配獨立顯示卡才能輸出畫面。")

    est_watts = 0
    for cat in ("CPU", "COOLER", "MB", "RAM", "GPU", "SSD"):
        if cat in selected:
            est_watts += int(selected[cat].get("tdp_watts", 0))
    # Add overhead for fans/USB/motherboard spikes
    est_watts += 45
    rec_psu = max(450, int(((est_watts * 1.45) + 49) // 50) * 50)

    if psu:
        psu_w = int(psu.get("wattage", 0))
        if psu_w < est_watts + 80:
            errors.append(f"電源供應器不足：預估整機功耗 {est_watts}W，建議至少 {rec_psu}W，目前僅 {psu_w}W。")
        elif psu_w < rec_psu:
            warnings.append(f"電源餘裕略緊：預估整機功耗 {est_watts}W，建議 {rec_psu}W 以上會更安靜穩定。")

    total_min = sum(int(selected[c]["min_price"]) for c in CATEGORIES if c in selected)
    total_avg = sum(int(selected[c]["avg_price"]) for c in CATEGORIES if c in selected)

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "estimated_watts": est_watts,
        "recommended_psu": rec_psu,
        "total_min_price": total_min,
        "total_avg_price": total_avg,
        "savings": max(0, total_avg - total_min),
    }


def parse_chat_intent(message: str, fallback_budget: int = 35000) -> dict:
    """Extract budget, usage, color, and brand preferences from Traditional Chinese prompt."""
    text = message.lower()

    # Budget parsing: e.g. "4萬5", "4.5萬", "35000", "35k", "兩萬五"
    budget = fallback_budget
    m_wan_half = re.search(r"(\d+)\s*[萬w]\s*(\d)?", text)
    m_wan_dec = re.search(r"(\d+(?:\.\d+)?)\s*[萬w]", text)
    m_num = re.search(r"(?:預算|大概|大約|抓|上限|台幣|nt\$?)\s*[:：]?\s*(\d{4,6})", text)
    m_k = re.search(r"(\d{2,3})\s*k\b", text)
    m_plain = re.search(r"\b([1-9]\d{4,5})\b", text)

    if "兩萬五" in text or "2萬5" in text:
        budget = 25000
    elif "三萬五" in text or "3萬5" in text:
        budget = 35000
    elif "四萬五" in text or "4萬5" in text:
        budget = 45000
    elif "五萬五" in text or "5萬5" in text:
        budget = 55000
    elif "六萬五" in text or "6萬5" in text:
        budget = 65000
    elif m_wan_dec and "." in m_wan_dec.group(1):
        budget = int(float(m_wan_dec.group(1)) * 10000)
    elif m_wan_half:
        w = int(m_wan_half.group(1)) * 10000
        if m_wan_half.group(2):
            w += int(m_wan_half.group(2)) * 1000
        budget = w
    elif m_k:
        budget = int(m_k.group(1)) * 1000
    elif m_num:
        budget = int(m_num.group(1))
    elif m_plain:
        budget = int(m_plain.group(1))

    budget = max(14000, min(160000, budget))

    # Usage parsing
    usage = "gaming_2k"
    if any(k in text for k in ["文書", "辦公", "excel", "追劇", "上網", "長輩", "作業"]):
        usage = "office"
    elif any(k in text for k in ["ai", "模型", "llm", "算圖", "stable diffusion", "訓練", "開發", "深度學習"]):
        usage = "ai"
    elif any(k in text for k in ["剪輯", "4k", "premiere", "blender", "3d", "繪圖", "設計", "autocad", "創作"]):
        usage = "creator"
    elif any(k in text for k in ["1080", "lol", "特戰", "apex", "入門遊戲", "平價遊戲"]):
        usage = "gaming_1080"
    elif any(k in text for k in ["2k", "黑神話", "3a", "光追", "魔物", "電競", "fps", "遊戲"]):
        usage = "gaming_2k"
    elif budget <= 20000:
        usage = "office"
    elif budget <= 30000:
        usage = "gaming_1080"

    color = "any"
    if any(k in text for k in ["白", "white", "海景"]):
        color = "white"
    elif any(k in text for k in ["黑", "靜音", "低調"]):
        color = "black"

    cpu_brand = "any"
    if "amd" in text or "ryzen" in text:
        cpu_brand = "AMD"
    elif "intel" in text or "i5" in text or "i7" in text:
        cpu_brand = "Intel"

    gpu_brand = "any"
    if "nvidia" in text or "nv" in text or "rtx" in text or "輝達" in text:
        gpu_brand = "NVIDIA"
    elif "a卡" in text or "radeon" in text or "rx" in text:
        gpu_brand = "AMD"

    return {
        "budget": budget,
        "usage": usage,
        "color": color,
        "cpu_brand": cpu_brand,
        "gpu_brand": gpu_brand,
    }


def _score_part(part: dict, usage: str, color: str) -> float:
    key = {
        "office": "score_office",
        "gaming_1080": "score_gaming",
        "gaming_2k": "score_gaming",
        "creator": "score_creator",
        "ai": "score_ai",
    }.get(usage, "score_gaming")
    base = float(part.get(key, 50))
    if color != "any" and part.get("color") == color:
        base += 6.0
    return base


def recommend_build(
    con: Connection,
    budget: int = 35000,
    usage: str = "gaming_2k",
    color: str = "any",
    cpu_brand: str = "any",
    gpu_brand: str = "any",
) -> dict:
    """Select the highest-scoring compatible PC build within budget."""
    budget = max(14000, min(160000, int(budget)))
    catalog = load_catalog(con)
    by_cat: dict[str, list[dict]] = {c: [] for c in CATEGORIES}
    for p in catalog:
        by_cat[p["category"]].append(p)

    # Filter brand preferences if strict options exist
    cpus = [p for p in by_cat["CPU"] if cpu_brand == "any" or p["brand"].lower() == cpu_brand.lower()] or by_cat["CPU"]
    gpus = [p for p in by_cat["GPU"] if gpu_brand == "any" or p["brand"].lower() == gpu_brand.lower() or p["id"] == "gpu-igpu"] or by_cat["GPU"]

    if usage == "office":
        gpus = [p for p in gpus if p["id"] == "gpu-igpu"] + [p for p in gpus if p["id"] == "gpu-rtx4060"]
        cpus = [p for p in cpus if p["id"] != "cpu-r5-7500f"] or cpus
    else:
        gpus = [p for p in gpus if p["id"] != "gpu-igpu"] or gpus

    # Build compatible combinations using a pruned search (catalog is compact so search is < 5ms)
    best_combo: dict[str, dict] | None = None
    best_score = -1.0
    best_over_budget: dict[str, dict] | None = None
    best_over_price = 10**9

    mbs = by_cat["MB"]
    rams = by_cat["RAM"]
    ssds = by_cat["SSD"]
    psus = by_cat["PSU"]
    cases = by_cat["CASE"]
    coolers = by_cat["COOLER"]

    # Budget weighting per usage so we don't overspend on GPU for office or under-spend for gaming
    weights = {
        "office": {"CPU": 1.3, "MB": 1.0, "RAM": 1.2, "GPU": 0.4, "SSD": 1.3, "COOLER": 0.6, "PSU": 0.7, "CASE": 0.9},
        "gaming_1080": {"CPU": 1.1, "MB": 0.8, "RAM": 1.0, "GPU": 1.8, "SSD": 1.0, "COOLER": 0.7, "PSU": 0.8, "CASE": 0.8},
        "gaming_2k": {"CPU": 1.1, "MB": 0.8, "RAM": 1.0, "GPU": 2.2, "SSD": 1.0, "COOLER": 0.8, "PSU": 0.9, "CASE": 0.8},
        "creator": {"CPU": 1.8, "MB": 1.0, "RAM": 1.6, "GPU": 1.7, "SSD": 1.5, "COOLER": 1.0, "PSU": 0.9, "CASE": 0.8},
        "ai": {"CPU": 1.2, "MB": 0.9, "RAM": 1.7, "GPU": 2.5, "SSD": 1.3, "COOLER": 0.9, "PSU": 1.0, "CASE": 0.7},
    }.get(usage, {"CPU": 1.1, "MB": 0.8, "RAM": 1.0, "GPU": 1.8, "SSD": 1.0, "COOLER": 0.7, "PSU": 0.8, "CASE": 0.8})

    for cpu in cpus:
        if usage == "office" and cpu["id"] == "cpu-r5-7500f":
            continue
        compat_mbs = [m for m in mbs if m["socket"] == cpu["socket"]]
        for mb in compat_mbs:
            compat_rams = [r for r in rams if r["ram_type"] == mb["ram_type"]]
            # Prefer matching case form factor & color
            compat_cases = [c for c in cases if not (mb["form_factor"] == "ATX" and c["form_factor"] == "M-ATX")]
            if color != "any":
                colored_cases = [c for c in compat_cases if c["color"] == color]
                if colored_cases:
                    compat_cases = colored_cases
            # Pick appropriate cooler for CPU TDP
            if cpu["tdp_watts"] >= 120:
                c_opts = [c for c in coolers if c["id"] in ("cool-pa120w", "cool-aio360")]
            elif cpu["id"] in ("cpu-r5-5600", "cpu-i5-12400") and usage == "office":
                c_opts = [c for c in coolers if c["id"] in ("cool-stock", "cool-ag400")]
            else:
                c_opts = [c for c in coolers if c["id"] in ("cool-ag400", "cool-pa120w")]
            cooler = max(c_opts, key=lambda x: _score_part(x, usage, color)) if c_opts else coolers[0]
            case = max(compat_cases, key=lambda x: _score_part(x, usage, color)) if compat_cases else cases[0]

            for ram in compat_rams:
                for gpu in gpus:
                    est_w = cpu["tdp_watts"] + gpu["tdp_watts"] + mb["tdp_watts"] + ram["tdp_watts"] + cooler["tdp_watts"] + 55
                    min_psu_w = max(450, int(((est_w * 1.4) + 49) // 50) * 50)
                    valid_psus = [p for p in psus if p["wattage"] >= min_psu_w]
                    if not valid_psus:
                        continue
                    psu = min(valid_psus, key=lambda x: x["min_price"])
                    for ssd in ssds:
                        combo = {
                            "CPU": cpu,
                            "COOLER": cooler,
                            "MB": mb,
                            "RAM": ram,
                            "GPU": gpu,
                            "SSD": ssd,
                            "PSU": psu,
                            "CASE": case,
                        }
                        total = sum(p["min_price"] for p in combo.values())
                        if total < best_over_price:
                            best_over_price = total
                            best_over_budget = combo
                        if total <= budget:
                            score = sum(_score_part(combo[c], usage, color) * weights[c] for c in CATEGORIES)
                            # Slightly reward utilizing budget effectively without wasting money
                            utilization = total / budget if budget > 0 else 0
                            score += utilization * 12.0
                            if score > best_score:
                                best_score = score
                                best_combo = combo

    chosen = best_combo or best_over_budget
    note = ""
    if not best_combo:
        note = f"目前預算 NT$ {budget:,} 低於篩選條件的最低完整配置（約 NT$ {best_over_price:,}），已自動推薦最接近的入門方案。"

    compat = check_compatibility(chosen)
    usage_labels = {
        "office": "文書辦公／穩定省電",
        "gaming_1080": "1080p 主流遊戲",
        "gaming_2k": "2K／4K 電競與 3A 大作",
        "creator": "影音剪輯／3D 設計創作",
        "ai": "地端 AI／開發運算",
    }
    return {
        "intent": {
            "budget": budget,
            "usage": usage,
            "usage_label": usage_labels.get(usage, usage),
            "color": color,
            "cpu_brand": cpu_brand,
            "gpu_brand": gpu_brand,
        },
        "selection": {c: chosen[c]["id"] for c in CATEGORIES},
        "parts": chosen,
        "compatibility": compat,
        "note": note,
        "summary_text": _build_reasoning(chosen, compat, usage_labels.get(usage, usage), budget, color),
    }


def _build_reasoning(chosen: dict[str, dict], compat: dict, usage_label: str, budget: int, color: str) -> str:
    color_txt = "（已優先挑選白化美型配件）" if color == "white" else "（沉穩黑色低調風格）" if color == "black" else ""
    gpu = chosen["GPU"]
    gpu_line = "採用處理器內顯，安靜省電且維修成本低。" if gpu["id"] == "gpu-igpu" else f"顯卡搭配 **{gpu['name']}**，能充分應對{usage_label}需求。"
    return (
        f"根據你的預算 **NT$ {budget:,}** 與需求「**{usage_label}**」{color_txt}，為你配出以下相容方案：\n"
        f"• 核心組合：**{chosen['CPU']['name']}** ＋ **{chosen['MB']['name']}** ＋ **{chosen['RAM']['name']}**\n"
        f"• 顯示效能：{gpu_line}\n"
        f"• 供電與穩定：預估整機功耗約 **{compat['estimated_watts']}W**，搭配 **{chosen['PSU']['wattage']}W** 電源供應器保留足夠餘裕。\n"
        f"• 通路比價：目前示範最低總價 **NT$ {compat['total_min_price']:,}**（較平均價省下約 **NT$ {compat['savings']:,}**）。\n"
        f"你可以直接點選右側下拉選單微調任何零件，確認無誤後即可送出配機單，由門市人員與 AI 助理為你接洽確認交期。"
    )


def chat_recommend(con: Connection, message: str, current_budget: int = 35000) -> dict:
    intent = parse_chat_intent(message, fallback_budget=current_budget)
    rec = recommend_build(
        con,
        budget=intent["budget"],
        usage=intent["usage"],
        color=intent["color"],
        cpu_brand=intent["cpu_brand"],
        gpu_brand=intent["gpu_brand"],
    )

    llm_prompt = (
        f"客戶需求：「{message}」\n"
        f"系統已從資料庫選出相容配置：\n"
        + "\n".join(f"- {CATEGORY_LABELS[c]}：{rec['parts'][c]['name']}（最低價 NT$ {rec['parts'][c]['min_price']:,}）" for c in CATEGORIES)
        + f"\n預估總價：NT$ {rec['compatibility']['total_min_price']:,}，預估功耗：{rec['compatibility']['estimated_watts']}W。"
        + "\n請用親切專業的繁體中文（150字以內）向客戶說明為什麼這套配置適合他，並提醒價格為示範參考價、送出單據後會有專人覆核最新報價與交期。"
    )
    llm_reply = _call_llm(
        "你是永暘電腦的資深 AI 配機顧問，說話親切、不堆砌術語、誠實說明限制，只推薦給定配置中存在的零件。",
        llm_prompt,
    )
    rec["reply"] = llm_reply or rec["summary_text"]
    rec["ai_mode"] = ai_status()["label"] if llm_reply else "內建智慧配機規則引擎"
    return rec


def generate_staff_followup(order: dict, tone: str = "warm", site_config: dict | None = None) -> dict:
    """Draft an AI Assistant follow-up message for a staff-assigned customer order."""
    build = json.loads(order["build_json"]) if isinstance(order.get("build_json"), str) else order.get("build_json", {})
    items = build.get("items", [])
    company = (site_config or {}).get("company_name", "永暘電腦")
    delivery_txt = "到店自取" if order.get("delivery_method") == "pickup" else "宅配到府"
    items_text = "\n".join(f"- {it['category']}：{it['name']}（NT$ {it['price']:,}）" for it in items)

    tone_desc = {
        "warm": "親切自然、有耐心且像熟識的在地電腦店顧問",
        "technical": "專業工程師口吻，精簡重點說明供電餘裕、散熱與相容性",
        "concise": "簡潔條列、方便客戶在 LINE 上快速回覆確認",
    }.get(tone, "親切自然")

    prompt = (
        f"訂單編號：{order['order_no']}\n"
        f"客戶姓名：{order['customer_name']}\n"
        f"聯絡管道：{order['contact_method']} ({order['contact_value']})\n"
        f"預算：NT$ {order['budget']:,}，用途：{order['usage_tag']}\n"
        f"取貨方式：{delivery_txt}\n"
        f"客戶備註：{order.get('customer_notes') or '無'}\n"
        f"總金額：NT$ {order['total_price']:,}\n"
        f"配置清單：\n{items_text}\n\n"
        f"請以「{tone_desc}」語氣，撰寫一則給客戶的接洽確認訊息（繁體中文），包含：\n"
        "1. 問候與感謝送出配機單\n"
        "2. 確認配置與總金額（註明最終以當日現貨報價為準）\n"
        "3. 詢問是否需要安裝作業系統／舊資料轉移或調整外觀\n"
        "4. 告知確認後會提供專屬付款連結或轉帳資訊，安排備貨裝機。"
    )
    llm_draft = _call_llm(f"你是{company}的 AI 客服助理，協助門市人員與客戶確認客製電腦訂單。", prompt)

    if llm_draft:
        return {"body": llm_draft, "mode": ai_status()["label"]}

    # Smart deterministic fallback template
    if tone == "concise":
        draft = (
            f"【{company} 配機確認通知】\n"
            f"您好 {order['customer_name']}！已收到您的配機單 {order['order_no']}。\n"
            f"用途：{order['usage_tag']}｜方式：{delivery_txt}\n"
            f"預估總價：NT$ {order['total_price']:,}（以當日現貨報價為準）\n"
            f"請問以下三點是否OK？\n"
            f"1. 配置與機殼外觀需微調嗎？\n"
            f"2. 是否需要加購系統安裝／舊機資料轉移？\n"
            f"3. 確認後立即為您提供專屬付款連結並保留庫存，謝謝！"
        )
    elif tone == "technical":
        est_w = build.get("estimated_watts", "—")
        rec_p = build.get("recommended_psu", "—")
        draft = (
            f"{order['customer_name']} 您好，這裡是{company}技術助理，已幫您初審配機單 {order['order_no']}：\n\n"
            f"{items_text}\n\n"
            f"• 整機估算功耗約 {est_w}W，建議電源門檻 {rec_p}W，目前硬體腳位與記憶體世代均已確認相容。\n"
            f"• 預估合計 NT$ {order['total_price']:,}（{delivery_txt}）。\n"
            f"若無需更動規格或加裝系統／資料轉移服務，回覆「確認無誤」後我們將鎖定當日通路報價並寄送付款方式給您。"
        )
    else:
        draft = (
            f"{order['customer_name']} 您好！感謝選擇{company}，我是門市安排的 AI 接洽助理 😊\n"
            f"已經收到您的客製配機單（{order['order_no']}），預計用途為「{order['usage_tag']}」，"
            f"預估總金額為 NT$ {order['total_price']:,}（{delivery_txt}；實際金額將以覆核當日最新現貨報價為準）。\n\n"
            f"在為您保留料件前，想先跟您確認幾個小細節：\n"
            f"1. 備註中提到的需求「{order.get('customer_notes') or '無特殊備註'}」我們已記下，請問機殼外觀或容量還有想微調的地方嗎？\n"
            f"2. 新機是否需要協助安裝作業系統，或轉移舊電腦的資料？\n\n"
            f"確認完成後，我們就會為您開立專屬付款連結（支援線上付款或銀行轉帳），並立即安排裝機與完整燒機測試！"
        )
    return {"body": draft, "mode": "內建智慧客服模板（未設定 LLM API Key）"}
