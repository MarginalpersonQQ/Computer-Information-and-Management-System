/* Staff Order, AI Assistant & Price Sync Console */
(() => {
  const { esc, money, api, toast, formatDate } = window.YY;

  const state = {
    me: null,
    data: null,
    filterStatus: "all",
  };

  function authHeaders() {
    return state.me?.csrf ? { "X-CSRF-Token": state.me.csrf } : {};
  }

  function showLogin() {
    document.getElementById("login-view").hidden = false;
    document.getElementById("staff-view").hidden = true;
  }

  function showWorkspace() {
    document.getElementById("login-view").hidden = true;
    document.getElementById("staff-view").hidden = false;
  }

  const PAY_LABELS = {
    unpaid: "未付款",
    pending: "待付款確認",
    paid: "已付款",
    refunded: "已退款",
  };

  async function loadStaffState() {
    try {
      const data = await api("/api/staff/state");
      state.data = data;
      state.me = data.me;
      document.getElementById("me-name").textContent = data.me.name;
      document.getElementById("me-role").textContent =
        `${data.me.username} · ${data.me.role === "admin" ? "管理員" : data.me.role === "staff" ? "門市人員" : "唯讀"}`;
      showWorkspace();
      renderOrders();
      renderSync();
      renderSettings();
    } catch (err) {
      if (err.status === 401) showLogin();
      else toast(err.message);
    }
  }

  function renderOrders() {
    const { stats, orders, statuses, status_labels } = state.data;
    document.getElementById("kpi-row").innerHTML = `
      <div class="stat-card"><small>總配機訂單</small><b>${stats.total_orders}</b></div>
      <div class="stat-card"><small>待接洽</small><b>${stats.pending}</b></div>
      <div class="stat-card"><small>AI 接洽中 / 待付款</small><b>${stats.ai_contacting + stats.awaiting_payment}</b></div>
      <div class="stat-card"><small>已收款營收</small><b>${money(stats.paid_revenue)}</b></div>
    `;

    const filterSel = document.getElementById("status-filter");
    if (!filterSel.options.length) {
      filterSel.innerHTML =
        `<option value="all">全部狀態</option>` +
        statuses.map((s) => `<option value="${esc(s)}">${esc(status_labels[s])}</option>`).join("");
    }
    filterSel.value = state.filterStatus;

    const filtered = state.filterStatus === "all"
      ? orders
      : orders.filter((o) => o.status === state.filterStatus);

    const tbody = document.getElementById("orders-tbody");
    if (!filtered.length) {
      tbody.innerHTML = `<tr><td colspan="8" class="muted" style="text-align:center;padding:28px">目前沒有符合條件的訂單。</td></tr>`;
      return;
    }

    tbody.innerHTML = filtered.map((o) => `
      <tr>
        <td><strong>${esc(o.order_no)}</strong><div class="small muted">${formatDate(o.created_at)}</div></td>
        <td><strong>${esc(o.customer_name)}</strong><div class="small muted">${esc(o.contact_method)}：${esc(o.contact_value)}</div></td>
        <td>${esc(o.usage_tag)}<div class="small muted">預算 ${money(o.budget)}</div></td>
        <td><strong>${money(o.total_price)}</strong></td>
        <td><span class="badge ${esc(o.status)}">${esc(o.status_label)}</span></td>
        <td><span class="badge ${o.payment_status === "paid" ? "paid" : o.payment_status === "pending" ? "awaiting_payment" : ""}">${esc(PAY_LABELS[o.payment_status] || o.payment_status)}</span></td>
        <td>${o.ai_assistant_enabled ? '<span class="badge ai_contacting">已指派</span>' : '<span class="muted small">未指派</span>'}</td>
        <td><button type="button" class="secondary small" data-open-order="${esc(o.id)}">處理訂單</button></td>
      </tr>
    `).join("");

    tbody.querySelectorAll("[data-open-order]").forEach((btn) => {
      btn.addEventListener("click", () => openOrderDetail(btn.dataset.openOrder));
    });
  }

  async function openOrderDetail(oid) {
    const dialog = document.getElementById("order-detail-dialog");
    const box = document.getElementById("order-detail-content");
    try {
      const { order } = await api(`/api/staff/order-detail?id=${encodeURIComponent(oid)}`);
      const { statuses, status_labels } = state.data;

      const itemsHtml = (order.build?.items || []).map((it) => `
        <tr><td>${esc(it.category)}</td><td>${esc(it.name)}</td><td class="small muted">${esc(it.retailer || "")}</td><td style="text-align:right">${money(it.price)}</td></tr>
      `).join("");

      const statusOpts = statuses.map((s) =>
        `<option value="${esc(s)}" ${s === order.status ? "selected" : ""}>${esc(status_labels[s])}</option>`
      ).join("");

      const msgsHtml = (order.messages || []).map((m) => `
        <div class="msg-item ${esc(m.sender)}">
          <div class="row spread small muted" style="margin-bottom:4px">
            <strong>${m.sender === "ai_assistant" ? "🤖 AI 助理" : m.sender === "customer" ? "👤 客戶" : m.sender === "system" ? "⚙ 系統紀錄" : "人員"}（${esc(m.channel)}）</strong>
            <span>${formatDate(m.created_at)}</span>
          </div>
          <div>${esc(m.body)}</div>
        </div>
      `).join("") || `<p class="muted small">尚無訊息紀錄。</p>`;

      box.innerHTML = `
        <div class="row spread" style="margin-bottom:16px">
          <div>
            <span class="eyebrow">Order Detail</span>
            <h2 style="margin:0">${esc(order.order_no)} — ${esc(order.customer_name)}</h2>
            <p class="small muted" style="margin:4px 0 0">${esc(order.contact_method)}：${esc(order.contact_value)} · ${order.delivery_method === "pickup" ? "到店自取" : "宅配到府"}</p>
          </div>
          <button type="button" class="quiet small" id="close-detail-btn">關閉</button>
        </div>

        <div class="card flat" style="padding:14px 16px;margin-bottom:16px">
          <div class="table-wrap">
            <table class="data-table" style="font-size:13px">
              <thead><tr><th>類別</th><th>零件</th><th>參考通路</th><th style="text-align:right">金額</th></tr></thead>
              <tbody>${itemsHtml}</tbody>
              <tfoot><tr><th colspan="3" style="text-align:right">合計（功耗約 ${order.build?.estimated_watts || "—"}W）</th><th style="text-align:right;color:var(--green)">${money(order.total_price)}</th></tr></tfoot>
            </table>
          </div>
          ${order.customer_notes ? `<div class="notice small" style="margin-top:10px">客戶備註：${esc(order.customer_notes)}</div>` : ""}
        </div>

        <div class="grid-2" style="gap:16px;margin-bottom:16px">
          <!-- Status & Payment -->
          <div class="card flat" style="padding:16px">
            <h3 style="margin-bottom:10px">1. 訂單狀態與付款管理</h3>
            <form id="update-order-form" style="display:grid;gap:10px">
              <label>訂單狀態 <select name="status">${statusOpts}</select></label>
              <label>付款狀態
                <select name="payment_status">
                  <option value="unpaid" ${order.payment_status === "unpaid" ? "selected" : ""}>未付款</option>
                  <option value="pending" ${order.payment_status === "pending" ? "selected" : ""}>待付款確認</option>
                  <option value="paid" ${order.payment_status === "paid" ? "selected" : ""}>已付款</option>
                  <option value="refunded" ${order.payment_status === "refunded" ? "selected" : ""}>已退款</option>
                </select>
              </label>
              <label>轉帳後五碼 / 金流核對碼 <input name="payment_ref" value="${esc(order.payment_ref || "")}" placeholder="例：12345"></label>
              <button type="submit" class="small">儲存狀態更新</button>
            </form>

            <div style="margin-top:14px;padding-top:12px;border-top:1px solid var(--line)">
              <div class="small" style="font-weight:600;margin-bottom:6px">建立專屬付款連結</div>
              <div class="row" style="gap:8px">
                <select id="pay-method-select" style="flex:1;min-height:38px">
                  <option value="ecpay">綠界 ECPay（示範）</option>
                  <option value="newebpay">藍新 NewebPay（示範）</option>
                  <option value="bank">銀行轉帳匯款</option>
                </select>
                <button type="button" class="secondary small" id="create-pay-btn">產生連結</button>
              </div>
              ${order.payment_code ? `<p class="small muted" style="margin:8px 0 0">目前連結：<a href="/pay/${esc(order.payment_code)}" target="_blank">/pay/${esc(order.payment_code)}</a></p>` : ""}
            </div>
          </div>

          <!-- AI Assistant Follow-up -->
          <div class="card flat" style="padding:16px">
            <h3 style="margin-bottom:10px">2. 指派 AI 助理接洽</h3>
            <div class="row" style="gap:8px;margin-bottom:10px">
              <select id="ai-tone-select" style="flex:1;min-height:38px">
                <option value="warm">親切顧問語氣</option>
                <option value="technical">技術工程師語氣</option>
                <option value="concise">精簡 LINE 確認語氣</option>
              </select>
              <button type="button" class="secondary small" id="ai-draft-btn">✨ 產生草稿</button>
            </div>
            <textarea id="ai-message-box" placeholder="點「產生草稿」讓 AI 根據此訂單內容與備註自動撰寫接洽訊息，編輯確認後再送出紀錄。" style="min-height:140px"></textarea>
            <div class="row spread" style="margin-top:8px">
              <span class="small muted" id="ai-draft-mode"></span>
              <button type="button" class="small" id="ai-assign-btn">指派並紀錄發送</button>
            </div>
          </div>
        </div>

        <h3 style="margin-bottom:10px">接洽與系統紀錄</h3>
        <div class="msg-list">${msgsHtml}</div>
      `;

      document.getElementById("close-detail-btn").addEventListener("click", () => dialog.close());

      document.getElementById("update-order-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        try {
          await api("/api/staff/order/update", {
            method: "POST",
            headers: authHeaders(),
            body: {
              id: order.id,
              status: fd.get("status"),
              payment_status: fd.get("payment_status"),
              payment_ref: fd.get("payment_ref"),
            },
          });
          toast("已更新訂單與付款狀態！");
          await loadStaffState();
          openOrderDetail(order.id);
        } catch (err) {
          toast(err.message);
        }
      });

      document.getElementById("create-pay-btn").addEventListener("click", async () => {
        try {
          const res = await api("/api/staff/order/create-payment-link", {
            method: "POST",
            headers: authHeaders(),
            body: { id: order.id, payment_method: document.getElementById("pay-method-select").value },
          });
          toast("已產生付款連結：" + res.payment_url);
          await loadStaffState();
          openOrderDetail(order.id);
        } catch (err) {
          toast(err.message);
        }
      });

      document.getElementById("ai-draft-btn").addEventListener("click", async () => {
        const btn = document.getElementById("ai-draft-btn");
        btn.disabled = true;
        try {
          const draft = await api("/api/staff/order/ai-draft", {
            method: "POST",
            headers: authHeaders(),
            body: { id: order.id, tone: document.getElementById("ai-tone-select").value },
          });
          document.getElementById("ai-message-box").value = draft.body;
          document.getElementById("ai-draft-mode").textContent = draft.mode;
        } catch (err) {
          toast(err.message);
        } finally {
          btn.disabled = false;
        }
      });

      document.getElementById("ai-assign-btn").addEventListener("click", async () => {
        const msg = document.getElementById("ai-message-box").value.trim();
        if (!msg) return toast("請先產生或輸入接洽訊息內容");
        try {
          await api("/api/staff/order/ai-assign", {
            method: "POST",
            headers: authHeaders(),
            body: {
              id: order.id,
              tone: document.getElementById("ai-tone-select").value,
              channel: order.contact_method,
              message: msg,
            },
          });
          toast("已指派 AI 助理並寫入接洽紀錄！");
          await loadStaffState();
          openOrderDetail(order.id);
        } catch (err) {
          toast(err.message);
        }
      });

      if (!dialog.open) dialog.showModal();
    } catch (err) {
      toast(err.message);
    }
  }

  function renderSync() {
    const runsBox = document.getElementById("sync-runs-box");
    const runs = state.data.sync_runs || [];
    runsBox.innerHTML = runs.slice(0, 3).map((r) => `
      <div class="card flat" style="padding:18px">
        <div class="row spread" style="margin-bottom:8px">
          <div class="row" style="gap:8px">
            <strong>${formatDate(r.finished_at)}</strong>
            <span class="badge ${r.mode === "live_feed" ? "paid" : "demo"}">${r.mode === "live_feed" ? "正式來源" : "示範模擬"}</span>
          </div>
          <span class="small muted">零件 ${r.parts_checked} 項 · 通路報價 ${r.quotes_updated} 筆</span>
        </div>
        <p class="small" style="margin:0 0 8px">${esc(r.summary)}</p>
        ${(r.alerts || []).length ? `<div class="demo-chips" style="margin-top:6px">
          ${r.alerts.map((a) => `<span class="badge ${a.type === "drop" ? "paid" : "awaiting_payment"}">${esc(a.part)} ${a.pct > 0 ? "+" : ""}${a.pct}%</span>`).join("")}
        </div>` : ""}
      </div>
    `).join("");

    document.getElementById("parts-sync-tbody").innerHTML = (state.data.parts || [])
      .filter((p) => p.min_price > 0)
      .map((p) => `
        <tr>
          <td><strong>${esc(p.category)}</strong></td>
          <td>${esc(p.brand)} ${esc(p.name)}</td>
          <td>${esc(p.best_retailer)}</td>
          <td><strong>${money(p.min_price)}</strong></td>
          <td class="muted">${money(p.avg_price)}</td>
          <td class="small muted">${esc(p.synced_date)}</td>
        </tr>
      `).join("");
  }

  function renderSettings() {
    const { integrations, site_config } = state.data;
    document.getElementById("integrations-grid").innerHTML = `
      <div class="card flat">
        <span class="eyebrow">AI Engine</span>
        <h3>AI 配機與接洽助理</h3>
        <p class="small muted" style="margin:6px 0 0">${esc(integrations.ai.label)}</p>
      </div>
      <div class="card flat">
        <span class="eyebrow">Repair Bridge</span>
        <h3>既有維修系統唯讀串接</h3>
        <p class="small muted" style="margin:6px 0 0">${esc(integrations.repair_bridge.label)}</p>
      </div>
      <div class="card flat">
        <span class="eyebrow">Price Feed</span>
        <h3>每日通路比價來源</h3>
        <p class="small muted" style="margin:6px 0 0">${integrations.price_sync_mode === "live_feed" ? "已設定正式 JSON Feed" : "示範模擬模式（設定 PRICE_FEED_URL 後自動切換）"}</p>
      </div>
      <div class="card flat">
        <span class="eyebrow">Payment</span>
        <h3>金流付款方式</h3>
        <p class="small muted" style="margin:6px 0 0">${esc(integrations.payment_gateway)}</p>
      </div>
    `;

    const form = document.getElementById("site-config-form");
    Object.entries(site_config || {}).forEach(([k, v]) => {
      if (form.elements[k]) form.elements[k].value = v || "";
    });
    const isAdmin = state.me?.role === "admin";
    document.getElementById("save-config-btn").disabled = !isAdmin;
  }

  // Events
  document.getElementById("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = document.getElementById("login-error");
    errEl.hidden = true;
    const fd = new FormData(e.target);
    try {
      await api("/api/auth/login", {
        method: "POST",
        body: { username: fd.get("username"), password: fd.get("password") },
      });
      await loadStaffState();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.hidden = false;
    }
  });

  document.getElementById("logout-btn").addEventListener("click", async () => {
    try {
      await api("/api/auth/logout", { method: "POST", headers: authHeaders(), body: {} });
    } catch (_) {}
    state.me = null;
    showLogin();
  });

  document.getElementById("refresh-staff-btn").addEventListener("click", loadStaffState);
  document.getElementById("status-filter").addEventListener("change", (e) => {
    state.filterStatus = e.target.value;
    renderOrders();
  });

  document.querySelectorAll("[data-staff-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-staff-tab]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const target = btn.dataset.staffTab;
      document.getElementById("tab-orders").hidden = target !== "orders";
      document.getElementById("tab-sync").hidden = target !== "sync";
      document.getElementById("tab-settings").hidden = target !== "settings";
    });
  });

  document.getElementById("run-sync-btn").addEventListener("click", async () => {
    const btn = document.getElementById("run-sync-btn");
    btn.disabled = true;
    try {
      const res = await api("/api/staff/price-sync", { method: "POST", headers: authHeaders(), body: {} });
      toast(res.summary);
      await loadStaffState();
    } catch (err) {
      toast(err.message);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("site-config-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {};
    new FormData(e.target).forEach((v, k) => { payload[k] = v; });
    try {
      await api("/api/staff/site-config", {
        method: "POST",
        headers: authHeaders(),
        body: payload,
      });
      toast("已儲存網站公開設定！");
      await loadStaffState();
    } catch (err) {
      toast(err.message);
    }
  });

  loadStaffState();
})();
