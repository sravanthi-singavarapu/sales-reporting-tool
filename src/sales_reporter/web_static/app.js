"use strict";

let csrfToken = "";
let selectedFiles = [];
let cleanedOrdersCache = [];

const $ = (id) => document.getElementById(id);

function setBanner(el, message, type) {
  if (!message) {
    el.classList.add("hidden");
    el.textContent = "";
    return;
  }
  el.textContent = message;
  el.className = `alert ${type === "error" ? "alert-error" : "alert-success"}`;
}

function showLogin() {
  $("login-view").classList.remove("hidden");
  $("app-view").classList.add("hidden");
  $("password").value = "";
}

function showApp(username) {
  $("login-view").classList.add("hidden");
  $("app-view").classList.remove("hidden");
  $("user-badge").textContent = username || "admin";
}

function formatCurrency(val) {
  const num = Number(val);
  if (Number.isNaN(num)) return String(val ?? "0.00");
  return "$" + num.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function renderKpis(overall) {
  const grid = $("kpi-grid");
  grid.textContent = "";

  const cards = [
    { label: "Net Sales", value: formatCurrency(overall.net_sales), sub: "Revenue orders only", cls: "ok" },
    { label: "Gross Sales", value: formatCurrency(overall.gross_sales), sub: `${overall.total_units_sold || 0} units sold` },
    { label: "Discounts", value: formatCurrency(overall.discounts), sub: `Avg order: ${formatCurrency(overall.average_order_value)}` },
    { label: "Revenue Orders", value: overall.revenue_orders ?? "0", sub: `${overall.completed_orders || 0} completed, ${overall.pending_orders || 0} pending` },
    { label: "Cancelled Excluded", value: overall.cancelled_orders ?? "0", sub: "Always excluded", cls: "warn" },
    { label: "Returned Orders", value: overall.returned_orders ?? "0", sub: `Ref: ${formatCurrency(overall.returned_net_sales_reference)} (${overall.returned_policy || "exclude"})` },
    { label: "Duplicates Skipped", value: overall.duplicate_orders_skipped ?? "0", sub: "Not double-counted", cls: Number(overall.duplicate_orders_skipped) > 0 ? "warn" : "" },
    { label: "Invalid Rows", value: overall.invalid_rows_reported ?? "0", sub: "Reported in error CSV", cls: Number(overall.invalid_rows_reported) > 0 ? "bad" : "ok" },
    { label: "Reconciled", value: String(overall.reconciled || "no").toUpperCase(), sub: "Day/Month/Cat/Prod", cls: overall.reconciled === "yes" ? "ok" : "bad" },
  ];

  for (const c of cards) {
    const card = document.createElement("div");
    card.className = "kpi-card";

    const label = document.createElement("div");
    label.className = "kpi-label";
    label.textContent = c.label;

    const value = document.createElement("div");
    value.className = `kpi-value ${c.cls || ""}`;
    value.textContent = String(c.value);

    const sub = document.createElement("div");
    sub.className = "kpi-sub";
    sub.textContent = c.sub;

    card.appendChild(label);
    card.appendChild(value);
    card.appendChild(sub);
    grid.appendChild(card);
  }
}

function renderTable(containerId, rows, wrapCols = []) {
  const wrap = $(containerId);
  wrap.textContent = "";
  if (!rows || rows.length === 0) {
    const empty = document.createElement("p");
    empty.className = "muted small";
    empty.textContent = "No records to display.";
    wrap.appendChild(empty);
    return;
  }

  const cols = Object.keys(rows[0]);
  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  for (const col of cols) {
    const th = document.createElement("th");
    th.textContent = col.replace(/_/g, " ");
    headRow.appendChild(th);
  }
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  const wrapSet = new Set(wrapCols);
  for (const r of rows) {
    const tr = document.createElement("tr");
    for (const col of cols) {
      const td = document.createElement("td");
      if (wrapSet.has(col)) td.className = "wrap-cell";
      td.textContent = r[col] ?? "";
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  wrap.appendChild(table);
}

function renderDownloads(files) {
  const grid = $("downloads-grid");
  grid.textContent = "";
  for (const name of files || []) {
    const link = document.createElement("a");
    link.className = "download-item";
    link.href = `/api/files/${encodeURIComponent(name)}`;
    link.setAttribute("download", name);

    const spanName = document.createElement("span");
    spanName.textContent = name;

    const ext = name.includes(".") ? name.split(".").pop() : "file";
    const tag = document.createElement("span");
    tag.className = "download-tag";
    tag.textContent = ext;

    link.appendChild(spanName);
    link.appendChild(tag);
    grid.appendChild(link);
  }
}

function applyReport(data) {
  if (!data || !data.has_report) {
    $("source-label").textContent = "No report generated yet. Upload CSV files or run sample data.";
    return;
  }

  $("source-label").textContent = `Source: ${data.source_label}`;
  renderKpis(data.overall || {});

  const bust = Date.now();
  if (data.has_monthly_chart) {
    $("chart-monthly").src = `/api/files/chart_monthly_sales.png?inline=1&t=${bust}`;
    $("chart-monthly").classList.remove("hidden");
    $("chart-monthly-empty").classList.add("hidden");
  } else {
    $("chart-monthly").classList.add("hidden");
    $("chart-monthly-empty").classList.remove("hidden");
  }

  if (data.has_category_chart) {
    $("chart-category").src = `/api/files/chart_category_contribution.png?inline=1&t=${bust}`;
    $("chart-category").classList.remove("hidden");
    $("chart-category-empty").classList.add("hidden");
  } else {
    $("chart-category").classList.add("hidden");
    $("chart-category-empty").classList.remove("hidden");
  }

  renderTable("pandas-table-wrap", data.pandas_comparison);
  renderTable("top5-table-wrap", data.top_5_products);
  renderTable("month-table-wrap", data.by_month);
  renderTable("category-table-wrap", data.by_category);
  renderTable("product-table-wrap", data.by_product);
  renderTable("day-table-wrap", data.by_day);
  renderTable("errors-table-wrap", data.errors, ["reason", "raw_row"]);
  renderTable("duplicates-table-wrap", data.duplicates, ["raw_row"]);

  cleanedOrdersCache = data.cleaned_orders || [];
  renderFilteredCleaned();
  renderDownloads(data.available_files);
}

function renderFilteredCleaned() {
  const q = ($("cleaned-search").value || "").trim().toLowerCase();
  if (!q) {
    renderTable("cleaned-table-wrap", cleanedOrdersCache);
    return;
  }
  const filtered = cleanedOrdersCache.filter((row) =>
    Object.values(row).some((v) => String(v).toLowerCase().includes(q))
  );
  renderTable("cleaned-table-wrap", filtered);
}

async function fetchReport() {
  const res = await fetch("/api/report", { credentials: "same-origin" });
  if (res.status === 401) {
    showLogin();
    return;
  }
  const data = await res.json();
  applyReport(data);
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || "");
      const idx = result.indexOf(",");
      resolve(idx >= 0 ? result.slice(idx + 1) : result);
    };
    reader.onerror = () => reject(new Error(`Failed to read ${file.name}`));
    reader.readAsDataURL(file);
  });
}

