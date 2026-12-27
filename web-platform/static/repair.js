/* Customer repair lookup portal */
(() => {
  const { esc, money, api } = window.YY;
  const STATUS_ORDER = ["待檢測", "維修中", "待取件", "已完成待送回", "已結案"];

  const form = document.getElementById("lookup-form");
  const codeInput = document.getElementById("code-input");
  const last4Input = document.getElementById("last4-input");
  const errBox = document.getElementById("lookup-error");
  const resultBox = document.getElementById("lookup-result");

  function renderResult(data) {
    const dev = data.device;
    const statusIdx = STATUS_ORDER.indexOf(data.current_status);
    const sourceBadge = data.source === "live_bridge"
      ? `<span class="badge paid">正式維修系統即時同步</span>`
      : `<span class="badge demo">示範快照資料</span>`;

    const stepperHtml = STATUS_ORDER.map((st, idx) => {
      let cls = "progress-step";
      if (data.current_status === "無待修案件") cls += " done";
      else if (idx < statusIdx) cls += " done";
      else if (idx === statusIdx) cls += " current";
      return `<div class="${cls}">${esc(st)}</div>`;
    }).join("");

    const specs = [
      ["處理器 CPU", dev.cpu],
      ["記憶體 RAM", dev.ram],
      ["儲存空間", dev.storage],
      ["顯示卡 GPU", dev.gpu],
      ["作業系統", dev.os],
      ["機身序號（已遮罩）", dev.serial_masked],
    ].filter(([, v]) => v);

    const historyHtml = data.repairs.length
      ? data.repairs.map((r) => `
          <div class="timeline-item">
            <div class="row spread">
              <div class="row" style="gap:8px">
                <strong>${esc(r.date)}</strong>
                <span class="badge ${esc(r.status)}">${esc(r.status)}</span>
                <span class="badge ${r.paid ? "paid" : "pending"}">${r.paid ? "已收款" : "待收款"}</span>
              </div>
              <strong style="color:var(--green)">${money(r.amount)}</strong>
            </div>
            <p style="margin:8px 0 6px">${esc(r.problem)}</p>
            <div class="tag-list">${(r.items || []).map((i) => `<span>${esc(i)}</span>`).join("")}</div>
            ${r.public_note ? `<div class="notice small" style="margin-top:8px">工程師說明：${esc(r.public_note)}</div>` : ""}
          </div>
        `).join("")
      : `<p class="muted">目前尚無維修紀錄。</p>`;

    resultBox.innerHTML = `
      <div class="card">
        <div class="row spread" style="margin-bottom:14px">
          <div>
            <div class="row" style="gap:8px;margin-bottom:4px">
              <code>${esc(dev.code)}</code>
              ${sourceBadge}
            </div>
            <h2 style="margin:0">${esc(dev.name)} <span class="muted small" style="font-weight:400">(${esc(dev.type)})</span></h2>
            <p class="muted small" style="margin:4px 0 0">登記客戶：${esc(dev.customer_masked)}</p>
          </div>
          <div style="text-align:right">
            <div class="small muted">目前狀態</div>
            <span class="badge ${esc(data.current_status)}" style="font-size:14px;padding:6px 14px;margin-top:4px">
              ${esc(data.current_status)}${data.open_count > 1 ? `（未結案 ${data.open_count} 件）` : ""}
            </span>
          </div>
        </div>

        <div class="progress-track">${stepperHtml}</div>

        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-top:20px;padding-top:18px;border-top:1px solid var(--line)">
          ${specs.map(([k, v]) => `<div><div class="small muted">${esc(k)}</div><div style="font-weight:500">${esc(v)}</div></div>`).join("")}
        </div>
      </div>

      <div class="card" style="margin-top:18px">
        <h3 style="margin-bottom:16px">維修與保養時間軸</h3>
        <div class="timeline">${historyHtml}</div>
      </div>
    `;
    resultBox.hidden = false;
  }

  async function doLookup(code, last4) {
    errBox.hidden = true;
    resultBox.hidden = true;
    const btn = document.getElementById("lookup-btn");
    btn.disabled = true;
    try {
      const data = await api("/api/public/repair-lookup", {
        method: "POST",
        body: { code: code.trim().toUpperCase(), phone_last4: last4.trim() },
      });
      renderResult(data);
    } catch (err) {
      errBox.textContent = err.message;
      errBox.hidden = false;
    } finally {
      btn.disabled = false;
    }
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    doLookup(codeInput.value, last4Input.value);
  });

  document.querySelectorAll("[data-demo-code]").forEach((btn) => {
    btn.addEventListener("click", () => {
      codeInput.value = btn.dataset.demoCode;
      last4Input.value = btn.dataset.demoLast4;
      doLookup(codeInput.value, last4Input.value);
    });
  });

  // Load bridge mode status note
  api("/api/public/site-info").then((info) => {
    const note = document.getElementById("bridge-mode-note");
    if (note && info.repair_bridge) note.textContent = "目前連線狀態：" + info.repair_bridge.label;
  }).catch(() => {});

  // Auto-query when redirected from landing page with ?code=&last4=
  const params = new URLSearchParams(location.search);
  const qCode = params.get("code");
  const qLast4 = params.get("last4");
  if (qCode && qLast4) {
    codeInput.value = qCode;
    last4Input.value = qLast4;
    doLookup(qCode, qLast4);
  }
})();
