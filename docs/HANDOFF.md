# AI 接手交接文件（HANDOFF）

> 最後更新：2026-12-27  
> Repository：`https://github.com/MarginalpersonQQ/Computer-Information-and-Management-System`  
> 主分支：`main`  
> 基準 commit：`c3d5006`（`feat: add web-platform, read-only repair bridge, and architecture docs`）

本文件專為下一個接手的 AI 或開發者整理目前進度、安全邊界與待辦事項，可直接從這裡繼續開發，無需重新盤點整個倉庫。

---

## 1. 目前已完成項目

### A. 倉庫分層架構（零停機相容）
為了確保既有運作於 `192.168.50.123` 的 `~/yongyang/server.py` 在 `git pull` 後**不會中斷**，根目錄原有檔案維持不動，新增功能獨立分層：

- **① 根目錄（既有內部維修管理系統，運行中）**：`server.py`、`vault.py`、`photos.py`、`static/`、`tests/`、`yongyang*.service/timer`（預設 `127.0.0.1:8080`）。
- **② `bridge/cims_public_bridge.py`（新增：唯讀查詢橋接層）**：預設 `127.0.0.1:8081`。以 SQLite 唯讀模式 (`mode=ro`) 讀取 `data/repair.sqlite3`，驗證 `REPAIR_API_TOKEN` + 客戶「設備編號 + 電話後四碼」，僅回傳去識別化欄位。
- **③ `web-platform/`（新增：對外整合網站平台）**：預設 `127.0.0.1:8090`，純 Python 3.10+ 標準函式庫 + SQLite + 原生 HTML/CSS/JS，視覺沿用永暘電腦原本的森林綠 `#164c43` × 暖灰白 `#f5f6f2`。
  - `server.py`：HTTP API、安全標頭 / CSP、Session Cookie、scrypt 雜湊、CSRF、登入限流、付款確認頁 `/pay/<payment_code>`。
  - `db.py`：平台獨立 SQLite（`parts`、`part_quotes`、`price_history`、`price_sync_runs`、`orders`、`order_messages`、`repair_snapshot_*`、`users`、`sessions`、`settings`）。
  - `pc_advisor.py`：硬體相容性與功耗檢查、條件推薦、自然語言對話配機（支援 `GEMINI_API_KEY` / `AI_API_KEY` + 內建規則 fallback）、工作人員 AI 接洽草稿生成（`warm` / `technical` / `concise`）。
  - `price_sync.py`：每日通路比價同步腳本（支援 `PRICE_FEED_URL` 正式來源，未設定時為示範波動模擬，並記錄波動警報）。
  - `repair_bridge.py`：呼叫 `bridge/cims_public_bridge.py`（`REPAIR_API_URL`）或讀取去識別化示範快照。
  - `static/`：`index.html`（首頁導覽）、`repair.html`/`repair.js`（客戶維修查詢）、`builder.html`/`builder.js`（AI 對話與條件配機 + 通路比價 + 7 日 SVG 走勢）、`staff.html`/`staff.js`（工作人員訂單、AI 接洽、付款連結、比價監控、網站設定）、`style.css`、`app.js`。
  - `deploy/`：`yongyang-bridge.service`、`yongyang-web.service`、`yongyang-price-sync.service`、`yongyang-price-sync.timer`、`cloudflared-config.example.yml`。
  - `tests/test_platform.py`：單元與端對端測試（涵蓋隱私遮罩、bridge 唯讀 schema 測試、相容性檢查、AI 對話配機、價格同步、下單 → 登入 → CSRF → AI 接洽 → 付款連結）。
- **文件**：
  - `README.md`：已更新為三層系統總覽。
  - `docs/ARCHITECTURE.md`：完整 Mermaid 架構圖、Cloudflare Tunnel 公網網址費用評估與 Ubuntu 部署步驟。
  - `docs/AI_SYSTEM_GUIDE.md`：既有內部維修系統維護手冊（保留未動）。

### B. 已驗證測試結果
- `python -m unittest discover -s web-platform/tests -p "test_*.py" -v`：**5/5 OK**
- `node tests/test_work_status.cjs`：**PASS**
- 所有 JS（`static/app.js`、`web-platform/static/*.js`）`node --check`：**PASS**
- 全站 12 條路由與靜態資源實測皆回傳 `200 OK`。

---

## 2. 現行環境與已知狀態

| 項目 | 狀態 |
| --- | --- |
| 內部維修伺服器 | `ssh fangterry@192.168.50.123`（WireGuard 開啟後可達，但目前**未設定免密碼 SSH 金鑰**，回傳 `Permission denied (publickey,password)`） |
| 維修查詢資料源 | 尚未接通正式 `REPAIR_API_URL`，預設顯示示範快照（`YY-26-A8F1C2 / 1234` 等） |
| AI 配機／客服模型 | 尚未設定 `GEMINI_API_KEY` 或 `AI_API_KEY`，預設使用內建確定性規則引擎與模板 |
| 每日通路價格 | 尚未設定 `PRICE_FEED_URL`，預設使用示範台灣市場參考價與模擬波動 |
| 金流串接 | `/pay/<code>` 為示範確認頁與銀行轉帳資訊，尚未串接正式綠界 ECPay／藍新 NewebPay SDK |
| 公網網址方案 | 已確認推薦 **Cloudflare Tunnel（免費）+ Cloudflare Zero Trust Access（免費 50 人）+ 自訂網域（`.com` 約 NT$320–500/年；`.tw` 約 NT$500–800/年）** |