function updateSelectedFiles(fileList) {
  selectedFiles = Array.from(fileList || []);
  if (selectedFiles.length === 0) {
    $("drop-label").textContent = "Drop CSV files here or click to browse (max 5 MB each)";
    $("upload-run-btn").disabled = true;
  } else {
    $("drop-label").textContent = `${selectedFiles.length} file(s) selected: ${selectedFiles.map((f) => f.name).join(", ")}`;
    $("upload-run-btn").disabled = false;
  }
}

async function init() {
  const res = await fetch("/api/session", { credentials: "same-origin" });
  const sess = await res.json();
  if (sess.authenticated) {
    csrfToken = sess.csrf_token;
    showApp(sess.username);
    await fetchReport();
  } else {
    showLogin();
  }
}

$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  setBanner($("login-error"), "", "error");
  const username = $("username").value.trim();
  const password = $("password").value;

  const res = await fetch("/api/login", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  const data = await res.json();
  if (!res.ok) {
    setBanner($("login-error"), data.error || "Sign in failed.", "error");
    return;
  }
  csrfToken = data.csrf_token;
  showApp(data.username);
  await fetchReport();
});

$("logout-btn").addEventListener("click", async () => {
  await fetch("/api/logout", {
    method: "POST",
    credentials: "same-origin",
    headers: { "X-CSRF-Token": csrfToken },
  });
  csrfToken = "";
  showLogin();
});

$("sample-run-btn").addEventListener("click", async () => {
  const banner = $("action-banner");
  setBanner(banner, "", "success");
  $("sample-run-btn").disabled = true;
  try {
    const res = await fetch("/api/run-sample", {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
      },
      body: JSON.stringify({
        date_order: $("date-order").value,
        returned_policy: $("returned-policy").value,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      setBanner(banner, data.error || "Failed to run sample pipeline.", "error");
      return;
    }
    applyReport(data);
    setBanner(banner, "Sample data processed and reconciled successfully.", "success");
  } finally {
    $("sample-run-btn").disabled = false;
  }
});

$("upload-run-btn").addEventListener("click", async () => {
  const banner = $("action-banner");
  setBanner(banner, "", "success");
  if (selectedFiles.length === 0) return;

  $("upload-run-btn").disabled = true;
  try {
    const encoded = [];
    for (const file of selectedFiles) {
      encoded.push({
        name: file.name,
        content_b64: await fileToBase64(file),
      });
    }
    const res = await fetch("/api/upload-and-run", {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
      },
      body: JSON.stringify({
        files: encoded,
        date_order: $("date-order").value,
        returned_policy: $("returned-policy").value,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      setBanner(banner, data.error || "Upload failed.", "error");
      return;
    }
    applyReport(data);
    setBanner(banner, `Processed ${selectedFiles.length} uploaded CSV file(s) successfully.`, "success");
  } catch (err) {
    setBanner(banner, String(err.message || err), "error");
  } finally {
    $("upload-run-btn").disabled = selectedFiles.length === 0;
  }
});

$("csv-input").addEventListener("change", (e) => updateSelectedFiles(e.target.files));

const dropZone = $("drop-zone");
dropZone.addEventListener("dragover", (e) => {
  e.preventDefault();
  dropZone.classList.add("dragover");
});
dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
dropZone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropZone.classList.remove("dragover");
  updateSelectedFiles(e.dataTransfer.files);
});

$("cleaned-search").addEventListener("input", renderFilteredCleaned);

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    $(`tab-${btn.dataset.tab}`).classList.add("active");
  });
});

init();
