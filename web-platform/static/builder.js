/* AI PC Configurator & Live Price Comparison */
(() => {
  const { esc, money, api, toast, formatDate } = window.YY;

  const state = {
    categories: [],
    categoryLabels: {},
    parts: [],
    byCat: {},
    byId: {},
    selection: {},
    compat: null,
    currentUsageLabel: "2K／4K 電競與 3A 大作",
    currentBudget: 40000,
    expandedCat: new Set(),
  };

  function sparklineSvg(history) {
    if (!history || history.length < 2) return "";
    const vals = history.map((h) => h.min);
    const min = Math.min(...vals);
    const max = Math.max(...vals);
    const span = max - min || 1;
    const w = 78;
    const h = 22;
    const pts = vals.map((v, i) => {
      const x = ((i / (vals.length - 1)) * (w - 4) + 2).toFixed(1);
      const y = (h - 3 - ((v - min) / span) * (h - 6)).toFixed(1);
      return `${x},${y}`;
    }).join(" ");
    const trendUp = vals[vals.length - 1] > vals[0];
    const color = trendUp ? "#a85432" : "#1f6b5a";
    return `<svg class="sparkline" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-label="7日價格走勢"><polyline fill="none" stroke="${color}" stroke-width="1.8" points="${pts}"/></svg>`;
  }

  function appendChat(role, text) {
    const box = document.getElementById("chat-box");
    const div = document.createElement("div");
    div.className = `chat-msg ${role}`;
    // Safely escape and convert **bold** only
    div.innerHTML = esc(text).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
  }

  function renderBuild() {
    const container = document.getElementById("parts-container");
    container.innerHTML = state.categories.map((cat) => {
      const opts = state.byCat[cat] || [];
      const currentId = state.selection[cat];
      const part = state.byId[currentId] || opts[0];
      const expanded = state.expandedCat.has(cat);

      const optionsHtml = opts.map((p) => {
        const priceLabel = p.min_price > 0 ? `${money(p.min_price)}` : "內含 / NT$ 0";
        return `<option value="${esc(p.id)}" ${p.id === part?.id ? "selected" : ""}>${esc(p.brand)} ${esc(p.name)} — ${priceLabel}</option>`;
      }).join("");

      const quotesHtml = (part?.quotes || []).length
        ? `<div class="quote-compare">
            ${part.quotes.map((q) => {
              const isBest = q.price === part.min_price && q.in_stock;
              return `<div class="quote-pill ${isBest ? "best" : ""}">
                <div class="row spread" style="gap:4px">
                  <strong>${esc(q.retailer)}</strong>
                  ${isBest ? `<span style="color:var(--green);font-weight:700">最低</span>` : ""}
                </div>
                <div style="margin-top:3px;font-weight:600">${money(q.price)} ${q.in_stock ? "" : '<span class="muted">(暫缺)</span>'}</div>
              </div>`;
            }).join("")}
          </div>`
        : "";

      return `
        <div class="part-row">
          <div class="part-row-head">
            <div class="part-cat">${esc(state.categoryLabels[cat] || cat)}</div>
            <select data-cat="${esc(cat)}" aria-label="${esc(state.categoryLabels[cat] || cat)}">${optionsHtml}</select>
            <div class="part-price">${part && part.min_price > 0 ? money(part.min_price) : "內含"}</div>
          </div>
          ${part ? `
            <div class="part-meta">
              <span>${esc(part.spec_summary)} · 最低通路：<strong>${esc(part.best_retailer)}</strong></span>
              <span class="row" style="gap:8px">
                ${part.history?.length >= 2 ? `<span>7日走勢 ${sparklineSvg(part.history)}</span>` : ""}
                ${part.quotes?.length > 1 ? `<button type="button" class="quiet small" style="min-height:28px;padding:2px 8px;font-size:12px" data-toggle-quotes="${esc(cat)}">${expanded ? "收合比價 ▲" : "展開通路比價 ▼"}</button>` : ""}
              </span>
            </div>
            ${expanded ? quotesHtml : ""}
          ` : ""}
        </div>
      `;
    }).join("");

    container.querySelectorAll("select[data-cat]").forEach((sel) => {
      sel.addEventListener("change", async () => {
        state.selection[sel.dataset.cat] = sel.value;
        await refreshCompatibility();
        renderBuild();
      });
    });

    container.querySelectorAll("[data-toggle-quotes]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const c = btn.dataset.toggleQuotes;
        if (state.expandedCat.has(c)) state.expandedCat.delete(c);
        else state.expandedCat.add(c);
        renderBuild();
      });
    });

    renderCompat();
  }

  function renderCompat() {
    const c = state.compat;
    if (!c) return;
    const badge = document.getElementById("compat-badge");
    const watt = document.getElementById("watt-badge");
    const alerts = document.getElementById("compat-alerts");

    if (c.ok) {
      badge.className = "badge paid";
      badge.textContent = "✓ 相容性檢查通過";
    } else {
      badge.className = "badge cancelled";
      badge.textContent = `⚠ ${c.errors.length} 項不相容需調整`;
    }
    watt.textContent = `預估整機功耗 ${c.estimated_watts}W`;
    document.getElementById("total-price").textContent = money(c.total_min_price);
    document.getElementById("total-savings").textContent = money(c.savings);
    document.getElementById("psu-advice").textContent = `建議電源瓦數：${c.recommended_psu}W 以上`;
    document.getElementById("open-order-btn").disabled = !c.ok;

    const msgs = [];
    for (const e of c.errors || []) msgs.push(`<div class="notice err">✕ ${esc(e)}</div>`);
    for (const w of c.warnings || []) msgs.push(`<div class="notice warn">⚠ ${esc(w)}</div>`);
    alerts.innerHTML = msgs.join("");
  }

  async function refreshCompatibility() {
    const res = await api("/api/public/check-build", {
      method: "POST",
      body: { selection: state.selection },
    });
    state.compat = res.compatibility;
  }

  function applyRecommendation(rec) {
    state.selection = { ...rec.selection };
    state.compat = rec.compatibility;
    state.currentUsageLabel = rec.intent.usage_label;
    state.currentBudget = rec.intent.budget;
    document.getElementById("build-subtitle").textContent =
      `目前方案：${rec.intent.usage_label} · 目標預算 ${money(rec.intent.budget)}${rec.note ? "（" + rec.note + "）" : ""}`;
    renderBuild();
  }

  // Tab switching
  const tabChat = document.getElementById("tab-chat");
  const tabGuided = document.getElementById("tab-guided");
  const panelChat = document.getElementById("panel-chat");
  const panelGuided = document.getElementById("panel-guided");

  tabChat.addEventListener("click", () => {
    tabChat.classList.add("active");
    tabGuided.classList.remove("active");
    panelChat.hidden = false;
    panelGuided.hidden = true;
  });
  tabGuided.addEventListener("click", () => {
    tabGuided.classList.add("active");
    tabChat.classList.remove("active");
    panelGuided.hidden = false;
    panelChat.hidden = true;
  });

  // Guided controls
  const budgetSlider = document.getElementById("budget-slider");
  const budgetDisplay = document.getElementById("budget-display");
  budgetSlider.addEventListener("input", () => {
    budgetDisplay.textContent = money(budgetSlider.value);
  });

  document.getElementById("guided-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("guided-btn");
    btn.disabled = true;
    try {
      const rec = await api("/api/public/recommend", {
        method: "POST",
        body: {
          budget: Number(budgetSlider.value),
          usage: document.getElementById("usage-select").value,
          cpu_brand: document.getElementById("cpu-brand-select").value,
          gpu_brand: document.getElementById("gpu-brand-select").value,
          color: document.getElementById("color-select").value,
        },
      });
      applyRecommendation(rec);
      toast("已更新推薦配置！");
    } catch (err) {
      toast(err.message);
    } finally {
      btn.disabled = false;
    }
  });

  // AI Chat
  async function sendChat(text) {
    if (!text.trim()) return;
    appendChat("user", text);
    const btn = document.getElementById("chat-send");
    btn.disabled = true;
    try {
      const rec = await api("/api/public/ai-chat", {
        method: "POST",
        body: { message: text, budget: state.currentBudget },
      });
      applyRecommendation(rec);
      appendChat("ai", rec.reply + (rec.note ? `\n\n📌 ${rec.note}` : ""));
      toast("AI 已為你更新右側配置！");
    } catch (err) {
      appendChat("ai", `抱歉，暫時無法處理：${err.message}`);
    } finally {
      btn.disabled = false;
    }
  }

  document.getElementById("chat-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("chat-input");
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    await sendChat(text);
  });

  document.querySelectorAll("[data-prompt]").forEach((btn) => {
    btn.addEventListener("click", () => sendChat(btn.dataset.prompt));
  });

  // Order submission dialog
  const orderDialog = document.getElementById("order-dialog");
  const successDialog = document.getElementById("success-dialog");
  const orderErr = document.getElementById("order-error");

  document.getElementById("open-order-btn").addEventListener("click", () => {
    orderErr.hidden = true;
    const summaryLines = state.categories.map((cat) => {
      const p = state.byId[state.selection[cat]];
      return p ? `${cat}: ${p.name}` : "";
    }).filter(Boolean).join(" / ");
    document.getElementById("order-preview-box").innerHTML =
      `<strong>${esc(state.currentUsageLabel)}</strong> · 預估總價 <strong>${money(state.compat?.total_min_price || 0)}</strong><br>` +
      `<span class="small">${esc(summaryLines)}</span>`;
    orderDialog.showModal();
  });
  document.getElementById("close-order-btn").addEventListener("click", () => orderDialog.close());
  document.getElementById("cancel-order-btn").addEventListener("click", () => orderDialog.close());
  document.getElementById("success-close-btn").addEventListener("click", () => successDialog.close());

  document.getElementById("order-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    orderErr.hidden = true;
    const fd = new FormData(e.target);
    const btn = document.getElementById("submit-order-btn");
    btn.disabled = true;
    try {
      const res = await api("/api/public/orders", {
        method: "POST",
        body: {
          customer_name: fd.get("customer_name"),
          contact_method: fd.get("contact_method"),
          contact_value: fd.get("contact_value"),
          delivery_method: fd.get("delivery_method"),
          customer_notes: fd.get("customer_notes"),
          budget: state.currentBudget,
          usage_tag: state.currentUsageLabel,
          selection: state.selection,
        },
      });
      orderDialog.close();
      e.target.reset();
      document.getElementById("success-summary").textContent =
        `訂單編號：${res.order_no}，預估金額：${money(res.total_price)}。`;
      document.getElementById("success-meta").innerHTML =
        `門市工作人員已收到您的配機單，將立即覆核當日現貨報價，並可安排 AI 助理透過您留下的聯絡方式接洽確認。<br>` +
        `專屬付款資訊頁：<code>${esc(res.payment_url)}</code>`;
      document.getElementById("success-pay-link").href = res.payment_url;
      successDialog.showModal();
    } catch (err) {
      orderErr.textContent = err.message;
      orderErr.hidden = false;
    } finally {
      btn.disabled = false;
    }
  });

  // Boot
  async function init() {
    try {
      const data = await api("/api/public/parts");
      state.categories = data.categories;
      state.categoryLabels = data.category_labels;
      state.parts = data.parts;
      state.byCat = {};
      state.byId = {};
      for (const c of state.categories) state.byCat[c] = [];
      for (const p of state.parts) {
        state.byCat[p.category].push(p);
        state.byId[p.id] = p;
      }
      if (data.last_sync) {
        document.getElementById("last-sync-label").textContent = `最新更新：${formatDate(data.last_sync.finished_at)}`;
        if (data.last_sync.mode === "live_feed") {
          const b = document.getElementById("price-mode-badge");
          b.className = "badge paid";
          b.textContent = "正式通路即時比價";
        }
      }
      if (data.ai) {
        document.getElementById("ai-mode-hint").textContent = `AI 顧問引擎：${data.ai.label}`;
      }

      // Check URL params (?budget=...&usage=...)
      const qs = new URLSearchParams(location.search);
      const initBudget = Number(qs.get("budget")) || 40000;
      const initUsage = qs.get("usage") || "gaming_2k";
      budgetSlider.value = Math.min(120000, Math.max(15000, initBudget));
      budgetDisplay.textContent = money(budgetSlider.value);
      document.getElementById("usage-select").value = initUsage;

      const rec = await api("/api/public/recommend", {
        method: "POST",
        body: { budget: initBudget, usage: initUsage },
      });
      applyRecommendation(rec);

      appendChat(
        "ai",
        "嗨！我是永暘電腦 AI 配機顧問 😊\n你可以直接跟我說預算、平常玩什麼遊戲或用哪些軟體（甚至想要的顏色或安靜程度），我會立刻幫你配出相容且比過價的組合！"
      );
    } catch (err) {
      toast("載入零組件資料失敗：" + err.message);
    }
  }

  init();
})();