---

## 3. 待辦事項（依建議優先順序）

1. **在 `192.168.50.123` 正式部署 `bridge/` 與 `web-platform/`**
   - `cd ~/yongyang && git pull`
   - 建立 `~/.config/yongyang-secrets.env`（`chmod 600`），填入高強度 `REPAIR_API_TOKEN`（與選填 `GEMINI_API_KEY`）
   - 執行 `python3 web-platform/server.py --init-admin` 建立後台管理員
   - 檢查並安裝 `web-platform/deploy/yongyang-{bridge,web,price-sync}.service` 與 `yongyang-price-sync.timer`
   - 實測用真實設備編號 + 電話後四碼查詢，確認 `bridge` 回傳無敏感資訊洩漏
   - 注意：原本的 `repairs.notes` 只有開頭標記 `[公開]` 的文字會對客戶顯示，可依店內需求確認是否調整規則

2. **設定公網網址（Cloudflare Tunnel + Access）**
   - 購買／綁定網域至 Cloudflare DNS
   - 於 `192.168.50.123` 安裝 `cloudflared`，依 `web-platform/deploy/cloudflared-config.example.yml` 啟動 Tunnel
   - `www.yourdomain.com` → `http://127.0.0.1:8090`
   - `erp.yourdomain.com` → `http://127.0.0.1:8080`（**務必在 Cloudflare Zero Trust 開啟 Access 驗證**，不要裸露公網）
   - 同步更新 `yongyang-web.service` 的 `BASE_URL=https://www.yourdomain.com`（啟用 `https://` 後 Cookie 會自動加上 `Secure`）

3. **串接正式生成式 AI（可選 Gemini 或 OpenAI 相容 API）**
   - 在 `~/.config/yongyang-secrets.env` 加入 `GEMINI_API_KEY`（及選填 `GEMINI_MODEL`，預設 `gemini-2.5-flash`）
   - 或加入 `AI_API_KEY`、`AI_BASE_URL`、`AI_MODEL`
   - 實測 `/builder` 對話配機與 `/staff`「產生草稿」的品質與回應時間

4. **串接真實每日通路價格來源**
   - 目前 `price_sync.py` 已預留 `PRICE_FEED_URL` / `PRICE_FEED_TOKEN` JSON Feed 接口
   - 需實作合法／授權的通路報價抓取或定期匯入工具（格式：`[{"part_id","retailer","price","in_stock","source_url"}]`）
   - 在 `/staff` 新增零組件目錄 CRUD 介面（新增／停用型號、對應通路 SKU）

5. **正式金流與客戶通知串接**
   - 依公司申辦狀況選擇綠界 ECPay 或藍新 NewebPay，實作簽章產生與伺服器端 Webhook 驗簽回調（確認付款後自動更新 `orders.payment_status='paid'`）
   - 若要讓 AI 助理真的自動發送 LINE，需申請 LINE Messaging API Official Account 並實作 Webhook + 人工審核開關（避免未經確認就誤報價）

6. **視覺與體驗細修**
   - 填寫正式門市電話、地址、LINE ID、營業時間、銀行帳號（可直接從 `/staff`「系統與串接設定」修改）
   - 使用真實瀏覽器檢視手機版與桌機版排版（首頁、`/repair`、`/builder`、`/staff`）
   - 若未來要重構將根目錄內部系統移入 `repair-system/`，**必須先同步更新線上主機的 `yongyang.service` 與 `yongyang-backup.service` 路徑**，否則會導致原服務啟動失敗

---

## 4. 不可違反的安全與維護原則

1. **絕對不要提交** `data/`、`backups/`、`*.sqlite*`、`*.key`、`.env*`、SSH／WireGuard 金鑰、真實客戶個資或 API Key 到 GitHub。
2. **`bridge/cims_public_bridge.py` 必須維持唯讀 (`mode=ro`)**，絕不讀取或回傳 `device_secrets`、`audit`、`users`、`sessions`、客戶地址、LINE ID、AnyDesk。
3. **不要破壞既有內部維修系統路徑**（`~/yongyang/server.py` 與 `devices.id` QR Code 網址）。
4. **公網部署時內部維修 ERP（`8080`）不可直接裸露**，必須維持 WireGuard 或 Cloudflare Access 雙重驗證。
5. **所有對外後台寫入操作**必須維持 Session Cookie + `X-CSRF-Token` + 後端重新計價驗證（絕不信任前端送來的金額）。

---

## 5. 快速驗證指令

```sh
# 測試新對外網站平台 + Bridge
python3 -m unittest discover -s web-platform/tests -p 'test_*.py' -v

# 測試既有內部維修系統
python3 -m unittest discover -s tests -p 'test_*.py' -v
node tests/test_work_status.cjs

# JS 語法檢查
node --check static/app.js
node --check web-platform/static/app.js
node --check web-platform/static/repair.js
node --check web-platform/static/builder.js
node --check web-platform/static/staff.js
```
