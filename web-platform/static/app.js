/* Shared helpers for 永暘電腦整合網站平台 */
window.YY = (() => {
  let toastTimer = null;

  function esc(v) {
    return String(v ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function money(n) {
    return "NT$ " + Number(n || 0).toLocaleString("zh-TW");
  }

  function toast(msg) {
    let el = document.getElementById("toast");
    if (!el) {
      el = document.createElement("div");
      el.id = "toast";
      document.body.appendChild(el);
    }
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 3400);
  }

  async function api(url, opts = {}) {
    const headers = { ...(opts.headers || {}) };
    let body = opts.body;
    if (body && typeof body === "object") {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(body);
    }
    const resp = await fetch(url, { ...opts, headers, body, credentials: "same-origin" });
    let data = {};
    try { data = await resp.json(); } catch (_) {}
    if (!resp.ok) {
      const err = new Error(data.error || `請求失敗 (${resp.status})`);
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  function formatDate(iso) {
    if (!iso) return "";
    return String(iso).slice(0, 16).replace("T", " ");
  }

  async function hydrateSiteInfo() {
    try {
      const info = await api("/api/public/site-info");
      const s = info.site || {};
      document.querySelectorAll("[data-site]").forEach((el) => {
        const key = el.getAttribute("data-site");
        if (s[key]) el.textContent = s[key];
      });
      const syncEl = document.getElementById("footer-sync-status");
      if (syncEl && info.price_sync) {
        syncEl.textContent = `最新比價更新：${formatDate(info.price_sync.finished_at)}`;
      }
      return info;
    } catch (_) {
      return null;
    }
  }

  return { esc, money, toast, api, formatDate, hydrateSiteInfo };
})();

document.addEventListener("DOMContentLoaded", () => {
  const path = location.pathname;
  document.querySelectorAll(".site-nav a").forEach((a) => {
    const href = a.getAttribute("href");
    if ((href === "/" && (path === "/" || path === "/index.html")) || (href !== "/" && path.startsWith(href))) {
      a.classList.add("active");
    }
  });
  if (document.querySelector("[data-site]")) {
    window.YY.hydrateSiteInfo();
  }
});
