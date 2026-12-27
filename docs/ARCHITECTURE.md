# 永暘電腦系統總架構與公網部署指南

本倉庫整合了**永暘電腦**的三個核心元件，同時維持既有內部維修系統（`~/yongyang/server.py`）路徑不變，確保主機 `git pull` **不會中斷現行服務**。

## 1. 倉庫目錄結構（清楚分層）

```text
Computer-Information-and-Management-System/
├── server.py / vault.py / photos.py   # ① 內部維修管理系統（現正運作於 192.168.50.123:8080）
├── static/  tests/                    #    僅供店內 LAN / WireGuard（或 Cloudflare Access）使用
├── yongyang.service                   #    內部系統 systemd 範本
├── yongyang-backup.{service,timer}    #    內部系統每日備份範本
│
├── bridge/                            # ② 唯讀維修查詢橋接層（127.0.0.1:8081）
│   └── cims_public_bridge.py          #    SQLite mode=ro，絕不讀取 device_secrets / audit
│
├── web-platform/                      # ③ 對外整合網站平台（127.0.0.1:8090）
│   ├── server.py                      #    HTTP API、權限、CSRF、付款確認頁 /pay/<code>
│   ├── db.py                          #    平台獨立 SQLite（零件、報價、訂單、溝通紀錄）
│   ├── pc_advisor.py                  #    相容性檢查、條件/對話配機 AI、客服接洽草稿
│   ├── price_sync.py                  #    每日通路價格同步與波動警報
│   ├── repair_bridge.py               #    呼叫 bridge/ API 或使用示範快照
│   ├── static/                        #    首頁、維修查詢、AI 配機、工作人員後台
│   ├── tests/                         #    自動化單元與端對端測試
│   └── deploy/                        #    systemd 與 Cloudflare Tunnel 範本
│
└── docs/
    ├── ARCHITECTURE.md                # 本文件：總架構圖、公網網址方案與費用
    └── AI_SYSTEM_GUIDE.md             # 內部維修系統維護手冊
```

## 2. 網路與安全架構圖

```mermaid
flowchart LR
    Customer["客戶瀏覽器<br/>(公網 HTTPS)"]
    Staff["員工手機 / 筆電<br/>(WireGuard 或 Cloudflare Access)"]

    CF["Cloudflare Tunnel<br/>(免開路由器 Port、免費 SSL)"]

    subgraph Host["店內 Ubuntu 伺服器 (192.168.50.123)"]
        Web["對外網站平台<br/>web-platform/server.py<br/>127.0.0.1:8090"]
        Bridge["唯讀維修橋接<br/>bridge/cims_public_bridge.py<br/>127.0.0.1:8081"]
        ERP["內部維修管理系統<br/>server.py<br/>127.0.0.1:8080"]
        DB_ERP[("data/repair.sqlite3<br/>(含加密帳密)")]
        DB_WEB[("web-platform/data/<br/>platform.sqlite3")]
    end

    Customer -->|"www.yourdomain.com<br/>(/, /repair, /builder, /pay)"| CF
    CF -->|"outbound tunnel"| Web
    Staff -->|"WireGuard 或<br/>erp.yourdomain.com (Access 驗證)"| ERP
    Web -->|"Bearer Token<br/>設備編號 + 電話後四碼"| Bridge
    Bridge -.->|"SQLite mode=ro<br/>(跳過 secrets/audit)"| DB_ERP
    ERP --> DB_ERP
    Web --> DB_WEB
```

## 3. 公用網址可行性與費用評估

**完全可行，而且不用在路由器開 Port、也不用申請固定 IP！**

最推薦方案：**Cloudflare Tunnel + 自訂網域（+ 選用 Cloudflare Access 保護內部後台）**

| 項目 | 費用 | 說明 |
| --- | --- | --- |
| **Cloudflare Tunnel (`cloudflared`)** | **免費（NT$ 0 / 月）** | 免固定 IP、免開路由器 Port、自動 HTTPS 憑證 |
| **Cloudflare Zero Trust Access** | **免費（最多 50 位使用者）** | 可讓員工用 Email OTP / Google 登入後才連到內部 `erp.yourdomain.com` |
| **自訂網域名稱（`.com`）** | 約 **US$ 10–15 / 年（NT$ 320–500 / 年）** | 建議直接於 Cloudflare Registrar 購買（接近批發原價） |
| **自訂網域名稱（`.com.tw` / `.tw`）** | 約 **NT$ 500–800 / 年** | 若想用台灣網域可於 TWNIC 認可註冊商購買再轉 DNS 至 Cloudflare |

> **小提醒**：
> - 如果不想連網域都花錢，也可以先用免費子網域或 **Tailscale Funnel** 做測試，但正式對外品牌網站強烈建議買一個自己的網域（一年不到 500 元，信任度高且 QR Code 網址可永久保留）。
> - 若要讓**原本的內部維修網站**也用公網網址開啟，請務必在前面掛上 **Cloudflare Zero Trust Access**（雙重驗證），不要直接裸露到公網。

## 4. 在 Ubuntu 伺服器上新增部署步驟

以下假設既有維修系統位於 `~/yongyang`，且使用 `~/yongyang/.venv/bin/python`：

```sh
cd ~/yongyang
git pull

# 1. 建立橋接層與網站的私密環境檔（不會被 Git 提交）
cp /dev/null ~/.config/yongyang-secrets.env
chmod 600 ~/.config/yongyang-secrets.env
# 請在 ~/.config/yongyang-secrets.env 填入：
#   REPAIR_API_TOKEN=（用 python3 -c "import secrets; print(secrets.token_urlsafe(32))" 產生）
#   GEMINI_API_KEY=（選填，啟用生成式 AI）

# 2. 初始化對外網站管理員帳號
python3 web-platform/server.py --init-admin

# 3. 安裝 systemd 使用者服務（先編輯 .service 內的 BASE_URL）
mkdir -p ~/.config/systemd/user
cp web-platform/deploy/yongyang-bridge.service ~/.config/systemd/user/
cp web-platform/deploy/yongyang-web.service ~/.config/systemd/user/
cp web-platform/deploy/yongyang-price-sync.service ~/.config/systemd/user/
cp web-platform/deploy/yongyang-price-sync.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now yongyang-bridge yongyang-web yongyang-price-sync.timer
```

最後依 `web-platform/deploy/cloudflared-config.example.yml` 設定 `cloudflared` 即可正式上線！
