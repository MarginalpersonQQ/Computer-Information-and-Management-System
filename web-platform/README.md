# 永暘電腦整合網站平台

延伸自既有內部維修系統 [Computer-Information-and-Management-System](https://github.com/MarginalpersonQQ/Computer-Information-and-Management-System)，沿用相同的 Python 3.10+、SQLite、原生 HTML/CSS/JavaScript 架構與「森林綠 × 暖灰白」品牌視覺。

## 功能模組

1. **品牌導覽首頁（`/`）**：公司介紹、服務項目、透明維修流程、快速查詢入口、常見方案案例與門市資訊。
2. **客戶維修進度查詢（`/repair`）**：客戶輸入 `設備編號`（如 `YY-26-A8F1C2`）＋ `電話後四碼`，安全查詢去識別化後的裝置資訊、目前進度與歷史維修時間軸。
3. **AI 智慧配機網站（`/builder`）**：
   - 支援「條件快速配機」與「自然語言對話配機」。
   - 即時硬體相容性檢查（CPU/主機板腳位、記憶體世代、機殼尺寸、內顯防呆、電源瓦數餘裕）。
   - 通路比價表與 7 日價格趨勢迷你圖。
   - 客戶送出配機單後由後端重新計價並建立訂單。
4. **工作人員後台（`/staff`）**：
   - 訂單狀態管理（待接洽 → AI 接洽中 → 已確認配置 → 待付款 → 已付款備貨 → 裝機測試中 → 已完成）。
   - 一鍵「指派 AI 助理接洽」：依語氣（親切／技術／精簡）產出回覆草稿並保存溝通紀錄。
   - 付款連結產生（`/pay/<付款代碼>`）與收款核對（預留綠界 ECPay／藍新 NewebPay／銀行轉帳架構）。
   - 每日 AI 通路價格同步紀錄、價格波動提醒與手動觸發更新。
   - 管理員網站公開資訊設定。

## 本機啟動

```powershell
# 1. 建立管理員帳號（無預設密碼）
python server.py --init-admin

# 2. 啟動網站伺服器
python server.py --port 8090
```

開啟 `http://127.0.0.1:8090`：
- 品牌首頁：`http://127.0.0.1:8090/`
- 維修查詢：`http://127.0.0.1:8090/repair`
- AI 配機：`http://127.0.0.1:8090/builder`
- 門市後台：`http://127.0.0.1:8090/staff`

### 示範維修查詢帳號

| 設備編號 | 電話後四碼 | 狀態展示 |
| --- | --- | --- |
| `YY-26-A8F1C2` | `1234` | 維修中（含歷史已結案） |
| `YY-26-B4D7E9` | `5678` | 已完成待送回 |
| `YY-26-C9E2A4` | `9012` | 待取件 |

## 串接既有內部維修系統（安全架構）

原本的 `Computer-Information-and-Management-System` 部署於內網 / WireGuard，**請不要直接對外開放原系統**。

本專案提供 [../bridge/cims_public_bridge.py](../bridge/cims_public_bridge.py)，以 **SQLite 唯讀模式 (`mode=ro`)** 獨立提供 `/api/public/repair-lookup`，強制驗證：
- 伺服器對伺服器 `REPAIR_API_TOKEN`
- 客戶 `設備編號` + `電話後四碼`
- 絕不讀取 `device_secrets`（加密密碼）、`audit`、`users`、`sessions`；並遮罩姓名與序號。
- 原維修備註只有以 `[公開]` 開頭的內容才會顯示給客戶。

```sh
# 內網維修主機執行唯讀 Bridge
DATA_DIR=~/yongyang/data REPAIR_API_TOKEN="高強度隨機字串" HOST=127.0.0.1 PORT=8081 python ../bridge/cims_public_bridge.py

# 本網站平台設定環境變數即可切換至正式資料
REPAIR_API_URL="http://內網或WireGuardIP:8081" REPAIR_API_TOKEN="相同的隨機字串" python server.py
```

## 環境變數（全為選填，未設定時使用內建示範／規則模式）

| 變數 | 用途 |
| --- | --- |
| `HOST` / `PORT` / `BASE_URL` | 監聽位址與對外網址（`https://` 時自動啟用 Cookie `Secure`） |
| `DATA_DIR` | SQLite 資料夾位置（預設 `./data`） |
| `REPAIR_API_URL` / `REPAIR_API_TOKEN` | 串接正式 `cims_public_bridge.py` |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | 啟用 Gemini 生成式 AI 配機顧問與接洽助理 |
| `AI_API_KEY` / `AI_BASE_URL` / `AI_MODEL` | 或啟用任一 OpenAI 相容 LLM API |
| `PRICE_FEED_URL` / `PRICE_FEED_TOKEN` | 串接正式通路比價 JSON Feed / 爬蟲服務 |

## 每日價格同步排程

```sh
# 手動執行一次
python price_sync.py --run
```

部署於 Ubuntu 時可搭配 `systemd` timer 或 `cron` 每日執行一次（例如 07:00）。

## 測試

```sh
python -m unittest discover -s tests -p 'test_*.py'
```
