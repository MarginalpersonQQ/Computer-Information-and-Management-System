# 永暘電腦維修管理系統維護指南

本系統供店內人員從手機或電腦管理客戶、設備與歷次維修。接手時先分清三個識別對象：客戶是設備的持有人，設備是 QR 貼紙的長期識別對象，每次送修則建立一筆維修紀錄。同一台電腦可以同時有多筆未結案紀錄。

程式基準為 [main 的 dc889b5](https://github.com/MarginalpersonQQ/Computer-Information-and-Management-System/tree/dc889b5431a99a6f23cdc6393180b3c410882290)。本文路徑從倉庫根目錄算起。安裝步驟見 [README](../README.md)。

## 1. 伺服器、網路與執行環境

| 項目 | 已知設定與依據 |
| --- | --- |
| 主機需求 | 倉庫提供 Ubuntu 安裝說明與 systemd 使用者服務範本。正式主機的硬體與實際套件版號由部署者查核。 |
| 使用者連線 | README 描述店內與遠端使用情境。遠端連線方式參閱 README 的部署章節；本指南只記錄應用層設定。 |
| Web 服務 | 一個 Python 程序執行標準函式庫的 `ThreadingHTTPServer`，同時供應靜態頁面與同源 API。SQLite 是此程序開啟的本機檔案。 |
| 軟體依賴 | Python 3.10 以上。`requirements.txt` 指定 `qrcode==8.2`、`cryptography>=41,<51`、`Pillow>=10.2,<13`。前端直接載入 HTML、CSS 與 JavaScript。Node.js 用於執行前端測試。 |
| 程式位置與帳戶 | systemd **使用者服務範本**假設程式在 `~/yongyang`，直譯器在 `~/yongyang/.venv/bin/python`。實際服務帳戶、工作目錄與覆寫值以該帳戶的 `systemctl --user cat yongyang.service` 為準。 |

| 設定 | 如何影響系統 |
| --- | --- |
| `HOST`、`PORT` | 控制 Python 綁定的位址與 TCP 埠，預設及服務範本都是 `127.0.0.1:8080`。這個位址只能從同一台主機連入。LAN／VPN 部署需配置可達的入口；變更前先確認既有監聽與轉送方式。 |
| `BASE_URL` | QR 寫入的網址前綴。systemd 範本明確覆寫成 `http://127.0.0.1:8080`。部署時應填入手機在 LAN／VPN 可達的穩定網址。已印貼紙保存的是當時的完整網址。 |
| `DATA_DIR` | 預設為 `server.py` 旁的 `data/`。Web、備份及還原操作必須指向同一份正式資料。自訂路徑時也要設定獨立執行的備份服務。 |

程式從程序環境讀取上述變數，啟動時不會自動載入 `.env`。已部署的服務可用 `systemctl --user status yongyang` 核對運作狀態。

## 2. 一筆維修如何從畫面寫入資料庫

1. 瀏覽器開啟 `/` 或掃描 `/device/<設備 id>`。兩個路徑都由 `server.py` 回傳 `static/index.html`。前端從 URL 取出設備 id，登入後可直接開啟該台設備。
2. `static/app.js` 的 `refresh()` 呼叫 `GET /api/state`。伺服器檢查 session，回傳目前人員、可用操作所需的資料及 CSRF token。未登入時前端顯示登入表單。
3. 人員在設備頁開啟 `repairForm()`，由 `api()` 送出 `POST /api/repair`，請求包含 JSON、session cookie 與 `X-CSRF-Token`。
4. `server.py` 的 `Handler.dispatch()` 核對身分、權限與欄位，透過 `db()` 寫入 SQLite。畫面重新取得 state 後，`repairHistory()` 和 `currentWork()` 算出設備總表的進度。
5. 總表只計算狀態非「已結案」的紀錄，按維修日期、建立時間由新到舊取第一筆。沒有未結案紀錄顯示「無待修案件」。「已完成待送回」仍算未結案。

## 3. 程式碼與資料夾索引

| 路徑 | 職責／修改入口 |
| --- | --- |
| [server.py](../server.py) | 程序入口、CLI、資料表初始化與舊庫升級、身分檢查、API 路由、QR、匯出與備份。從 `initialize()` 找 schema，從 `Handler.dispatch()` 找端點。 |
| [static/index.html](../static/index.html)、[static/style.css](../static/style.css) | 頁面外殼與樣式。動態表單及列表的 HTML 由 JavaScript 產生。 |
| [static/app.js](../static/app.js) | `api()/refresh()/render()` 管請求與畫面，`customerForm()/deviceForm()/repairForm()` 管資料輸入，`detail()/printLabel()` 管設備頁與標籤。 |
| [photos.py](../photos.py) | `process()` 驗證 JPEG、PNG、WebP，處理 EXIF 方向並去除中繼資料。輸出兩個 JPEG，長邊分別最多 1600 與 320 像素。 |
| [vault.py](../vault.py) | `initialize_key()/validate()/save()/load()` 負責設備帳密的金鑰、欄位驗證及 Fernet 加解密。 |
| [tests/test_system.py](../tests/test_system.py)、[tests/test_work_status.cjs](../tests/test_work_status.cjs) | Python 測試涵蓋整體流程、舊庫、照片、分類及客戶刪除。Node.js 測試涵蓋總表的維修狀態。 |
| [yongyang.service](../yongyang.service)、[yongyang-backup.service](../yongyang-backup.service)、[yongyang-backup.timer](../yongyang-backup.timer) | 分別定義常駐服務、單次備份與每日排程。修改倉庫內的範本後，已安裝的 unit 仍須另行更新。 |
| [requirements.txt](../requirements.txt)、[qrcode-LICENSE](../qrcode-LICENSE) | Python 相依套件與 QR 套件授權資料。 |
| [Archetecture Diagram.drawio](../Archetecture%20Diagram.drawio) | 專案概念圖，也畫有品牌網站、AI 配機等規劃。判斷現行功能時，請核對 API、畫面與測試。 |
| `data/`、`backups/` | 執行期產物，含客戶資料與金鑰。`data/` 是預設資料位置，`backups/` 是備份服務範本的輸出位置。 |

## 4. 資料模型與 API 邊界

| 資料表 | 關係與讀寫規則 |
| --- | --- |
| `customers → devices → repairs` | 一對多再一對多。以 `devices.customer_id`、`repairs.device_id` 連接。維修紀錄保留當次項目文字、狀態、金額、收款及填單者。設備另有 `motherboard`（主機板字串）與 `extra_specs`（JSON 陣列，每項含 `label`／`value`；最多 30 項）。舊庫在 `initialize()` 時無損補欄，未傳這兩欄的舊版 API 請求保留原值；state 與匯出回傳結構化陣列。 |
| `settings` | `categories` 儲存可選的維修大項與細項。調整分類選單時保留歷史維修紀錄的名稱。 |
| `device_photos` | 一台設備可有多張照片，上限 10 張。圖片與縮圖存為 BLOB，`/api/state` 僅回傳照片中繼資料，`GET /api/photo?id=…&thumb=1` 才讀取縮圖。 |
| `device_secrets` | 每台設備至多一筆加密資料，含 Windows 密碼與自訂帳密。管理員與維修人員透過 `POST /api/device/secrets` 讀取，不應將明文加入 state、匯出或日誌。 |
| `users`、`sessions`、`attempts`、`audit` | 分別保存人員與 scrypt 密碼雜湊、登入工作階段、登入失敗計數，以及操作紀錄。設備帳密需要可還原，人員登入密碼只需驗證，兩者儲存流程不同。 |

| 工作 | 找哪個端點／規則 |
| --- | --- |
| 登入與身分 | `POST /api/login` 建立 12 小時 session，`GET /api/state` 取得目前人員資料，`POST /api/logout` 登出。登入後的 POST 檢查 CSRF。 |
| 日常作業 | `POST /api/customer`、`/api/device`、`/api/repair`、`/api/photo/upload`。角色為 `admin`、`tech`、`viewer`；唯讀人員可看一般資料及照片，設備帳密與日常寫入限 admin／tech。 |
| QR 與設備網址 | `GET /api/qr?id=<devices.id>` 產生 SVG，內容為 `BASE_URL/device/<devices.id>`。QR 使用資料列 id，請保留既有 id 以維持貼紙有效。 |
| 管理作業 | 管理員透過 `/api/user`、`/api/categories` 管理人員與選單，亦可封存、還原、刪除及使用 `GET /api/export`。權限判斷須在伺服器端執行。 |
| 刪除客戶 | 先呼叫 `/api/customer/delete-preview` 取得相依資料數量及 snapshot，再向 `/api/customer/delete` 送出確認名稱、確認值與快照。資料有變動須重新預覽。刪除範圍含已封存設備；單獨刪除設備則限無維修紀錄者。 |

## 5. 開發、測試與資料復原

本機開發請在獨立 checkout 的根目錄執行。以下以 Ubuntu shell 為例，使用新的測試資料目錄，首次初始化會要求輸入管理員帳密。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export DATA_DIR="$(mktemp -d)" HOST=127.0.0.1 PORT=8080 BASE_URL=http://127.0.0.1:8080
.venv/bin/python server.py --init-admin
.venv/bin/python server.py
```

| 修改情境 | 應同步核對 |
| --- | --- |
| 新增設備或客戶欄位 | `initialize()` 的舊庫升級、對應 POST 的驗證與寫入、state／export 的可見欄位、前端表單，以及 `test_existing_database`。 |
| 新增維修狀態 | 後端 `STATUSES`、前端 `statuses`、`currentWork()` 的未結案定義，以及總表與歷史紀錄測試。 |
| 調整照片或設備帳密 | 除上傳／儲存流程，另核對唯讀角色、state、匯出和完整備份的資料範圍。 |

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_*.py'
node tests/test_work_status.cjs
node --check static/app.js
```

**備份與還原。** `server.py --backup <新路徑>.sqlite3` 使用 SQLite 備份 API，並產生同名的 `.key`。每次備份應確認兩個檔案皆已產生；資料庫含照片與加密帳密，配對金鑰用於解密。timer 範本於伺服器當地時間每日 03:00 執行，啟用 `Persistent=true`，舊備份需自行管理。一般 JSON 匯出只適合交換一般業務資料。

還原正式資料時先停止服務、另存現況，再將同一組備份放回實際 `DATA_DIR` 下的 `repair.sqlite3` 與 `credentials.key`，確認服務帳戶可讀寫、金鑰權限為 `600`，再啟動並驗證設備、照片與帳密。維護文件及測試一律使用虛構資料；正式資料庫、金鑰、備份與 VPN 憑證應留在受控環境。
