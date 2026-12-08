/* MigraAudit local web console — no external assets, no network dependency. */
(() => {
  "use strict";

  const view = document.getElementById("view");
  const crumb = document.getElementById("crumb");
  const versionLabel = document.getElementById("version-label");
  const runningChip = document.getElementById("running-chip");
  const offlineChip = document.getElementById("offline-chip");
  const btnNew = document.getElementById("btn-new");
  const btnRefresh = document.getElementById("btn-refresh");

  const state = {
    meta: null,
    jobs: [],
    runs: [],
    dashboard: null,
    editor: null,
    detect: null,
    scanConnections: {},
    filters: { job: "", status: "" },
    routeToken: 0,
    pollTimer: null,
  };

  const CONNECTOR_LABELS = {
    sqlite: "SQLite", mysql: "MySQL", postgres: "PostgreSQL", opengauss: "openGauss",
    oracle: "Oracle", mssql: "SQL Server", dameng: "达梦 DM", mongodb: "MongoDB",
  };
  const PORT_HINTS = {
    sqlite: "", mongodb: "27017", mysql: "3306", postgres: "5432", opengauss: "5432",
    oracle: "1521", mssql: "1433", dameng: "5236",
  };
  const NETWORK_TYPES = new Set(["mysql", "postgres", "opengauss", "oracle", "mssql", "dameng", "mongodb"]);
  const SCHEMA_TYPES = new Set(["postgres", "opengauss", "oracle", "mssql", "dameng"]);

  const STATUS = {
    passed: ["通过", "ok"], warned: ["有警告", "warn"], failed: ["未通过", "fail"],
    error: ["执行失败", "error"], running: ["运行中", "running"], interrupted: ["已中断", "skip"],
    pass: ["通过", "ok"], warn: ["警告", "warn"], fail: ["失败", "fail"],
    skip: ["跳过", "skip"],
  };
  const SEVERITY = { critical: "严重", major: "重要", minor: "次要", info: "提示" };

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[ch]));
  }
  function fmtInt(value) {
    if (value === null || value === undefined || value === "") return "—";
    const n = Number(value);
    return Number.isFinite(n) ? n.toLocaleString("zh-CN") : esc(value);
  }
  function fmtDuration(ms) {
    const n = Number(ms || 0);
    if (!Number.isFinite(n) || n <= 0) return "0ms";
    if (n < 1000) return `${Math.round(n)}ms`;
    if (n < 60000) return `${(n / 1000).toFixed(1)}s`;
    return `${Math.floor(n / 60000)}m ${Math.round((n % 60000) / 1000)}s`;
  }
  function fmtTime(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return esc(value);
    return date.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  }
  function fmtDelta(value) {
    const n = Number(value || 0);
    return `${n > 0 ? "+" : ""}${n.toLocaleString("zh-CN")}`;
  }
  function statusBadge(status, text) {
    const item = STATUS[status] || [text || status || "未知", ""];
    return `<span class="badge ${item[1]}"><i></i>${esc(text || item[0])}</span>`;
  }
  function severityText(value) { return SEVERITY[value] || value || ""; }
  function typeLabel(type) { return CONNECTOR_LABELS[type] || type || "未配置"; }
  function connLabel(conn) {
    if (!conn) return "未配置";
    if (conn.type === "sqlite") return (conn.path || "SQLite 文件").split("/").pop();
    if (conn.type === "mongodb") return `MongoDB / ${conn.database || "?"}`;
    if (conn.type === "oracle") return `${conn.host || "localhost"}:${conn.port || 1521}/${conn.database || ""}`;
    return `${conn.host || "localhost"}:${conn.port || PORT_HINTS[conn.type] || ""}/${conn.database || conn.schema || ""}`;
  }
  function titleFor(viewName) {
    return ({ dashboard: "工作台 / 概览", jobs: "工作台 / 审计任务", runs: "工作台 / 运行历史", schedules: "工作台 / 计划任务", help: "资源 / 帮助" })[viewName] || "MigraAudit";
  }

  async function api(path, options = {}, allowTokenPrompt = true) {
    const init = { method: options.method || "GET", headers: {} };
    try {
      const token = sessionStorage.getItem("migaudit_api_token");
      if (token) init.headers["X-API-Token"] = token;
    } catch (_) { /* sessionStorage may be unavailable */ }
    if (options.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.body);
    }
    const response = await fetch(path, init);
    let data = null;
    try { data = await response.json(); } catch (_) { data = null; }
    if (response.status === 401 && allowTokenPrompt && typeof window.prompt === "function") {
      const token = window.prompt("该服务需要 API Token / API token required:", "");
      if (token) {
        try { sessionStorage.setItem("migaudit_api_token", token.trim()); } catch (_) {}
        return api(path, options, false);
      }
    }
    if (!response.ok) {
      const error = new Error((data && (data.error || data.message)) || `请求失败 HTTP ${response.status}`);
      error.traceId = data && data.trace_id;
      error.errorCode = data && data.error_code;
      error.timestamp = data && data.timestamp;
      throw error;
    }
    return data;
  }

  function toast(message, bad = false) {
    const root = document.getElementById("toast-root");
    const node = document.createElement("div");
    node.className = "toast" + (bad ? " bad" : "");
    node.textContent = window.MigraI18n ? window.MigraI18n.translate(message) : message;
    root.appendChild(node);
    window.setTimeout(() => node.remove(), 3600);
  }

  function setCrumb(text) { crumb.textContent = text; }
  function setNav(name) {
    $$("[data-nav]").forEach((button) => button.classList.toggle("active", button.dataset.nav === name));
  }
  function showRunning(show) { runningChip.hidden = !show; }
  function updateOnline() {
    offlineChip.hidden = navigator.onLine;
  }
  window.addEventListener("online", updateOnline);
  window.addEventListener("offline", updateOnline);

  function closeModal() {
    const root = document.getElementById("modal-root");
    root.innerHTML = "";
  }
  function openModal({ title, body, footer = "", drawer = false, wide = false }) {
    const root = document.getElementById("modal-root");
    root.innerHTML = `<div class="${drawer ? "drawer-mask" : "modal-mask"}" data-close-mask>
      <div class="${drawer ? "drawer" : "modal"}" ${wide ? 'style="width:min(1180px,100%)"' : ""} role="dialog" aria-modal="true">
        <div class="${drawer ? "drawer-head" : "modal-head"}"><h2>${esc(title)}</h2><button class="btn small ghost" data-close-modal>关闭</button></div>
        <div class="${drawer ? "drawer-body" : "modal-body"}">${body}</div>
        ${footer ? `<div class="${drawer ? "drawer-foot" : "modal-foot"}">${footer}</div>` : ""}
      </div>
    </div>`;
    $("[data-close-modal]", root).onclick = closeModal;
    $("[data-close-mask]", root).addEventListener("click", (event) => {
      if (event.target === event.currentTarget) closeModal();
    });
    return root.firstElementChild;
  }
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeModal(); });

  function confirmAction(title, message, okText = "确认") {
    return new Promise((resolve) => {
      openModal({
        title,
        body: `<p class="page-sub">${esc(message)}</p>`,
        footer: `<button class="btn" data-cancel>取消</button><button class="btn danger" data-ok>${esc(okText)}</button>`,
      });
      $("[data-cancel]").onclick = () => { closeModal(); resolve(false); };
      $("[data-ok]").onclick = () => { closeModal(); resolve(true); };
    });
  }

  function renderError(error) {
    view.innerHTML = `<div class="card card-pad error-box">加载失败：${esc(error.message || error)}</div>`;
    toast(error.message || String(error), true);
  }

  function go(hash) { location.hash = hash; }

  // ================================================================ 路由
  async function route() {
    const token = ++state.routeToken;
    if (state.pollTimer) { clearTimeout(state.pollTimer); state.pollTimer = null; }
    const raw = location.hash.replace(/^#/, "") || "/dashboard";
    const parts = raw.split("/").filter(Boolean);
    try {
      if (parts[0] === "jobs" && parts[1] === "new") {
        setNav("jobs"); setCrumb("工作台 / 审计任务 / 新建"); await renderEditor(null); return;
      }
      if (parts[0] === "jobs" && parts[2] === "edit") {
        setNav("jobs"); setCrumb("工作台 / 审计任务 / 编辑"); await renderEditor(parts[1]); return;
      }
      if (parts[0] === "runs" && parts[1]) {
        setNav("runs"); setCrumb("运行历史 / 运行详情"); await renderRunDetail(parts[1], token); return;
      }
      if (parts[0] === "jobs") { setNav("jobs"); setCrumb(titleFor("jobs")); await renderJobs(); return; }
      if (parts[0] === "runs") { setNav("runs"); setCrumb(titleFor("runs")); await renderRuns(); return; }
      if (parts[0] === "schedules") { setNav("schedules"); setCrumb(titleFor("schedules")); await renderSchedules(); return; }
      if (parts[0] === "help") { setNav("help"); setCrumb(titleFor("help")); renderHelp(); return; }
      setNav("dashboard"); setCrumb(titleFor("dashboard")); await renderDashboard();
    } catch (error) {
      if (token === state.routeToken) renderError(error);
    }
  }

  // ================================================================ 概览
  async function renderDashboard() {
    const [dashboard, jobsData] = await Promise.all([api("/api/dashboard"), api("/api/jobs")]);
    state.dashboard = dashboard;
    state.jobs = jobsData.jobs || [];
    const k = dashboard.kpis || {};
    const running = (dashboard.running || []).length > 0;
    showRunning(running);
    const latest = (dashboard.recent_runs || [])[0];
    const pending = Number(k.findings || 0);
    const passRate = k.pass_rate === null || k.pass_rate === undefined ? "—" : `${Number(k.pass_rate).toFixed(1)}%`;

    const severity = dashboard.severity || {};
    const sevMax = Math.max(1, ...Object.values(severity).map((v) => Number(v) || 0));
    const sevRows = ["critical", "major", "minor", "info"].map((key) => {
      const value = Number(severity[key] || 0);
      return `<div class="sev-row"><label>${SEVERITY[key]}</label><div class="sev-bar"><i class="bar-${key}" style="width:${value ? Math.max(4, (value / sevMax) * 100) : 0}%"></i></div><b>${fmtInt(value)}</b></div>`;
    }).join("");

    const trend = dashboard.trend || [];
    const trendMax = Math.max(1, ...trend.map((item) => Number(item.checks || 0)));
    const trendCols = trend.length ? trend.map((item) => {
      const checks = Math.max(1, Number(item.checks || 0));
      const failed = Number(item.failed || 0);
      const warned = Number(item.warned || 0);
      const passed = Math.max(0, checks - failed - warned);
      const height = Math.max(8, (checks / trendMax) * 100);
      return `<div class="trend-col" title="${esc(fmtTime(item.started_at))} · ${checks} 项检查">
        <div class="trend-stack" style="height:${height}%">
          <i class="pass" style="height:${(passed / checks) * 100}%"></i>
          <i class="warn" style="height:${(warned / checks) * 100}%"></i>
          <i class="fail" style="height:${(failed / checks) * 100}%"></i>
        </div></div>`;
    }).join("") : `<div class="empty" style="width:100%">还没有运行数据</div>`;
    const trendLabels = trend.map((item) => `<span>${esc(fmtTime(item.started_at).split(" ")[0])}</span>`).join("");

    const recent = (dashboard.recent_runs || []).length ? `
      <table><thead><tr><th>状态</th><th>任务 / 运行</th><th>失败/警告</th><th class="right">耗时</th><th class="right">时间</th></tr></thead><tbody>
      ${(dashboard.recent_runs || []).map((run) => `<tr class="clickable" data-run="${esc(run.id)}">
        <td>${statusBadge(run.status)}</td>
        <td><div class="strong">${esc(run.job_name || "—")}</div><div class="dim mono" style="font-size:9px;margin-top:2px">${esc(run.id)}</div></td>
        <td><span style="color:var(--fail)">${fmtInt((run.summary || {}).failed)}</span> <span class="dim">/</span> <span style="color:var(--warn)">${fmtInt((run.summary || {}).warned)}</span></td>
        <td class="right mid">${fmtDuration(run.duration_ms)}</td>
        <td class="right mid">${fmtTime(run.started_at)}</td>
      </tr>`).join("")}</tbody></table>` : `<div class="empty"><strong>还没有运行记录</strong>创建一个审计任务，或先看示例数据。</div>`;

    const jobLines = state.jobs.length ? state.jobs.slice(0, 7).map((job) => {
      const last = job.last_run;
      return `<div class="job-line" data-job="${esc(job.id)}">
        <div class="name"><strong>${esc(job.name)}</strong><small>${fmtInt(job.table_count)} 张表 · 运行 ${fmtInt(job.run_count)} 次</small></div>
        ${last ? statusBadge(last.status) : `<span class="badge neutral">未运行</span>`}
      </div>`;
    }).join("") : `<div class="empty" style="padding:22px 0">还没有审计任务</div>`;

    const hot = (dashboard.hot_tables || []).length ? dashboard.hot_tables.map((item) => `
      <div class="hot-table" data-run="${esc(item.run_id)}" style="cursor:pointer">
        <i class="hot-dot"></i><div><strong>${esc(item.table)}</strong><p>${esc((item.failed_checks || [])[0]?.message || "存在待处理检查")}</p></div>
      </div>`).join("") : `<div class="empty" style="padding:24px 0">暂无重点表</div>`;

    view.innerHTML = `
      <div class="page-head">
        <div><div class="page-kicker">迁移质量指挥台</div><h1>数据迁移质量总览</h1>
          <p class="page-sub">只读核对源库与目标库，定位漏迁、错迁、重复与结构漂移，并保留可归档的证据链。</p></div>
        <div class="page-actions">
          <button class="btn" data-refresh>刷新</button>
          <button class="btn" data-demo>生成示例并审计</button>
          <button class="btn primary" data-new>＋ 新建审计</button>
        </div>
      </div>
      <div class="grid-kpi">
        <div class="card kpi"><div class="kpi-label">审计任务 <span class="trend-mark">◈</span></div><div class="kpi-value">${fmtInt(k.jobs)}</div><div class="kpi-hint">累计运行 ${fmtInt(k.runs)} 次</div></div>
        <div class="card kpi"><div class="kpi-label">待处理发现 <span class="trend-mark" style="color:var(--fail)">⚠</span></div><div class="kpi-value" style="color:${pending ? "var(--fail)" : "var(--text)"}">${fmtInt(k.findings)}</div><div class="kpi-hint">严重 ${fmtInt(k.critical)} · 重要 ${fmtInt(k.major)}</div></div>
        <div class="card kpi"><div class="kpi-label">通过率 <span class="trend-mark">◎</span></div><div class="kpi-value">${passRate}</div><div class="kpi-hint">最近 20 次运行口径</div></div>
        <div class="card kpi"><div class="kpi-label">最新数据覆盖 <span class="trend-mark">▤</span></div><div class="kpi-value">${fmtInt(k.source_rows)}</div><div class="kpi-hint">目标库 ${fmtInt(k.target_rows)} 行</div></div>
      </div>
      <div class="grid-2">
        <div class="card">
          <div class="card-head"><div class="section-title"><i class="dot"></i>最近运行</div><button class="btn link spacer" data-runs>查看全部 →</button></div>
          ${latest ? `<div class="hero-run"><div class="ring" style="--p:${Math.max(3, Number(k.pass_rate || 0))}"><span>${passRate}</span></div>
            <div class="hero-copy"><div class="eyebrow">最新一次运行</div><h2>${esc(latest.job_name || "")}</h2>
              <p>${esc((latest.summary || {}).verdict || "")}</p>
              <div class="hero-meta"><span>检查项 <b>${fmtInt((latest.summary || {}).checks)}</b></span><span>发现 <b style="color:var(--fail)">${fmtInt((latest.summary || {}).findings)}</b></span><span>耗时 <b>${fmtDuration(latest.duration_ms)}</b></span></div>
            </div></div>` : ""}
          <div class="table-wrap">${recent}</div>
        </div>
        <div class="card">
          <div class="card-head"><div class="section-title">问题分布 <span class="dim" style="font-size:10px">最新任务快照</span></div></div>
          <div class="card-body">${sevRows}<div class="hr"></div><div class="hint-box">只读审计不会修改源库或目标库；发现项仅用于迁移验收判断。</div></div>
        </div>
      </div>
      <div class="grid-2">
        <div class="card"><div class="card-head"><div class="section-title">检查趋势</div><div class="legend spacer"><span style="color:#1d8f6c"><i></i>通过</span><span style="color:var(--warn)"><i></i>警告</span><span style="color:var(--fail)"><i></i>失败</span></div></div>
          <div class="card-body"><div class="trend">${trendCols}</div><div class="trend-labels">${trendLabels}</div></div></div>
        <div class="card"><div class="card-head"><div class="section-title">审计任务</div><button class="btn link spacer" data-jobs>管理 →</button></div><div class="card-body" style="padding-top:5px">${jobLines}</div></div>
      </div>
      <div class="grid-2">
        <div class="card"><div class="card-head"><div class="section-title">重点表</div><span class="dim" style="font-size:10px">来自最近运行</span></div><div class="card-body" style="padding-top:5px">${hot}</div></div>
        <div class="card"><div class="card-head"><div class="section-title">离线可用</div></div><div class="card-body"><div class="hint-box">页面、示例库和 SQLite 审计全部在本机运行。断网时仍可打开、查看历史、浏览本地数据；只有连接远程数据库或导出到网络位置时才需要网络。</div></div></div>
      </div>`;

    $("[data-refresh]", view).onclick = () => renderDashboard();
    $("[data-new]", view).onclick = () => go("#/jobs/new");
    $("[data-demo]", view).onclick = async (event) => {
      event.currentTarget.disabled = true;
      try {
        const result = await api("/api/demo/seed", { method: "POST" });
        toast("示例数据已生成，正在启动审计…");
        const run = await api(`/api/jobs/${encodeURIComponent(result.job.id)}/run`, { method: "POST" });
        go(`#/runs/${encodeURIComponent(run.run_id)}`);
      } catch (error) { toast(error.message, true); event.currentTarget.disabled = false; }
    };
    $("[data-runs]", view).onclick = () => go("#/runs");
    $("[data-jobs]", view).onclick = () => go("#/jobs");
    $$("[data-run]", view).forEach((element) => { element.onclick = () => go(`#/runs/${encodeURIComponent(element.dataset.run)}`); });
    $$("[data-job]", view).forEach((element) => { element.onclick = () => go(`#/jobs/${encodeURIComponent(element.dataset.job)}/edit`); });
  }

  // ================================================================ 任务
  async function renderJobs() {
    const data = await api("/api/jobs");
    state.jobs = data.jobs || [];
    view.innerHTML = `
      <div class="page-head">
        <div><div class="page-kicker">AUDIT JOBS</div><h1>审计任务</h1><p class="page-sub">定义源库/目标库、审计表与检查策略。运行记录会保留完整证据。</p></div>
        <div class="page-actions"><button class="btn" data-refresh>刷新</button><button class="btn primary" data-new>＋ 新建审计</button></div>
      </div>
      <div class="card">
        <div class="card-head"><div class="section-title"><i class="dot"></i>全部任务</div><span class="dim spacer" style="font-size:10px">共 ${state.jobs.length} 个</span></div>
        <div class="table-wrap">
          ${state.jobs.length ? `<table><thead><tr><th>任务名称</th><th>源库 → 目标库</th><th class="right">表数</th><th>最近状态</th><th class="right">最近运行</th><th class="right">运行次数</th><th class="right">操作</th></tr></thead><tbody>
          ${state.jobs.map((job) => `<tr data-job="${esc(job.id)}">
            <td class="strong">${esc(job.name)}</td>
            <td class="mid">${esc(typeLabel((job.config || {}).source?.type))} → ${esc(typeLabel((job.config || {}).target?.type))}</td>
            <td class="num">${fmtInt(job.table_count)}</td>
            <td>${job.last_run ? statusBadge(job.last_run.status) : `<span class="badge neutral">未运行</span>`}</td>
            <td class="right mid">${job.last_run ? fmtTime(job.last_run.started_at) : "—"}</td>
            <td class="num">${fmtInt(job.run_count)}</td>
            <td class="right nowrap">
              <button class="btn small" data-act="run" data-id="${esc(job.id)}">运行</button>
              <button class="btn small" data-act="edit" data-id="${esc(job.id)}">编辑</button>
              <button class="btn small" data-act="history" data-id="${esc(job.id)}">历史</button>
              <button class="btn small danger" data-act="delete" data-id="${esc(job.id)}">删除</button>
            </td></tr>`).join("")}</tbody></table>` : `<div class="empty"><strong>还没有审计任务</strong>新建一个任务，或从概览生成示例数据。<button class="btn primary" data-new>＋ 新建审计</button></div>`}
        </div>
      </div>`;
    $("[data-refresh]", view).onclick = renderJobs;
    $$("[data-new]", view).forEach((b) => { b.onclick = () => go("#/jobs/new"); });
    $$("[data-act]", view).forEach((button) => {
      button.onclick = async (event) => {
        event.stopPropagation();
        const id = button.dataset.id;
        const action = button.dataset.act;
        if (action === "edit") return go(`#/jobs/${encodeURIComponent(id)}/edit`);
        if (action === "history") return go(`#/runs?job=${encodeURIComponent(id)}`);
        if (action === "run") {
          button.disabled = true;
          try {
            const result = await api(`/api/jobs/${encodeURIComponent(id)}/run`, { method: "POST" });
            toast("审计已启动");
            go(`#/runs/${encodeURIComponent(result.run_id)}`);
          } catch (error) { toast(error.message, true); button.disabled = false; }
          return;
        }
        if (action === "delete") {
          const job = state.jobs.find((item) => item.id === id);
          if (!(await confirmAction("删除审计任务", `删除「${job?.name || id}」及其运行历史？此操作不可恢复。`, "删除"))) return;
          try { await api(`/api/jobs/${encodeURIComponent(id)}`, { method: "DELETE" }); toast("任务已删除"); renderJobs(); }
          catch (error) { toast(error.message, true); }
        }
      };
    });
    $$("tr[data-job]", view).forEach((row) => {
      row.onclick = (event) => { if (!event.target.closest("button")) go(`#/jobs/${encodeURIComponent(row.dataset.job)}/edit`); };
    });
  }

  // ================================================================ 运行历史
  async function renderRuns() {
    const params = new URLSearchParams(location.hash.split("?")[1] || "");
    const jobFilter = params.get("job") || state.filters.job || "";
    const statusFilter = state.filters.status || "";
    const [jobsData, runsData] = await Promise.all([
      api("/api/jobs"),
      api(`/api/runs?limit=120${jobFilter ? `&job_id=${encodeURIComponent(jobFilter)}` : ""}${statusFilter ? `&status=${encodeURIComponent(statusFilter)}` : ""}`),
    ]);
    state.jobs = jobsData.jobs || [];
    state.runs = runsData.runs || [];
    const jobOptions = [`<option value="">全部任务</option>`, ...state.jobs.map((job) => `<option value="${esc(job.id)}" ${job.id === jobFilter ? "selected" : ""}>${esc(job.name)}</option>`)].join("");
    const statusOptions = ["", "passed", "warned", "failed", "error", "interrupted"].map((value) => `<option value="${value}" ${value === statusFilter ? "selected" : ""}>${value ? (STATUS[value]?.[0] || value) : "全部状态"}</option>`).join("");
    view.innerHTML = `
      <div class="page-head">
        <div><div class="page-kicker">RUN HISTORY</div><h1>运行历史</h1><p class="page-sub">每次运行固化一条记录，可查看检查证据、导出报告。运行中的任务会自动刷新进度。</p></div>
        <div class="page-actions"><button class="btn" data-refresh>刷新</button></div>
      </div>
      <div class="toolbar">
        <select class="select" id="filter-job" style="width:250px">${jobOptions}</select>
        <select class="select" id="filter-status" style="width:150px">${statusOptions}</select>
        <span class="dim" style="font-size:10px">共 ${state.runs.length} 条记录</span>
        <span class="spacer"></span>
        <button class="btn" data-export-latest ${state.runs.length ? "" : "disabled"}>导出最新 HTML</button>
      </div>
      <div class="card"><div class="table-wrap">
        ${state.runs.length ? `<table><thead><tr><th>状态</th><th>任务</th><th>运行 ID</th><th class="right">检查</th><th class="right">失败</th><th class="right">警告</th><th class="right">耗时</th><th class="right">开始时间</th><th class="right">操作</th></tr></thead><tbody>
        ${state.runs.map((run) => `<tr class="clickable" data-run="${esc(run.id)}">
          <td>${statusBadge(run.status)}</td>
          <td class="strong">${esc(run.job_name || "—")}</td>
          <td class="mono dim" style="font-size:10px">${esc(run.id)}</td>
          <td class="num">${fmtInt((run.summary || {}).checks)}</td>
          <td class="num" style="color:${(run.summary || {}).failed ? "var(--fail)" : "inherit"}">${fmtInt((run.summary || {}).failed)}</td>
          <td class="num" style="color:${(run.summary || {}).warned ? "var(--warn)" : "inherit"}">${fmtInt((run.summary || {}).warned)}</td>
          <td class="right mid">${fmtDuration(run.duration_ms)}</td>
          <td class="right mid">${fmtTime(run.started_at)}</td>
          <td class="right nowrap"><button class="btn small" data-view="${esc(run.id)}">详情</button><button class="btn small" data-export="${esc(run.id)}">导出</button></td>
        </tr>`).join("")}</tbody></table>` : `<div class="empty"><strong>没有符合条件的运行</strong>调整筛选条件，或先运行一个审计任务。</div>`}
      </div></div>`;
    $("#filter-job").onchange = (event) => {
      state.filters.job = event.target.value;
      const hash = event.target.value ? `#/runs?job=${encodeURIComponent(event.target.value)}` : "#/runs";
      history.replaceState(null, "", hash); renderRuns();
    };
    $("#filter-status").onchange = (event) => { state.filters.status = event.target.value; renderRuns(); };
    $("[data-refresh]", view).onclick = renderRuns;
    $$("[data-run]", view).forEach((row) => { row.onclick = (event) => { if (!event.target.closest("button")) go(`#/runs/${encodeURIComponent(row.dataset.run)}`); }; });
    $$("[data-view]", view).forEach((button) => { button.onclick = (event) => { event.stopPropagation(); go(`#/runs/${encodeURIComponent(button.dataset.view)}`); }; });
    $$("[data-export]", view).forEach((button) => {
      button.onclick = (event) => {
        event.stopPropagation();
        const run = state.runs.find((item) => item.id === button.dataset.export);
        if (run) exportRun(run.id, "html");
      };
    });
    const latest = $("[data-export-latest]", view);
    if (latest) latest.onclick = () => state.runs[0] && exportRun(state.runs[0].id, "html");
  }

  function exportRun(runId, format) {
    const link = document.createElement("a");
    link.href = `/api/runs/${encodeURIComponent(runId)}/export?format=${encodeURIComponent(format)}`;
    link.download = `migaudit_${runId}.${format}`;
    document.body.appendChild(link);
    link.click();
    link.remove();
  }

  // ================================================================ 运行详情
  async function renderRunDetail(runId, token) {
    const run = await api(`/api/runs/${encodeURIComponent(runId)}`);
    if (token !== state.routeToken) return;
    state.currentRun = run;
    const result = run.result || {};
    const summary = run.summary || result.summary || {};
    const running = run.status === "running";
    showRunning(running);
    const tables = result.tables || [];
    state.detailChecks = {};
    let checkCounter = 0;
    const globalChecks = result.global_checks || [];
    const exportDisabled = running || !result.tables ? "disabled" : "";
    const diagnostics = result.diagnostics || {};
    const diagEvents = diagnostics.events || [];
    const diagErrors = diagEvents.filter((item) => item.level === "error");
    const traceId = diagnostics.trace_id || run.id;
    const logPath = diagnostics.log_path || "";
    const firstError = diagErrors[0] || {};
    const errorCount = diagErrors.length || (run.status === "error" ? 1 : 0);

    function checksTable(checks, scope) {
      if (!checks || !checks.length) return `<div class="empty" style="padding:16px">没有检查项</div>`;
      return `<div class="table-wrap"><table><thead><tr><th>检查项</th><th>状态</th><th>级别</th><th>说明</th><th class="right">耗时</th></tr></thead><tbody>
        ${checks.map((check) => { const key = `c${checkCounter++}`; state.detailChecks[key] = check; return `<tr class="check-row" data-check="${key}">
          <td class="check-name">${esc(check.name || check.id)}</td>
          <td>${statusBadge(check.status)}</td>
          <td class="mid">${esc(severityText(check.severity))}</td>
          <td class="msg" title="${esc(check.message || "")}">${esc(check.message || "")}</td>
          <td class="right mid">${fmtDuration(check.duration_ms)}</td>
        </tr>`; }).join("")}</tbody></table></div>`;
    }

    view.innerHTML = `
      <div class="page-head">
        <div style="min-width:0"><div class="page-kicker">RUN EVIDENCE</div>
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap"><h1 style="font-size:23px">${esc(run.job_name || "运行详情")}</h1>${statusBadge(run.status)}</div>
          <p class="page-sub mono" style="font-size:10px">${esc(run.id)} · ${fmtTime(run.started_at)} · 耗时 ${fmtDuration(run.duration_ms)}</p>
        </div>
        <div class="page-actions">
          <button class="btn" data-back>← 返回</button>
          <button class="btn primary" data-rerun ${run.job_id ? "" : "disabled"}>重新运行</button>
          <button class="btn" data-export-html ${exportDisabled}>导出 HTML</button>
          <button class="btn" data-export-pdf ${exportDisabled}>PDF</button>
          <button class="btn" data-export-csv ${exportDisabled}>CSV</button>
          <button class="btn" data-export-json ${exportDisabled}>JSON</button>
        </div>
      </div>
      ${errorCount ? `<div class="card card-pad diag-banner"><div class="diag-head"><span class="diag-pulse">!</span><strong>运行出现执行异常</strong><span class="badge fail"><i></i>${errorCount} 项</span><span class="spacer"></span><button class="btn small" data-show-diagnostics>查看诊断</button>${logPath ? '<button class="btn small" data-show-log>查看日志</button>' : ""}<button class="btn small primary" data-copy-diagnostics>复制诊断包</button></div>
        <div class="diag-body"><div class="diag-line"><span>诊断编号 / Trace ID</span><code>${esc(traceId)}</code><button class="btn link small" data-copy-trace>复制</button></div>
          <div class="diag-line"><span>阶段 / 代码</span><b>${esc(firstError.stage || "run")} / ${esc(firstError.code || "EXECUTION_ERROR")}</b></div>
          <p>${esc(firstError.zh || run.error || "请查看诊断事件和日志定位原因。")}</p>
          <p class="dim">${esc(firstError.en || "Inspect the diagnostic events and log for details.")}</p>
          ${logPath ? `<div class="diag-path">日志：${esc(logPath)}</div>` : ""}
        </div></div>` : `<div class="card diag-strip"><span class="diag-dot"></span><span class="muted">追溯编号 <code>${esc(traceId)}</code></span><span class="dim">可复制诊断包${logPath ? " / 查看运行日志" : ""}</span><span class="spacer"></span><button class="btn small" data-copy-diagnostics>复制诊断包</button>${logPath ? '<button class="btn small" data-show-log>查看日志</button>' : ""}</div>`}
      ${running ? `<div class="card card-pad" style="margin-bottom:12px"><div style="display:flex;justify-content:space-between;margin-bottom:8px"><span class="muted">${esc(run.progress_label || "审计运行中…")}</span><span class="mono dim">${Number(run.progress || 0)}%</span></div><div class="progress-wrap"><i style="width:${Math.max(2, Number(run.progress || 0))}%"></i></div></div>` : ""}
      <div class="run-kpis">
        <div class="card run-kpi"><label>审计表</label><b>${fmtInt(summary.tables)}</b></div>
        <div class="card run-kpi"><label>检查项</label><b>${fmtInt(summary.checks)}</b></div>
        <div class="card run-kpi"><label>失败</label><b style="color:${summary.failed ? "var(--fail)" : "var(--text)"}">${fmtInt(summary.failed)}</b></div>
        <div class="card run-kpi"><label>警告</label><b style="color:${summary.warned ? "var(--warn)" : "var(--text)"}">${fmtInt(summary.warned)}</b></div>
        <div class="card run-kpi"><label>源库行数</label><b>${fmtInt(summary.source_rows)}</b></div>
        <div class="card run-kpi"><label>行数差异</label><b>${summary.rows_known ? fmtDelta(Number(summary.target_rows || 0) - Number(summary.source_rows || 0)) : "—"}</b></div>
      </div>
      <div class="card run-section"><div class="card-head"><div class="section-title"><i class="dot"></i>全库检查</div><span class="dim spacer" style="font-size:10px">${esc(connLabel(result.source))} → ${esc(connLabel(result.target))}</span></div>${checksTable(globalChecks, "global")}</div>
      ${tables.length ? tables.map((table) => `<div class="card table-block"><div class="table-block-head" data-table-toggle>
        <div class="table-name">${esc(table.name)}</div><span class="meta">${fmtInt(table.source_rows)} → ${fmtInt(table.target_rows)} 行</span>${statusBadge(table.status)}<span class="meta">${fmtDuration(table.duration_ms)}</span>
      </div><div class="table-body">${checksTable(table.checks || [], table.name)}</div></div>`).join("") : `<div class="card card-pad empty"><strong>暂无表级结果</strong>${running ? "审计完成后会显示逐表检查。" : "该运行没有明细。"}</div>`}
      ${run.error ? `<div class="card card-pad error-box" style="margin-top:12px">${esc(run.error)}</div>` : ""}`;

    $("[data-back]", view).onclick = () => go("#/runs");
    const rerun = $("[data-rerun]", view);
    if (rerun && !rerun.disabled) rerun.onclick = async () => {
      rerun.disabled = true;
      try { const result = await api(`/api/jobs/${encodeURIComponent(run.job_id)}/run`, { method: "POST" }); go(`#/runs/${encodeURIComponent(result.run_id)}`); }
      catch (error) { toast(error.message, true); rerun.disabled = false; }
    };
    $("[data-export-html]", view).onclick = () => exportRun(run.id, "html");
    $("[data-export-pdf]", view).onclick = () => exportRun(run.id, "pdf");
    $("[data-export-csv]", view).onclick = () => exportRun(run.id, "csv");
    $("[data-export-json]", view).onclick = () => exportRun(run.id, "json");
    $$("[data-check]", view).forEach((row) => { row.onclick = () => showCheck(state.detailChecks[row.dataset.check]); });
    $$("[data-show-diagnostics]", view).forEach((button) => { button.onclick = () => showDiagnostics(run, result); });
    $$("[data-show-log]", view).forEach((button) => { button.onclick = () => showRunLog(run.id); });
    $$("[data-copy-diagnostics]", view).forEach((button) => { button.onclick = () => copyDiagnostics(run, result); });
    $$("[data-copy-trace]", view).forEach((button) => { button.onclick = () => copyText(traceId, "诊断编号已复制"); });
    $$("[data-table-toggle]", view).forEach((head) => {
      head.onclick = () => { const body = head.nextElementSibling; if (body) body.hidden = !body.hidden; };
    });
    if (running) {
      state.pollTimer = window.setTimeout(() => {
        if (location.hash.includes(encodeURIComponent(runId)) || location.hash.includes(runId)) renderRunDetail(runId, state.routeToken).catch(renderError);
      }, 850);
    }
  }

  function showCheck(check) {
    if (!check) return;
    const metrics = check.metrics || {};
    const metricRows = Object.keys(metrics).length ? Object.entries(metrics).map(([key, value]) => `<tr><td>${esc(key)}</td><td>${esc(typeof value === "string" ? value : JSON.stringify(value))}</td></tr>`).join("") : `<tr><td colspan="2" class="muted">无指标</td></tr>`;
    const details = check.details || [];
    const diag = check.diagnostic;
    const diagBlock = diag ? `<h3 style="margin:16px 0 8px">异常诊断</h3>
      <div class="error-box"><div class="diag-line"><span>编号</span><code>${esc(diag.id || diag.trace_id || "")}</code></div>
      <div class="diag-line"><span>代码 / 阶段</span><b>${esc(diag.code || "EXECUTION_ERROR")} / ${esc(diag.stage || "check")}</b></div>
      <p>${esc(diag.zh || "")}</p><p class="dim">${esc(diag.en || "")}</p>
      ${diag.traceback ? `<pre class="json-box" style="margin-top:9px;max-height:220px">${esc(diag.traceback)}</pre>` : ""}</div>` : "";
    openModal({
      title: `${check.name || check.id}`,
      drawer: true,
      body: `<div style="display:flex;gap:8px;align-items:center;margin-bottom:12px">${statusBadge(check.status)}<span class="badge neutral">${esc(severityText(check.severity))}</span><span class="dim" style="font-size:10px">${fmtDuration(check.duration_ms)}</span></div>
        <p class="page-sub" style="margin-bottom:14px">${esc(check.message || "")}</p>
        ${diagBlock}
        <h3 style="margin-bottom:8px">指标</h3><div class="table-wrap"><table class="metric-table">${metricRows}</table></div>
        <h3 style="margin:16px 0 8px">明细样本</h3>
        <div class="json-box">${esc(JSON.stringify(details && details.length ? details : "无明细", null, 2))}</div>`,
    });
  }

  function copyText(text, success = "已复制") {
    const value = String(text || "");
    const done = () => toast(success);
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(value).then(done).catch(() => fallbackCopy(value, done));
    } else {
      fallbackCopy(value, done);
    }
  }

  function fallbackCopy(value, done) {
    const area = document.createElement("textarea");
    area.value = value;
    area.style.position = "fixed";
    area.style.left = "-9999px";
    document.body.appendChild(area);
    area.select();
    try { document.execCommand("copy"); done(); } catch (_) { toast("复制失败，请手动选择文本", true); }
    area.remove();
  }

  function showApiError(error, title = "操作失败") {
    const trace = error.traceId || "";
    openModal({
      title,
      body: `<div class="error-box"><p><b>${esc(error.message)}</b></p>
        ${trace ? `<div class="diag-line"><span>诊断编号 / Trace ID</span><code>${esc(trace)}</code></div>` : ""}
        ${error.timestamp ? `<div class="diag-line"><span>时间</span><b>${esc(error.timestamp)}</b></div>` : ""}
        ${error.errorCode ? `<div class="diag-line"><span>错误代码</span><b>${esc(error.errorCode)}</b></div>` : ""}
        <p class="dim" style="margin-top:7px">请保留诊断编号；本机日志目录下的 api.log 会记录该请求。</p></div>`,
      footer: `${trace ? `<button class="btn" data-copy-api-trace>复制诊断编号</button>` : ""}<button class="btn primary" data-close-modal>知道了</button>`,
    });
    const copy = $("[data-copy-api-trace]");
    if (copy) copy.onclick = () => copyText(trace, "诊断编号已复制");
  }

  function safeConnection(conn) {
    if (!conn) return {};
    const result = { type: conn.type, host: conn.host, port: conn.port, database: conn.database, schema: conn.schema };
    Object.keys(result).forEach((key) => { if (result[key] === undefined || result[key] === null || result[key] === "") delete result[key]; });
    return result;
  }

  function copyDiagnostics(run, result) {
    const diagnostics = result.diagnostics || {};
    const failed = [];
    (result.tables || []).forEach((table) => {
      (table.checks || []).forEach((check) => {
        if (["fail", "error", "warn"].includes(check.status)) failed.push({ table: table.name, id: check.id, status: check.status, message: check.message, diagnostic: check.diagnostic || null });
      });
    });
    const pack = {
      trace_id: diagnostics.trace_id || run.id,
      run_id: run.id,
      job_name: run.job_name,
      status: run.status,
      started_at: run.started_at,
      finished_at: run.finished_at,
      duration_ms: run.duration_ms,
      summary: run.summary,
      source: safeConnection(result.source),
      target: safeConnection(result.target),
      error: run.error || result.error || "",
      diagnostics,
      failed_checks: failed,
      app_version: state.meta ? state.meta.version : undefined,
    };
    copyText(JSON.stringify(pack, null, 2), "诊断包已复制（未包含密码）");
  }

  function showDiagnostics(run, result) {
    const diagnostics = result.diagnostics || {};
    const events = diagnostics.events || [];
    const rows = events.length ? events.map((event) => `<div class="diag-event">
      <div class="diag-event-head"><span class="badge fail"><i></i>${esc(event.code || "ERROR")}</span><span class="dim">${esc(event.stage || "run")} · ${esc(event.timestamp || "")}</span></div>
      <p>${esc(event.zh || "")}</p><p class="dim">${esc(event.en || "")}</p>
      ${event.message ? `<div class="mono dim" style="font-size:10px;margin-top:4px">${esc(event.message)}</div>` : ""}
      ${event.traceback ? `<pre class="json-box" style="margin-top:8px;max-height:220px">${esc(event.traceback)}</pre>` : ""}
    </div>`).join("") : `<div class="empty">没有异常事件；本次运行可正常追溯。</div>`;
    openModal({
      title: "诊断事件 · " + (diagnostics.trace_id || run.id),
      wide: true,
      body: `<div class="diag-line"><span>Trace ID</span><code>${esc(diagnostics.trace_id || run.id)}</code><button class="btn link small" data-copy-diag-inline>复制</button></div>
        <div class="diag-line"><span>日志文件</span><code>${esc(diagnostics.log_path || "未生成")}</code></div>
        <div class="hint-box" style="margin:11px 0">${esc(diagnostics.error_count || events.length || 0)} 个异常事件。诊断包不包含密码；原始连接信息已脱敏。</div>
        ${rows}`,
    });
    $("[data-copy-diag-inline]").onclick = () => copyDiagnostics(run, result);
  }

  async function showRunLog(runId) {
    try {
      const response = await fetch(`/api/runs/${encodeURIComponent(runId)}/log`, { cache: "no-store" });
      const text = await response.text();
      if (!response.ok) throw new Error(text.slice(0, 300) || "日志不可用");
      openModal({
        title: "运行日志 · " + runId,
        wide: true,
        body: `<div class="diag-line"><span>日志行数</span><b>${text.split("\n").length}</b><span class="spacer"></span><button class="btn small" data-copy-log>复制日志</button></div>
          <pre class="json-box" style="max-height:65vh">${esc(text)}</pre>`,
      });
      $("[data-copy-log]").onclick = () => copyText(text, "日志已复制");
    } catch (error) { toast("读取日志失败：" + error.message, true); }
  }

  // ================================================================ 计划任务
  async function renderSchedules() {
    const [jobsData, scheduleData] = await Promise.all([api("/api/jobs"), api("/api/schedules")]);
    state.jobs = jobsData.jobs || [];
    const schedules = scheduleData.schedules || [];
    view.innerHTML = `
      <div class="page-head">
        <div><div class="page-kicker">SCHEDULED AUDITS</div><h1>计划任务</h1><p class="page-sub">按固定间隔自动运行审计；失败会保留运行记录，并可配置 Webhook 告警。</p></div>
        <div class="page-actions"><button class="btn" data-refresh-schedules>刷新</button><button class="btn primary" data-new-schedule>＋ 新建计划</button></div>
      </div>
      <div class="card"><div class="table-wrap">
        ${schedules.length ? `<table><thead><tr><th>计划</th><th>关联任务</th><th>间隔</th><th>状态</th><th>上次运行</th><th>下次运行</th><th class="right">操作</th></tr></thead><tbody>
        ${schedules.map((item) => `<tr data-schedule="${esc(item.id)}">
          <td class="strong">${esc(item.name || item.job_name || item.id)}</td>
          <td class="mid">${esc(item.job_name || item.job_id)}</td>
          <td class="num">每 ${fmtInt(item.interval_minutes)} 分钟</td>
          <td>${item.enabled ? `<span class="badge ok"><i></i>启用</span>` : `<span class="badge skip"><i></i>暂停</span>`}</td>
          <td class="right mid">${item.last_run_at ? fmtTime(item.last_run_at) : "—"}</td>
          <td class="right mid">${item.next_run_at ? fmtTime(item.next_run_at) : "—"}</td>
          <td class="right nowrap">
            <button class="btn small" data-schedule-run="${esc(item.id)}">立即运行</button>
            <button class="btn small" data-schedule-toggle="${esc(item.id)}">${item.enabled ? "暂停" : "启用"}</button>
            <button class="btn small danger" data-schedule-delete="${esc(item.id)}">删除</button>
          </td></tr>`).join("")}</tbody></table>` : `<div class="empty"><strong>还没有计划任务</strong>创建后可按分钟级间隔自动运行已有审计任务。</div>`}
      </div></div>`;
    $("[data-refresh-schedules]", view).onclick = renderSchedules;
    $("[data-new-schedule]", view).onclick = () => scheduleDialog();
    $$("[data-schedule-run]", view).forEach((button) => {
      button.onclick = async (event) => {
        event.stopPropagation();
        button.disabled = true;
        try {
          const result = await api(`/api/schedules/${encodeURIComponent(button.dataset.scheduleRun)}/run`, { method: "POST" });
          toast("计划已触发");
          go(`#/runs/${encodeURIComponent(result.run_id)}`);
        } catch (error) { showApiError(error, "触发计划失败"); button.disabled = false; }
      };
    });
    $$("[data-schedule-toggle]", view).forEach((button) => {
      button.onclick = async (event) => {
        event.stopPropagation();
        const item = schedules.find((s) => s.id === button.dataset.scheduleToggle);
        try {
          await api(`/api/schedules/${encodeURIComponent(item.id)}`, { method: "PUT", body: { enabled: !item.enabled } });
          renderSchedules();
        } catch (error) { showApiError(error, "更新计划失败"); }
      };
    });
    $$("[data-schedule-delete]", view).forEach((button) => {
      button.onclick = async (event) => {
        event.stopPropagation();
        if (!(await confirmAction("删除计划", "删除后不会再自动运行该任务，确认？", "删除"))) return;
        try { await api(`/api/schedules/${encodeURIComponent(button.dataset.scheduleDelete)}`, { method: "DELETE" }); toast("计划已删除"); renderSchedules(); }
        catch (error) { showApiError(error, "删除计划失败"); }
      };
    });
  }

  function scheduleDialog() {
    if (!state.jobs.length) return toast("请先创建审计任务", true);
    openModal({
      title: "新建计划任务",
      body: `<div class="field-grid">
        <div class="field"><label>关联审计任务</label><select class="select" id="schedule-job">${state.jobs.map((job) => `<option value="${esc(job.id)}">${esc(job.name)}</option>`).join("")}</select></div>
        <div class="field"><label>间隔（分钟）</label><input class="input" id="schedule-interval" type="number" min="1" max="10080" value="60"></div>
        <div class="field"><label>名称（可选）</label><input class="input" id="schedule-name" placeholder="例如：每日订单库验收"></div>
        <div class="field"><label>状态</label><label class="check-option"><input type="checkbox" id="schedule-enabled" checked> 创建后立即启用</label></div>
      </div>`,
      footer: `<button class="btn" data-close-modal>取消</button><button class="btn primary" data-schedule-create>创建</button>`,
    });
    $("[data-schedule-create]").onclick = async () => {
      try {
        await api("/api/schedules", { method: "POST", body: { job_id: $("#schedule-job").value, interval_minutes: Number($("#schedule-interval").value || 60), name: $("#schedule-name").value.trim(), enabled: $("#schedule-enabled").checked } });
        closeModal(); toast("计划已创建"); renderSchedules();
      } catch (error) { showApiError(error, "创建计划失败"); }
    };
  }

  // ================================================================ 帮助
  function renderHelp() {
    view.innerHTML = `
      <div class="page-head"><div><div class="page-kicker">GUIDE</div><h1>使用说明</h1><p class="page-sub">本地只读迁移审计，默认不修改任何源库/目标库。</p></div></div>
      <div class="grid-2">
        <div class="card"><div class="card-head"><div class="section-title">工作流</div></div><div class="card-body"><div class="kv">
          <dt>1. 新建任务</dt><dd>配置源库与目标库，点「自动检测」识别数据库类型和版本。</dd>
          <dt>2. 发现表</dt><dd>从源库读取表、列、主键和行数，勾选要审计的表。</dd>
          <dt>3. 配置检查</dt><dd>逐表设置主键、忽略列、业务唯一键、检查项、分区和字段映射。</dd>
          <dt>4. 运行</dt><dd>审计在服务端工作线程执行，页面轮询进度，不会阻塞浏览。</dd>
          <dt>5. 查看证据</dt><dd>全库检查和逐表检查都可查看指标、差异样本。</dd>
          <dt>6. 导出</dt><dd>HTML / CSV / JSON 归档。</dd>
        </div></div></div>
        <div class="card"><div class="card-head"><div class="section-title">离线能力</div></div><div class="card-body"><div class="hint-box">
          本页面及其脚本、样式、图标全部由本机服务提供，不引用外部 CDN、在线字体或远程脚本。<br><br>
          <b>断网时仍可打开</b>：本机服务、SQLite 示例库、历史运行、已有报告都能正常访问。只有执行远程数据库审计、访问远程安装的服务或把文件导出到网络位置时，才需要相应网络。<br><br>
          原生窗口（macOS WKWebView / Linux WebKit2GTK）会随应用启动本机服务，因此不需要浏览器联网。
        </div></div></div>
      </div>
      <div class="card" style="margin-top:14px"><div class="card-head"><div class="section-title">支持的数据库</div></div><div class="card-body"><div class="kv">
        <dt>SQLite</dt><dd>内置，只读 URI；无需额外驱动。</dd>
        <dt>MySQL / PostgreSQL</dt><dd>PyMySQL / psycopg2；只读会话。</dd>
        <dt>openGauss</dt><dd>psycopg2；只读会话。</dd>
        <dt>Oracle</dt><dd>python-oracledb；只读事务。</dd>
        <dt>SQL Server / 达梦</dt><dd>需只读账号；SQL 侧只执行 SELECT。</dd>
        <dt>MongoDB</dt><dd>pymongo；collection 作为表，document 作为行。</dd>
      </div></div></div>`;
  }

  // ================================================================ 任务编辑器
  const DEFAULT_OPTIONS = {
    sample_limit: 50, diff_max_rows: 50000, parallel_tables: 1, retries: 0,
    redact: true, inventory: true,
    ignore_tables: ["*_staging", "*_tmp", "*_temp", "*_backup", "*_bak", "sqlite_*"],
  };

  function tableChecks() {
    return (state.meta?.checks || []).filter((item) => item.scope === "table");
  }
  function defaultTableConfig(columns, primaryKey) {
    const checks = tableChecks().map((item) => item.id).filter((id) => id !== "partition");
    return {
      pk: primaryKey || [], ignore_columns: [], unique_keys: [], column_map: {},
      checks, tolerance: { abs: 0, pct: 0 }, partition: { column: "", grain: "day" }, relations: [],
    };
  }
  function normalizeTableConfig(raw) {
    const tolerance = raw?.tolerance || {};
    const partition = raw?.partition || {};
    return {
      pk: raw?.pk || [], ignore_columns: raw?.ignore_columns || [], unique_keys: raw?.unique_keys || [],
      column_map: raw?.column_map || {}, checks: raw?.checks || [], tolerance: { abs: Number(tolerance.abs || 0), pct: Number(tolerance.pct || 0) },
      partition: { column: partition.column || "", grain: partition.grain || "day" }, relations: raw?.relations || [],
    };
  }
  function splitList(text) { return String(text || "").replace(/，/g, ",").split(",").map((v) => v.trim()).filter(Boolean); }
  function splitGroups(text) { return String(text || "").replace(/；/g, ";").split(";").map((g) => splitList(g)).filter((g) => g.length); }
  function splitMap(text) {
    const result = {};
    String(text || "").replace(/；/g, ";").split(";").forEach((pair) => {
      const [left, right] = pair.split("=");
      if (left?.trim() && right?.trim()) result[left.trim()] = right.trim();
    });
    return result;
  }

  function connField(prefix, key, label, input, extra = "") {
    return `<div class="field" data-conn-field="${key}"><label>${esc(label)}</label>${input}${extra ? `<span class="hint">${esc(extra)}</span>` : ""}</div>`;
  }
  function connInput(prefix, key, conn, placeholder = "", type = "text") {
    const value = conn[key] === undefined || conn[key] === null ? "" : conn[key];
    return `<input class="input" type="${type}" data-conn="${key}" value="${esc(value)}" placeholder="${esc(placeholder)}" autocomplete="off" spellcheck="false">`;
  }
  function connCard(prefix, title, conn) {
    const options = (state.meta?.connectors || []).map((item) => `<option value="${esc(item.type)}" ${item.type === (conn.type || "sqlite") ? "selected" : ""}>${esc(item.label)}${item.driver && item.driver !== "内置" ? ` · ${esc(item.driver)}` : ""}</option>`).join("");
    const type = conn.type || "sqlite";
    const passwordHint = conn.password_saved ? "密码已加密保存；留空保持不变，输入新值才会更新" : "连接密码只用于本次连接/保存时加密";
    const uriHint = conn.uri_saved ? "URI 含凭据，已加密保存；留空保持不变，输入新 URI 才会更新" : "MongoDB URI（可选）";
    return `<div class="conn-card" id="conn-${prefix}" data-conn-prefix="${prefix}">
      <div class="conn-card-head"><span class="badge ok"><i></i>${prefix === "source" ? "源" : "目标"}</span><strong>${esc(title)}</strong><span class="badge neutral" data-conn-kind>${esc(typeLabel(type))}</span></div>
      <div class="conn-card-body"><div class="field-grid">
        <div class="field span-2"><label>数据库类型</label><select class="select" data-conn-type>${options}</select></div>
        ${connField(prefix, "path", "数据库文件", connInput(prefix, "path", conn, "data/demo/source.db"), "SQLite 文件路径，相对项目根目录或绝对路径")}
        ${connField(prefix, "uri", "MongoDB URI（可选）", connInput(prefix, "uri", conn, conn.uri_saved ? "已保存，留空保持不变" : "mongodb://user:pass@host:27017/?authSource=admin"), uriHint)}
        ${connField(prefix, "host", "主机", connInput(prefix, "host", conn, "127.0.0.1"))}
        ${connField(prefix, "port", "端口", connInput(prefix, "port", conn, PORT_HINTS[type] || ""))}
        ${connField(prefix, "user", "用户名", connInput(prefix, "user", conn, "readonly_user"))}
        ${connField(prefix, "password", "密码", connInput(prefix, "password", conn, conn.password_saved ? "已保存，留空保持不变" : "••••••••", "password"), passwordHint)}
        ${connField(prefix, "database", "数据库名", connInput(prefix, "database", conn, type === "oracle" ? "FREEPDB1" : ""))}
        ${connField(prefix, "schema", "Schema", connInput(prefix, "schema", conn, type === "mssql" ? "dbo" : "public"))}
        ${connField(prefix, "auth_source", "认证库 AuthSource", connInput(prefix, "auth_source", conn, "admin"))}
        ${connField(prefix, "query_timeout", "查询超时（秒）", connInput(prefix, "query_timeout", conn, "120", "number"))}
        ${connField(prefix, "sslmode", "SSL 模式", `<select class="select" data-conn="sslmode">${["", "disable", "require", "verify-ca", "verify-full"].map((value) => `<option value="${value}" ${value === (conn.sslmode || "") ? "selected" : ""}>${value || "默认"}</option>`).join("")}</select>`)}
        ${connField(prefix, "ssl_ca", "SSL CA 文件", connInput(prefix, "ssl_ca", conn, "/path/to/ca.pem"))}
      </div>
      <div class="conn-tools"><button class="btn small" data-conn-test>测试连接</button><button class="btn small" data-conn-detect>自动检测数据库</button><span class="spinner hidden" data-conn-spinner></span></div>
      <div class="conn-status" data-conn-status></div>
      </div></div>`;
  }

  function editorTableFromConfig(table) {
    const config = normalizeTableConfig(table);
    return {
      name: table.name, columns: [], primary_key: config.pk || [], row_estimate: null,
      selected: true, config,
    };
  }

  async function renderEditor(jobId) {
    if (!state.meta) state.meta = await api("/api/meta");
    versionLabel.textContent = `v${state.meta.version}`;
    let job = null;
    if (jobId) {
      job = await api(`/api/jobs/${encodeURIComponent(jobId)}`);
    }
    const config = job?.config || {
      name: "", source: { type: "sqlite", path: "" }, target: { type: "sqlite", path: "" },
      options: JSON.parse(JSON.stringify(DEFAULT_OPTIONS)), tables: [],
    };
    const tables = (config.tables || []).map(editorTableFromConfig);
    state.editor = {
      jobId: job?.id || null, job, name: config.name || "", source: config.source || { type: "sqlite" },
      target: config.target || { type: "sqlite" }, options: { ...DEFAULT_OPTIONS, ...(config.options || {}) }, tables,
    };
    const e = state.editor;
    view.innerHTML = `
      <div class="page-head">
        <div><div class="page-kicker">${jobId ? "EDIT AUDIT JOB" : "NEW AUDIT JOB"}</div><h1>${jobId ? "编辑审计任务" : "新建审计任务"}</h1>
          <p class="page-sub">配置连接、自动检测数据库、发现表并逐表设置检查策略。所有连接默认只读。</p></div>
        <div class="page-actions"><button class="btn" data-back>返回</button><button class="btn primary" data-save>保存任务</button></div>
      </div>
      <div class="card" style="margin-bottom:14px"><div class="card-body">
        <div class="field-grid"><div class="field"><label>任务名称</label><input class="input" id="job-name" value="${esc(e.name)}" placeholder="例如：订单库 v2 迁移验收"></div>
        <div class="field"><label>审计模式</label><div class="hint-box" style="padding:9px 11px">只读审计 · 不修改源库/目标库 · 支持异构字段映射</div></div></div>
      </div></div>
      <div class="conn-grid" style="margin-bottom:14px">${connCard("source", "源库", e.source)}${connCard("target", "目标库", e.target)}</div>
      <div class="card" style="margin-bottom:14px">
        <div class="card-head"><div class="section-title"><i class="dot"></i>审计表</div><span class="dim spacer" data-table-count></span></div>
        <div class="card-body">
          <div class="toolbar"><button class="btn" data-discover>从源库发现表</button><button class="btn" data-select-all>全选</button><button class="btn" data-select-none>全不选</button><button class="btn" data-add-table>手动添加</button><span class="dim" style="font-size:10px">勾选表后配置主键、检查项、分区和字段映射</span></div>
          <div id="table-list"></div>
        </div>
      </div>
      <div class="card" style="margin-bottom:18px"><div class="card-head"><div class="section-title">高级选项</div></div><div class="card-body"><div class="field-grid">
        <div class="field"><label>差异样本上限</label><input class="input" type="number" data-opt="sample_limit" value="${esc(e.options.sample_limit)}" min="1" max="500"></div>
        <div class="field"><label>逐行比对内存阈值</label><input class="input" type="number" data-opt="diff_max_rows" value="${esc(e.options.diff_max_rows)}" min="100"></div>
        <div class="field"><label>表并行度（1–8）</label><input class="input" type="number" data-opt="parallel_tables" value="${esc(e.options.parallel_tables || 1)}" min="1" max="8"><span class="hint">每个 worker 使用独立的源/目标连接；默认 1，稳定优先</span></div>
        <div class="field"><label>执行失败重试次数（0–3）</label><input class="input" type="number" data-opt="retries" value="${esc(e.options.retries || 0)}" min="0" max="3"><span class="hint">仅对执行异常重试；数据失败不重试</span></div>
        <div class="field"><label>忽略表（通配符，逗号分隔）</label><input class="input" data-opt="ignore_tables" value="${esc((e.options.ignore_tables || []).join(", "))}" placeholder="*_staging, *_tmp"></div>
        <div class="field"><label>敏感字段</label><label class="check-option"><input type="checkbox" data-opt="redact" ${e.options.redact ? "checked" : ""}> 脱敏展示敏感字段</label><label class="check-option"><input type="checkbox" data-opt="inventory" ${e.options.inventory ? "checked" : ""}> 核对全库表清单</label></div>
      </div></div></div>
      <div class="form-actions"><button class="btn" data-back>取消</button><button class="btn primary" data-save>保存任务</button></div>`;

    $$("[data-back]", view).forEach((b) => { b.onclick = () => go("#/jobs"); });
    $$("[data-save]", view).forEach((b) => { b.onclick = (event) => saveEditor(event.currentTarget); });
    $$("[data-conn-prefix]", view).forEach((card) => bindConn(card.dataset.connPrefix));
    $("[data-discover]", view).onclick = (event) => discoverTables(event.currentTarget);
    $("[data-select-all]", view).onclick = () => { e.tables.forEach((t) => { t.selected = true; }); renderTables(); };
    $("[data-select-none]", view).onclick = () => { e.tables.forEach((t) => { t.selected = false; }); renderTables(); };
    $("[data-add-table]", view).onclick = addManualTable;
    renderTables();
  }

  function bindConn(prefix) {
    const card = document.getElementById(`conn-${prefix}`);
    if (!card) return;
    const typeSelect = $("[data-conn-type]", card);
    typeSelect.onchange = () => { const type = typeSelect.value; const port = $('[data-conn="port"]', card); if (port && !port.value) port.value = PORT_HINTS[type] || ""; syncConn(prefix); };
    $("[data-conn-test]", card).onclick = (event) => testConnection(prefix, event.currentTarget);
    $("[data-conn-detect]", card).onclick = (event) => detectConnection(prefix, event.currentTarget);
    syncConn(prefix);
  }

  function syncConn(prefix) {
    const card = document.getElementById(`conn-${prefix}`);
    if (!card) return;
    const type = $("[data-conn-type]", card).value;
    const network = NETWORK_TYPES.has(type);
    const schema = SCHEMA_TYPES.has(type);
    $("[data-conn-kind]", card).textContent = typeLabel(type);
    $$("[data-conn-field]", card).forEach((field) => {
      const key = field.dataset.connField;
      let show = true;
      if (key === "path") show = type === "sqlite";
      else if (key === "uri" || key === "auth_source") show = type === "mongodb";
      else if (key === "schema") show = schema;
      else if (["host", "port", "user", "password", "database", "query_timeout", "sslmode", "ssl_ca"].includes(key)) show = network;
      field.hidden = !show;
    });
    const dbLabel = $('[data-conn-field="database"] label', card);
    if (dbLabel) dbLabel.textContent = type === "oracle" ? "服务名 / 数据库" : (type === "dameng" ? "数据库（可选）" : "数据库名");
    const port = $('[data-conn="port"]', card);
    if (port) port.placeholder = PORT_HINTS[type] || "";
  }

  function connFromDom(prefix) {
    const card = document.getElementById(`conn-${prefix}`);
    const conn = { type: $("[data-conn-type]", card).value };
    $$("[data-conn]", card).forEach((input) => {
      if (input === $("[data-conn-type]", card)) return;
      const field = input.closest("[data-conn-field]");
      if (field && field.hidden) return;
      const key = input.dataset.conn;
      let value = input.value;
      if (typeof value === "string") value = value.trim();
      if (value === "") return;
      if (key === "port" || key === "query_timeout") value = Number(value);
      conn[key] = value;
    });
    if (conn.type === "postgres" || conn.type === "opengauss") conn.schema = conn.schema || "public";
    if (conn.type === "mssql") conn.schema = conn.schema || "dbo";
    return conn;
  }

  function fillConn(prefix, conn) {
    const card = document.getElementById(`conn-${prefix}`);
    if (!card) return;
    if (conn.type) $("[data-conn-type]", card).value = conn.type;
    $$("[data-conn]", card).forEach((input) => {
      const key = input.dataset.conn;
      if (key === "type" || !(key in conn)) return;
      input.value = conn[key] ?? "";
    });
    syncConn(prefix);
  }

  function setConnStatus(prefix, message, kind = "") {
    const node = $(`[data-conn-status]`, document.getElementById(`conn-${prefix}`));
    if (node) { node.textContent = message; node.className = "conn-status " + kind; }
  }

  function bilingualFailure(zh, en, detail = "") {
    return "连接失败 / Connection failed\n中文：" + zh + "\nEnglish: " + en + (detail ? "\n详情 / Detail: " + detail : "");
  }

  async function testConnection(prefix, button) {
    const conn = connFromDom(prefix);
    button.disabled = true;
    setConnStatus(prefix, "连接中…");
    const spinner = $(`[data-conn-spinner]`, document.getElementById(`conn-${prefix}`));
    if (spinner) spinner.classList.remove("hidden");
    try {
      const result = await api("/api/connections/test", { method: "POST", body: { connection: conn } });
      if (result.ok) setConnStatus(prefix, `连接成功 · ${result.version || ""} · ${result.tables ?? "—"} 张表 · ${result.elapsed_ms || 0}ms`, "ok");
      else {
        const text = bilingualFailure(
          result.error_zh || "连接失败：请查看原始错误并检查连接参数、网络和账号权限。",
          result.error_en || "Connection failed: review the raw error and verify settings, network, and privileges.",
          result.error || "",
        );
        setConnStatus(prefix, text, "bad");
        toast("连接失败 / Connection failed\n" + (result.error_zh || "") + "\n" + (result.error_en || ""), true);
      }
    } catch (error) {
      setConnStatus(prefix, bilingualFailure(
        "请求未能完成：" + error.message,
        "The request could not be completed: " + error.message,
      ), "bad");
      toast("连接失败 / Connection failed\n" + error.message, true);
    }
    finally { button.disabled = false; if (spinner) spinner.classList.add("hidden"); }
  }

  async function detectConnection(prefix, button) {
    const initial = connFromDom(prefix);
    const mongoUri = initial.type === "mongodb" && initial.uri;
    const hasCredentials = Boolean((initial.user && initial.password) || mongoUri);
    const needsPrompt = (initial.type === "sqlite" && !initial.path) || (!hasCredentials && !mongoUri && initial.type !== "sqlite");
    if (needsPrompt) {
      openScanPrompt(prefix, button, initial);
      return;
    }
    await performDetect(prefix, button, initial);
  }

  function openScanPrompt(prefix, button, initial) {
    const kind = initial.type || "sqlite";
    const network = NETWORK_TYPES.has(kind);
    openModal({
      title: "扫描数据库主机",
      body: `<div class="field-grid">
        <div class="field"><label>主机地址 / IP</label><input class="input" id="scan-host" value="${esc(initial.host || "127.0.0.1")}" placeholder="192.168.0.11" autocomplete="off"></div>
        <div class="field"><label>端口（可留空自动扫描）</label><input class="input" id="scan-port" type="number" value="${esc(initial.port || "")}" placeholder="自动扫描常见端口"></div>
        <div class="field"><label>用户名</label><input class="input" id="scan-user" value="${esc(initial.user || "")}" placeholder="readonly_user" autocomplete="off"></div>
        <div class="field"><label>密码</label><input class="input" id="scan-password" type="password" value="${esc(initial.password || "")}" autocomplete="off"></div>
        <div class="field"><label>数据库名 / Oracle 服务名</label><input class="input" id="scan-database" value="${esc(initial.database || "")}" placeholder="Oracle 如 FREEPDB1"></div>
        <div class="field"><label>Schema（可选）</label><input class="input" id="scan-schema" value="${esc(initial.schema || "")}" placeholder="public / dbo"></div>
      </div>
      <div class="hint-box" style="margin-top:11px">自动检测会先扫描端口，再用这里的用户名/密码尝试认证。<b>只有绿色“已认证”才代表凭据可用</b>；如果暂时没有凭据，也可以先“仅扫描端口”，之后再测试。</div>`,
      footer: `<button class="btn" data-close-modal>取消</button><button class="btn" data-scan-only>仅扫描端口</button><button class="btn primary" data-scan-auth>带凭据检测</button>`,
    });
    $("#scan-host").focus();
    const collect = () => {
      const update = { ...initial, host: $("#scan-host").value.trim() || "127.0.0.1" };
      const port = $("#scan-port").value.trim();
      if (port) update.port = Number(port); else delete update.port;
      for (const [key, id] of [["user","scan-user"],["password","scan-password"],["database","scan-database"],["schema","scan-schema"]]) {
        const value = $(`#${id}`).value.trim();
        if (value) update[key] = value; else delete update[key];
      }
      return update;
    };
    $("[data-scan-only]").onclick = async () => {
      const update = collect();
      delete update.user; delete update.password; delete update.database; delete update.schema;
      fillConn(prefix, update);
      closeModal();
      await performDetect(prefix, button, update);
    };
    $("[data-scan-auth]").onclick = async () => {
      const update = collect();
      fillConn(prefix, update);
      closeModal();
      await performDetect(prefix, button, update);
    };
  }

  async function performDetect(prefix, button, conn) {
    state.scanConnections[prefix] = { ...conn };
    button.disabled = true;
    setConnStatus(prefix, "正在扫描端口并识别数据库…");
    const spinner = $(`[data-conn-spinner]`, document.getElementById(`conn-${prefix}`));
    if (spinner) spinner.classList.remove("hidden");
    try {
      const result = await api("/api/connections/detect", { method: "POST", body: { connection: conn } });
      showDetectResult(prefix, result);
      setConnStatus(prefix, result.candidates?.some((c) => c.ok) ? "检测到可用数据库" : "扫描完成", result.candidates?.some((c) => c.ok) ? "ok" : "");
    } catch (error) {
      setConnStatus(prefix, "检测失败 / Detection failed\n中文：" + error.message + "\nEnglish: Detection request failed: " + error.message, "bad");
    }
    finally { button.disabled = false; if (spinner) spinner.classList.add("hidden"); }
  }

  function showDetectResult(prefix, result) {
    const candidates = result.candidates || [];
    const openPorts = result.open_ports || [];
    const credentials = Boolean(result.credentials_supplied);
    const rows = candidates.map((candidate, index) => {
      let status;
      let detail;
      if (candidate.ok) {
        status = `<span class="badge ok"><i></i>已认证</span>`;
        detail = candidate.version || "已连接";
      } else if (candidate.port_open === false) {
        status = `<span class="badge skip"><i></i>不可达</span>`;
        detail = `${candidate.error_zh || "端口未开放或主机不可达。"}\n${candidate.error_en || "Port closed or host unreachable."}`;
      } else if (!credentials) {
        status = `<span class="badge warn"><i></i>待认证</span>`;
        detail = "端口开放，未提供用户名/密码\nPort is open; no username/password supplied.";
      } else {
        status = `<span class="badge fail"><i></i>认证失败</span>`;
        const zh = candidate.error_zh || "用户名、密码或数据库不匹配。";
        const en = candidate.error_en || "Authentication failed; check the username, password, or database.";
        detail = `${zh}\n${en}`;
      }
      return `<tr>
      <td class="strong">${esc(candidate.label || typeLabel(candidate.type))}</td>
      <td class="mono">${esc(candidate.port || "—")}</td>
      <td>${status}</td>
      <td class="mid">${esc(detail)}</td>
      <td class="right mid">${fmtDuration(candidate.elapsed_ms)}</td>
      <td class="right"><button class="btn small ${candidate.ok ? "primary" : ""}" data-use-candidate="${index}">使用</button></td>
    </tr>`;
    }).join("");
    openModal({
      title: "自动检测数据库",
      body: `<div class="hint-box" style="margin-bottom:12px">扫描 ${esc(result.host || "127.0.0.1")} 的常见数据库端口，并用当前凭据尝试识别类型/版本。${credentials ? "已带凭据探测；红色表示认证失败。" : "本次<strong>没有提供凭据</strong>，黄色“待认证”只代表端口开放，填入用户名/密码后再测试。"}</div>
        <div style="display:flex;gap:7px;flex-wrap:wrap;margin-bottom:13px">${openPorts.length ? openPorts.map((port) => `<span class="detect-port"><i></i>${esc(port)}</span>`).join("") : (candidates.length === 1 && candidates[0].type === "sqlite" ? `<span class="detect-port"><i></i>本地 SQLite 文件</span>` : `<span class="dim">没有发现开放端口</span>`)}</div>
        ${rows ? `<div class="table-wrap"><table><thead><tr><th>类型</th><th>端口</th><th>状态</th><th>版本 / 错误</th><th class="right">耗时</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>` : `<div class="empty"><strong>没有识别到数据库</strong>检查主机、端口和网络，或手动填写连接信息。</div>`}
        <div class="hint-box" style="margin-top:12px">支持自动识别：MySQL、PostgreSQL、openGauss、Oracle、SQL Server、达梦、MongoDB；SQLite 直接读取文件。</div>`,
    });
    $$("[data-use-candidate]").forEach((button) => {
      button.onclick = () => {
        const candidate = candidates[Number(button.dataset.useCandidate)];
        const scanned = state.scanConnections[prefix] || {};
        const current = { ...connFromDom(prefix), ...scanned };
        const updated = { ...current, type: candidate.type };
        if (candidate.port) updated.port = candidate.port;
        if (result.host) updated.host = result.host;
        delete state.scanConnections[prefix];
        fillConn(prefix, updated);
        closeModal();
        const missing = candidate.type !== "sqlite" && !updated.uri && (!updated.user || !updated.password);
        if (missing) {
          setConnStatus(prefix, "已填入类型/主机/端口，请补充用户名、密码和数据库后测试", "bad");
          toast("已选择 " + (candidate.label || candidate.type) + "，请补充登录凭据后再测试连接", true);
        } else {
          toast("已选择 " + (candidate.label || candidate.type) + "，可继续测试或发现表");
        }
      };
    });
  }

  function renderTables() {
    const e = state.editor;
    if (!e) return;
    const list = document.getElementById("table-list");
    const count = $("[data-table-count]", view);
    if (count) count.textContent = `已选择 ${e.tables.filter((t) => t.selected).length} / ${e.tables.length} 张表`;
    if (!list) return;
    if (!e.tables.length) {
      list.innerHTML = `<div class="empty"><strong>还没有表</strong>点击「从源库发现表」读取表结构，或手动添加。</div>`;
      return;
    }
    list.innerHTML = `<div class="table-list">${e.tables.map((table, index) => `<div class="table-line" data-table-index="${index}">
      <input type="checkbox" ${table.selected ? "checked" : ""} data-table-check="${index}">
      <div class="table-name"><strong>${esc(table.name)}</strong><small>${table.columns?.length ? `${table.columns.length} 列` : "未发现列"}${table.primary_key?.length ? ` · PK ${esc(table.primary_key.join(", "))}` : ""}${table.row_estimate !== null && table.row_estimate !== undefined ? ` · 约 ${fmtInt(table.row_estimate)} 行` : ""}</small></div>
      <span class="badge neutral">${table.config.checks?.length || 0} 项检查</span>
      <button class="btn small" data-table-config="${index}">配置检查项</button>
    </div>`).join("")}</div>`;
    $$("[data-table-check]", list).forEach((checkbox) => {
      checkbox.onchange = () => { e.tables[Number(checkbox.dataset.tableCheck)].selected = checkbox.checked; renderTables(); };
    });
    $$("[data-table-config]", list).forEach((button) => { button.onclick = () => configureTable(Number(button.dataset.tableConfig)); });
  }

  async function discoverTables(button) {
    const source = connFromDom("source");
    button.disabled = true;
    button.innerHTML = `<span class="spinner"></span> 发现中…`;
    try {
      const result = await api("/api/discover", { method: "POST", body: { connection: source } });
      const existing = new Map(state.editor.tables.map((table) => [table.name, table]));
      state.editor.tables = (result.tables || []).map((table) => {
        const old = existing.get(table.name);
        if (old) {
          old.columns = table.columns || [];
          old.primary_key = table.primary_key || old.primary_key || [];
          old.row_estimate = table.row_estimate;
          return old;
        }
        return {
          name: table.name, columns: table.columns || [], primary_key: table.primary_key || [],
          row_estimate: table.row_estimate, selected: false,
          config: defaultTableConfig(table.columns || [], table.primary_key || []),
        };
      });
      renderTables();
      toast(`已发现 ${result.tables?.length || 0} 张表${result.truncated ? "（已截断）" : ""}`);
    } catch (error) { toast(error.message, true); }
    finally { button.disabled = false; button.textContent = "从源库发现表"; }
  }

  function addManualTable() {
    openModal({
      title: "手动添加表", body: `<div class="field"><label>表名</label><input class="input" id="manual-table" placeholder="schema.table 或集合名"></div>`,
      footer: `<button class="btn" data-close-modal>取消</button><button class="btn primary" data-add-confirm>添加</button>`,
    });
    $("[data-add-confirm]").onclick = () => {
      const name = $("#manual-table").value.trim();
      if (!name) return toast("请输入表名", true);
      if (state.editor.tables.some((t) => t.name === name)) return toast("表已存在", true);
      state.editor.tables.push({ name, columns: [], primary_key: [], row_estimate: null, selected: true, config: defaultTableConfig([], []) });
      closeModal(); renderTables();
    };
  }

  function configureTable(index) {
    const table = state.editor.tables[index];
    if (!table) return;
    const config = normalizeTableConfig(table.config);
    const checks = tableChecks();
    const selectedChecks = new Set(config.checks.length ? config.checks : checks.filter((c) => c.id !== "partition").map((c) => c.id));
    const checkGrid = checks.map((check) => `<label class="check-option"><input type="checkbox" value="${esc(check.id)}" ${selectedChecks.has(check.id) ? "checked" : ""} data-check-id="${esc(check.id)}"> ${esc(check.name)}</label>`).join("");
    const unique = (config.unique_keys || []).map((group) => group.join(", ")).join("; ");
    const mapping = Object.entries(config.column_map || {}).map(([left, right]) => `${left}=${right}`).join("; ");
    openModal({
      title: `检查配置 · ${table.name}`, wide: true,
      body: `<div class="field-grid">
        <div class="field"><label>主键（逗号分隔）</label><input class="input" id="cfg-pk" value="${esc((config.pk || []).join(", "))}" placeholder="id"></div>
        <div class="field"><label>忽略列</label><input class="input" id="cfg-ignore" value="${esc((config.ignore_columns || []).join(", "))}" placeholder="updated_at"></div>
        <div class="field"><label>业务唯一键（分号分组）</label><input class="input" id="cfg-unique" value="${esc(unique)}" placeholder="email; tenant_id, order_no"></div>
        <div class="field"><label>字段映射（源=目标，分号分隔）</label><input class="input" id="cfg-map" value="${esc(mapping)}" placeholder="_id=id; name=full_name"></div>
        <div class="field"><label>行数容差（行 / %）</label><div style="display:flex;gap:7px"><input class="input" id="cfg-tol-abs" type="number" min="0" value="${esc(config.tolerance.abs)}"><input class="input" id="cfg-tol-pct" type="number" min="0" step="0.001" value="${esc(config.tolerance.pct)}"></div></div>
        <div class="field"><label>分区列</label><input class="input" id="cfg-partition" value="${esc(config.partition.column || "")}" placeholder="created_at"></div>
        <div class="field"><label>分区粒度</label><select class="select" id="cfg-grain">${[["day","按天"],["week","按周"],["month","按月"],["year","按年"],["value","按原值"]].map(([v,l]) => `<option value="${v}" ${config.partition.grain === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
        <div class="field span-2"><label>外键关系 JSON</label><textarea class="textarea" id="cfg-relations" rows="5">${esc(JSON.stringify(config.relations || [], null, 2))}</textarea></div>
        <div class="field span-2"><label>检查项</label><div class="checks-grid">${checkGrid}</div></div>
      </div>`,
      footer: `<button class="btn" data-close-modal>取消</button><button class="btn primary" data-cfg-save>保存配置</button>`,
    });
    $("[data-cfg-save]").onclick = () => {
      let relations;
      try { relations = JSON.parse($("#cfg-relations").value || "[]"); if (!Array.isArray(relations)) throw new Error("外键关系必须是数组"); }
      catch (error) { return toast(`外键关系 JSON 无效：${error.message}`, true); }
      const partition = $("#cfg-partition").value.trim();
      table.config = {
        pk: splitList($("#cfg-pk").value), ignore_columns: splitList($("#cfg-ignore").value),
        unique_keys: splitGroups($("#cfg-unique").value), column_map: splitMap($("#cfg-map").value),
        checks: $$("[data-check-id]").filter((c) => c.checked).map((c) => c.dataset.checkId),
        tolerance: { abs: Number($("#cfg-tol-abs").value || 0), pct: Number($("#cfg-tol-pct").value || 0) },
        partition: { column: partition, grain: $("#cfg-grain").value }, relations,
      };
      closeModal(); renderTables();
    };
  }

  function connectionForSave(prefix) {
    const card = connFromDom(prefix);
    const scanned = state.scanConnections[prefix] || {};
    return { ...scanned, ...card };
  }

  function validateConnection(prefix, conn) {
    const label = prefix === "source" ? "源库" : "目标库";
    const kind = conn.type || "sqlite";
    const missing = [];
    if (kind === "sqlite") {
      if (!conn.path) missing.push("path");
    } else if (kind === "mongodb") {
      if (!conn.database) missing.push("database");
      if (!conn.uri && !conn.host) missing.push("host / uri");
    } else if (kind === "oracle") {
      if (!conn.dsn && !conn.host) missing.push("host / dsn");
      if (!conn.user) missing.push("user");
      if (!conn.dsn && !conn.service_name && !conn.database) missing.push("service_name / database");
    } else {
      if (!conn.host) missing.push("host");
      if (!conn.database) missing.push("database");
      if (!conn.user) missing.push("user");
    }
    if (missing.length) {
      const message = label + "（" + kind + "）缺少 " + missing.join("、");
      toast(message, true);
      const card = document.getElementById("conn-" + prefix);
      if (card) {
        const key = missing.includes("host") ? "host" : (missing.includes("path") ? "path" : (missing.includes("database") ? "database" : "user"));
        const input = card.querySelector('[data-conn="' + key + '"]');
        if (input) { input.focus(); input.scrollIntoView({ behavior: "smooth", block: "center" }); }
      }
      return false;
    }
    return true;
  }

  async function saveEditor(button) {
    const e = state.editor;
    syncConn("source");
    syncConn("target");
    const name = $("#job-name").value.trim();
    if (!name) return toast("请填写任务名称", true);
    const selected = e.tables.filter((table) => table.selected);
    if (!selected.length) return toast("请至少选择一张审计表", true);
    if (selected.some((table) => !table.config.checks?.length)) return toast("存在未选择检查项的表", true);
    const options = {
      sample_limit: Number($('[data-opt="sample_limit"]', view).value || 50),
      diff_max_rows: Number($('[data-opt="diff_max_rows"]', view).value || 50000),
      parallel_tables: Math.max(1, Math.min(8, Number($('[data-opt="parallel_tables"]', view).value || 1))),
      retries: Math.max(0, Math.min(3, Number($('[data-opt="retries"]', view).value || 0))),
      redact: $('[data-opt="redact"]', view).checked,
      inventory: $('[data-opt="inventory"]', view).checked,
      ignore_tables: splitList($('[data-opt="ignore_tables"]', view).value),
    };
    const tables = selected.map((table) => {
      const config = table.config;
      const item = {
        name: table.name, pk: config.pk || [], ignore_columns: config.ignore_columns || [],
        unique_keys: config.unique_keys || [], column_map: config.column_map || {},
        checks: config.checks || [], tolerance: config.tolerance || { abs: 0, pct: 0 },
        relations: config.relations || [], check_pk: true,
      };
      if (config.partition?.column) item.partition = { column: config.partition.column, grain: config.partition.grain || "day" };
      return item;
    });
    const source = connectionForSave("source");
    const target = connectionForSave("target");
    if (!validateConnection("source", source) || !validateConnection("target", target)) return;
    const payload = { name, source, target, options, tables };
    button.disabled = true;
    try {
      const path = e.jobId ? `/api/jobs/${encodeURIComponent(e.jobId)}` : "/api/jobs";
      await api(path, { method: e.jobId ? "PUT" : "POST", body: { config: payload } });
      toast("任务已保存");
      go("#/jobs");
    } catch (error) {
      button.disabled = false;
      showApiError(error, "保存任务失败");
    }
  }

  // ================================================================ 启动
  async function boot() {
    updateOnline();
    btnNew.onclick = () => go("#/jobs/new");
    btnRefresh.onclick = () => route();
    $$("[data-nav]").forEach((button) => { button.onclick = () => go(`#/${button.dataset.nav}`); });
    try {
      state.meta = await api("/api/meta");
      versionLabel.textContent = `v${state.meta.version}`;
    } catch (error) {
      toast("无法连接本机审计服务", true);
    }
    window.addEventListener("hashchange", route);
    await route();
  }

  boot();
})();
