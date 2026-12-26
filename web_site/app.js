"use strict";

const $ = (id) => document.getElementById(id);

// --- Exact integer-cent accounting helpers (ROUND_HALF_UP, zero float drift) ---
function centsToStr(cents) {
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  const dollars = Math.floor(abs / 100);
  const rem = String(abs % 100).padStart(2, "0");
  return `${sign}${dollars}.${rem}`;
}

function formatMoney(cents) {
  const num = cents / 100;
  return (cents < 0 ? "-$" : "$") + Math.abs(num).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function parseMoneyToCents(raw, fieldName, defaultZero = false) {
  const text = cleanText(raw);
  if (!text) {
    if (defaultZero) return 0;
    throw new Error(`Missing ${fieldName}`);
  }
  const negParen = text.startsWith("(") && text.endsWith(")");
  let cleaned = text.replace(/[^\d.\-+()]/g, "");
  if (negParen) cleaned = "-" + cleaned.replace(/[()]/g, "");
  const m = cleaned.match(/^([+-]?)(\d+)(?:\.(\d+))?$/);
  if (!m) throw new Error(`Non-numeric ${fieldName}: '${text}'`);

  const sign = m[1] === "-" ? -1 : 1;
  const whole = Number(m[2]);
  const frac = m[3] || "";
  if (!Number.isSafeInteger(whole)) throw new Error(`Out-of-range ${fieldName}: '${text}'`);

  // ROUND_HALF_UP to 2 decimal places
  const two = (frac + "00").slice(0, 2);
  let cents = whole * 100 + Number(two);
  if (frac.length > 2 && Number(frac[2]) >= 5) {
    cents += 1;
  }
  return sign * cents;
}

function parseQuantity(raw) {
  const text = cleanText(raw);
  if (!text) throw new Error("Missing quantity");
  const cleaned = text.replace(/,/g, "");
  if (!/^[+-]?\d+$/.test(cleaned)) {
    if (/^[+-]?\d+\.\d+$/.test(cleaned)) {
      throw new Error(`Quantity must be a whole integer: '${text}'`);
    }
    throw new Error(`Non-numeric quantity: '${text}'`);
  }
  const qty = Number(cleaned);
  if (!Number.isSafeInteger(qty) || qty <= 0) {
    throw new Error(`Quantity must be greater than zero: ${qty}`);
  }
  return qty;
}

// --- Normalization dictionaries matching src/sales_reporter/normalizer.py ---
const COLUMN_ALIASES = {
  order_id: ["order_id", "orderid", "order_no", "order_number", "orderno", "order", "txn_id", "transaction_id"],
  order_date: ["order_date", "orderdate", "date", "txn_date", "txndate", "transaction_date", "sale_date", "purchase_date"],
  product: ["product", "product_name", "productname", "item", "item_name", "itemname", "sku_name", "title"],
  category: ["category", "cat", "dept", "department", "product_category", "item_category", "group"],
  quantity: ["quantity", "qty", "units", "count", "num_items", "item_qty"],
  unit_price: ["unit_price", "unitprice", "price", "item_price", "rate", "unit_cost"],
  discount: ["discount", "disc", "discount_amount", "promo_discount", "rebate", "markdown"],
  order_status: ["order_status", "orderstatus", "status", "state", "fulfillment_status"],
};

const ALIAS_MAP = {};
for (const [canon, aliases] of Object.entries(COLUMN_ALIASES)) {
  for (const a of aliases) ALIAS_MAP[a] = canon;
}

const STATUS_ALIASES = {
  completed: "completed", complete: "completed", paid: "completed", fulfilled: "completed",
  delivered: "completed", shipped: "completed", closed: "completed",
  cancelled: "cancelled", canceled: "cancelled", cancel: "cancelled", void: "cancelled", voided: "cancelled",
  returned: "returned", return: "returned", refunded: "returned", refund: "returned",
  pending: "pending", processing: "pending", open: "pending", awaiting: "pending", "on hold": "pending",
};

const MONTHS = {
  jan: 1, january: 1, feb: 2, february: 2, mar: 3, march: 3, apr: 4, april: 4,
  may: 5, jun: 6, june: 6, jul: 7, july: 7, aug: 8, august: 8,
  sep: 9, sept: 9, september: 9, oct: 10, october: 10, nov: 11, november: 11, dec: 12, december: 12,
};

function cleanText(v) {
  return String(v ?? "").trim().replace(/\s+/g, " ");
}

function normalizeCategory(v) {
  const t = cleanText(v);
  if (!t) return "";
  return t.split(" ").map((p) => (p === "&" ? "&" : p.charAt(0).toUpperCase() + p.slice(1).toLowerCase())).join(" ");
}

function normalizeStatus(v) {
  const t = cleanText(v).toLowerCase();
  if (!t) throw new Error("Missing order_status");
  const s = STATUS_ALIASES[t];
  if (!s) throw new Error(`Unrecognized order_status: '${cleanText(v)}'`);
  return s;
}

function isValidDate(y, m, d) {
  if (y < 1900 || y > 2100 || m < 1 || m > 12 || d < 1 || d > 31) return false;
  const dt = new Date(Date.UTC(y, m - 1, d));
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
}

function fmtDate(y, m, d) {
  return `${String(y).padStart(4, "0")}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

function parseDate(raw, dateOrder = "dmy") {
  const t = cleanText(raw);
  if (!t) throw new Error("Missing order_date");

  // YYYY-MM-DD / YYYY/MM/DD / ISO timestamp
  let m = t.match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T\s].*)?$/);
  if (m) {
    const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])];
    if (isValidDate(y, mo, d)) return fmtDate(y, mo, d);
    throw new Error(`Invalid order_date format: '${t}'`);
  }

  // DD/MM/YYYY or MM/DD/YYYY
  m = t.match(/^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$/);
  if (m) {
    const a = Number(m[1]);
    const b = Number(m[2]);
    const y = Number(m[3]);
    const candidates = dateOrder === "mdy" ? [[y, a, b], [y, b, a]] : [[y, b, a], [y, a, b]];
    for (const [cy, cm, cd] of candidates) {
      if (isValidDate(cy, cm, cd)) return fmtDate(cy, cm, cd);
    }
    throw new Error(`Invalid order_date format: '${t}'`);
  }

  // DD-Mon-YYYY or DD Mon YYYY
  m = t.match(/^(\d{1,2})[-\s]([A-Za-z]+)[-\s](\d{4})$/);
  if (m) {
    const mo = MONTHS[m[2].toLowerCase()];
    const d = Number(m[1]);
    const y = Number(m[3]);
    if (mo && isValidDate(y, mo, d)) return fmtDate(y, mo, d);
    throw new Error(`Invalid order_date format: '${t}'`);
  }

  // Mon DD YYYY or Mon DD, YYYY
  m = t.match(/^([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})$/);
  if (m) {
    const mo = MONTHS[m[1].toLowerCase()];
    const d = Number(m[2]);
    const y = Number(m[3]);
    if (mo && isValidDate(y, mo, d)) return fmtDate(y, mo, d);
    throw new Error(`Invalid order_date format: '${t}'`);
  }

  throw new Error(`Invalid order_date format: '${t}'`);
}

function parseCsvLine(line) {
  const fields = [];
  let cur = "";
  let inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (inQuotes) {
      if (ch === '"') {
        if (line[i + 1] === '"') {
          cur += '"';
          i++;
        } else {
          inQuotes = false;
        }
      } else {
        cur += ch;
      }
    } else if (ch === '"') {
      inQuotes = true;
    } else if (ch === ",") {
      fields.push(cur);
      cur = "";
    } else {
      cur += ch;
    }
  }
  fields.push(cur);
  return fields;
}

function mapHeaders(rawHeaders) {
  const mapping = {};
  for (let i = 0; i < rawHeaders.length; i++) {
    const key = String(rawHeaders[i] || "").replace(/^\uFEFF/, "").trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
    const canon = ALIAS_MAP[key] || ALIAS_MAP[key.replace(/_/g, "")];
    if (canon && !(canon in mapping)) mapping[canon] = i;
  }
  const missing = Object.keys(COLUMN_ALIASES).filter((c) => !(c in mapping));
  return { mapping, missing };
}

// --- Core Client-Side Pipeline ---
function runClientPipeline(files, dateOrder, returnedPolicy) {
  const cleaned = [];
  const errors = [];
  const duplicates = [];
  const seen = new Map();
  let filesProcessed = 0;
  let filesSkipped = 0;

  for (const file of files) {
    const content = String(file.content || "").replace(/^\uFEFF/, "");
    if (!content.trim()) {
      filesSkipped++;
      errors.push({ source_file: file.name, row_number: "FILE", reason: "Empty file (no headers or data rows)", raw_row: "" });
      continue;
    }
    const lines = content.split(/\r?\n/);
    const rawHeaders = parseCsvLine(lines[0]);
    const { mapping, missing } = mapHeaders(rawHeaders);
    if (missing.length > 0) {
      filesSkipped++;
      errors.push({
        source_file: file.name,
        row_number: "HEADER",
        reason: `Missing required columns: ${missing.join(", ")}`,
        raw_row: rawHeaders.join(", "),
      });
      continue;
    }

    filesProcessed++;
    for (let i = 1; i < lines.length; i++) {
      if (!lines[i].trim()) continue;
      const rowNum = i + 1;
      const cells = parseCsvLine(lines[i]);
      const rawObj = {};
      rawHeaders.forEach((h, idx) => { rawObj[h] = cells[idx] ?? ""; });
      const rawJson = JSON.stringify(rawObj);
      const reasons = [];

      if (cells.length > rawHeaders.length) {
        reasons.push(`Unexpected extra column values: ${JSON.stringify(cells.slice(rawHeaders.length))}`);
      }

      const get = (c) => cells[mapping[c]] ?? "";
      const orderId = cleanText(get("order_id"));
      if (!orderId) reasons.push("Missing order_id");

      const product = cleanText(get("product"));
      if (!product) reasons.push("Missing product");

      const category = normalizeCategory(get("category"));
      if (!category) reasons.push("Missing category");

      let orderDate = null;
      try { orderDate = parseDate(get("order_date"), dateOrder); } catch (e) { reasons.push(e.message); }

      let qty = null;
      try { qty = parseQuantity(get("quantity")); } catch (e) { reasons.push(e.message); }

      let unitPriceCents = null;
      try {
        unitPriceCents = parseMoneyToCents(get("unit_price"), "unit_price");
        if (unitPriceCents < 0) reasons.push(`unit_price cannot be negative: ${centsToStr(unitPriceCents)}`);
      } catch (e) { reasons.push(e.message); }

      let discountCents = null;
      try {
        discountCents = parseMoneyToCents(get("discount"), "discount", true);
        if (discountCents < 0) reasons.push(`discount cannot be negative: ${centsToStr(discountCents)}`);
      } catch (e) { reasons.push(e.message); }

      let status = null;
      try { status = normalizeStatus(get("order_status")); } catch (e) { reasons.push(e.message); }

      let grossCents = null;
      let netCents = null;
      if (qty !== null && unitPriceCents !== null && unitPriceCents >= 0 && discountCents !== null && discountCents >= 0) {
        grossCents = qty * unitPriceCents;
        if (discountCents > grossCents) {
          reasons.push(`discount (${centsToStr(discountCents)}) exceeds gross_sales (${centsToStr(grossCents)})`);
        } else {
          netCents = grossCents - discountCents;
        }
      }

      if (reasons.length > 0) {
        errors.push({ source_file: file.name, row_number: String(rowNum), reason: reasons.join("; "), raw_row: rawJson });
        continue;
      }

      if (seen.has(orderId)) {
        const kept = seen.get(orderId);
        duplicates.push({
          order_id: orderId,
          source_file: file.name,
          row_number: String(rowNum),
          kept_source_file: kept.file,
          kept_row_number: String(kept.row),
          raw_row: rawJson,
        });
        continue;
      }

      seen.set(orderId, { file: file.name, row: rowNum });
      const revenueIncluded = status !== "cancelled" && !(status === "returned" && returnedPolicy === "exclude");
      cleaned.push({
        order_id: orderId,
        order_date: orderDate,
        order_month: orderDate.slice(0, 7),
        product,
        category,
        quantity: qty,
        unit_price_cents: unitPriceCents,
        discount_cents: discountCents,
        gross_cents: grossCents,
        net_cents: netCents,
        order_status: status,
        revenue_included: revenueIncluded,
        source_file: file.name,
        source_row: rowNum,
      });
    }
  }

  cleaned.sort((a, b) => a.order_date.localeCompare(b.order_date) || a.order_id.localeCompare(b.order_id));

  function aggregate(keyName, keyFn, sortNetDesc = false) {
    const map = new Map();
    for (const o of cleaned) {
      const k = keyFn(o);
      if (!map.has(k)) {
        map.set(k, {
          [keyName]: k,
          total_orders: 0, revenue_orders: 0, cancelled_orders: 0, returned_orders: 0, pending_orders: 0,
          units_sold: 0, gross_cents: 0, disc_cents: 0, net_cents: 0, returned_net_cents: 0,
        });
      }
      const b = map.get(k);
      b.total_orders++;
      if (o.order_status === "cancelled") b.cancelled_orders++;
      else if (o.order_status === "returned") {
        b.returned_orders++;
        b.returned_net_cents += o.net_cents;
      } else if (o.order_status === "pending") b.pending_orders++;

      if (o.revenue_included) {
        b.revenue_orders++;
        b.units_sold += o.quantity;
        b.gross_cents += o.gross_cents;
        b.disc_cents += o.discount_cents;
        b.net_cents += o.net_cents;
      }
    }
    const list = Array.from(map.values());
    if (sortNetDesc) list.sort((a, b) => (b.net_cents - a.net_cents) || a[keyName].localeCompare(b[keyName]));
    else list.sort((a, b) => a[keyName].localeCompare(b[keyName]));
    return list;
  }

  const byDay = aggregate("order_date", (o) => o.order_date);
  const byMonth = aggregate("order_month", (o) => o.order_month);
  const byProduct = aggregate("product", (o) => o.product, true);
  const byCategory = aggregate("category", (o) => o.category, true);
  const top5 = byProduct.slice(0, 5);

  let grossCents = 0, discCents = 0, netCents = 0, returnedRefCents = 0;
  let revenueOrders = 0, completedOrders = 0, pendingOrders = 0, cancelledOrders = 0, returnedOrders = 0, unitsSold = 0;
  for (const o of cleaned) {
    if (o.order_status === "cancelled") cancelledOrders++;
    else if (o.order_status === "returned") { returnedOrders++; returnedRefCents += o.net_cents; }
    else if (o.order_status === "pending") pendingOrders++;
    else if (o.order_status === "completed") completedOrders++;
    if (o.revenue_included) {
      revenueOrders++;
      unitsSold += o.quantity;
      grossCents += o.gross_cents;
      discCents += o.discount_cents;
      netCents += o.net_cents;
    }
  }

  const sum = (arr, k) => arr.reduce((acc, r) => acc + r[k], 0);
  const reconciled = (
    sum(byDay, "gross_cents") === grossCents &&
    sum(byDay, "disc_cents") === discCents &&
    sum(byDay, "net_cents") === netCents &&
    sum(byMonth, "gross_cents") === grossCents &&
    sum(byMonth, "disc_cents") === discCents &&
    sum(byMonth, "net_cents") === netCents &&
    sum(byProduct, "net_cents") === netCents &&
    sum(byCategory, "net_cents") === netCents &&
    (grossCents - discCents) === netCents
  );

  const avgOrderCents = revenueOrders > 0 ? Math.round(netCents / revenueOrders) : 0;

  const overall = {
    files_processed: filesProcessed,
    files_skipped: filesSkipped,
    total_valid_orders: cleaned.length,
    revenue_orders: revenueOrders,
    completed_orders: completedOrders,
    pending_orders: pendingOrders,
    cancelled_orders: cancelledOrders,
    returned_orders: returnedOrders,
    returned_policy: returnedPolicy,
    duplicate_orders_skipped: duplicates.length,
    invalid_rows_reported: errors.length,
    total_units_sold: unitsSold,
    gross_cents: grossCents,
    disc_cents: discCents,
    net_cents: netCents,
    returned_net_cents: returnedRefCents,
    avg_order_cents: avgOrderCents,
    reconciled: reconciled ? "yes" : "no",
  };

  const toSummaryRow = (keyName) => (r) => ({
    [keyName]: r[keyName],
    total_orders: String(r.total_orders),
    revenue_orders: String(r.revenue_orders),
    cancelled_orders: String(r.cancelled_orders),
    returned_orders: String(r.returned_orders),
    pending_orders: String(r.pending_orders),
    units_sold: String(r.units_sold),
    gross_sales: centsToStr(r.gross_cents),
    discounts: centsToStr(r.disc_cents),
    net_sales: centsToStr(r.net_cents),
    returned_net_sales: centsToStr(r.returned_net_cents),
  });

  return {
    overall,
    byDayRaw: byDay,
    byMonthRaw: byMonth,
    byCategoryRaw: byCategory,
    byDay: byDay.map(toSummaryRow("order_date")),
    byMonth: byMonth.map(toSummaryRow("order_month")),
    byProduct: byProduct.map(toSummaryRow("product")),
    byCategory: byCategory.map(toSummaryRow("category")),
    top5: top5.map(toSummaryRow("product")),
    cleaned: cleaned.map((o) => ({
      order_id: o.order_id,
      order_date: o.order_date,
      order_month: o.order_month,
      product: o.product,
      category: o.category,
      quantity: String(o.quantity),
      unit_price: centsToStr(o.unit_price_cents),
      discount: centsToStr(o.discount_cents),
      gross_sales: centsToStr(o.gross_cents),
      net_sales: centsToStr(o.net_cents),
      order_status: o.order_status,
      revenue_included: o.revenue_included ? "yes" : "no",
      source_file: o.source_file,
      source_row: String(o.source_row),
    })),
    errors,
    duplicates,
  };
}

// --- Built-in sample marketplace CSVs matching data/raw/ ---
const SAMPLE_FILES = [
  {
    name: "marketplace_a_orders.csv",
    content: [
      "order_id,order_date,product,category,quantity,unit_price,discount,order_status",
      "ORD-1001,2026-10-02,Wireless Mouse,Electronics,2,25.50,5.00,Completed",
      "ORD-1002,2026-10-05,  Mechanical Keyboard ,electronics,1,89.99,0,SHIPPED",
      "ORD-1003,2026-10-05,Ceramic Coffee Mug,Home & Kitchen,4,12.00,4.00,paid",
      "ORD-1004,2026-10-12,Yoga Mat,Fitness,1,35.00,0.00,Cancelled",
      "ORD-1005,2026-10-18,Bluetooth Speaker,Electronics,1,59.95,10.00,Delivered",
      "ORD-1006,2026-10-24,Standing Desk Lamp,Home & Kitchen,2,42.50,5.00,Returned",
      "ORD-1007,2026-11-01,USB-C Hub,Electronics,3,29.99,9.00,completed",
      "ORD-1008,2026-11-04,Running Bottle,Fitness,2,18.75,0,Fulfilled",
      "ORD-1009,2026-11-09,Notebook Set,Stationery,5,9.50,2.50,Completed",
      "ORD-1010,2026-11-14,Noise Cancelling Headphones,Electronics,1,149.00,20.00,pending",
      "ORD-1001,2026-10-02,Wireless Mouse,Electronics,2,25.50,5.00,Completed",
      "ORD-BAD1,2026-13-45,Bad Date Item,Electronics,1,10.00,0,Completed",
      "ORD-BAD2,2026-11-15,Zero Qty Item,Fitness,0,20.00,0,Completed",
      "ORD-BAD3,2026-11-16,Bad Price Item,Stationery,2,abc,0,Completed",
      "ORD-BAD4,2026-11-17,Excess Discount Item,Electronics,1,15.00,25.00,Completed",
      ",2026-11-18,Missing Order ID,Fitness,1,15.00,0,Completed",
    ].join("\n"),
  },
  {
    name: "marketplace_b_orders.csv",
    content: [
      "OrderNo,TxnDate,Item,Dept,Qty,Price,Disc,State",
      "ORD-2001,15/10/2026,Wireless Mouse,Electronics,1,$25.50,$0.00,complete",
      'ORD-2002,22/10/2026,Ceramic Coffee Mug,Home & Kitchen,6,"$12.00","$2.00",shipped',
      "ORD-2003,Nov 03 2026,Standing Desk Lamp,Home & Kitchen,1,42.50,0,Completed",
      "ORD-2004,11-Nov-2026,Mechanical Keyboard,Electronics,2,89.99,15.00,delivered",
      "ORD-2005,2026/11/20,Yoga Mat,Fitness,3,35.00,10.00,Completed",
      "ORD-2006,25-11-2026,Running Bottle,Fitness,4,18.75,5.00,canceled",
      "ORD-2007,2026-12-01,Bluetooth Speaker,Electronics,2,59.95,12.00,Completed",
      "ORD-2008,2026-12-03,Noise Cancelling Headphones,Electronics,1,149.00,10.00,refunded",
      "ORD-2009,2026-12-05,Notebook Set,Stationery,10,9.50,5.00,Completed",
      "ORD-1003,2026-10-05,Ceramic Coffee Mug,Home & Kitchen,4,12.00,4.00,paid",
      "ORD-2010,2026-12-07,Negative Price Item,Electronics,1,-19.99,0,Completed",
      "ORD-2011,2026-12-08,Unknown Status Item,Fitness,1,20.00,0,mystery_state",
      "ORD-2012,2026-12-09,,Stationery,1,10.00,0,Completed",
      "ORD-2013,2026-12-10,Decimal Qty Item,Fitness,1.5,20.00,0,Completed",
    ].join("\n"),
  },
  { name: "empty_file.csv", content: "" },
  { name: "bad_headers.csv", content: "ref,date_str,item_name,amount\nX1,2026-10-01,Widget,10.00\n" },
];

let currentResult = null;
let selectedFiles = [];

function csvEscape(v) {
  const s = String(v ?? "");
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

function rowsToCsv(rows) {
  if (!rows || rows.length === 0) return "";
  const cols = Object.keys(rows[0]);
  return [cols.join(","), ...rows.map((r) => cols.map((c) => csvEscape(r[c])).join(","))].join("\r\n") + "\r\n";
}

function downloadCsv(filename, text) {
  const blob = new Blob([text], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function setBanner(msg, type = "success") {
  const el = $("action-banner");
  if (!msg) {
    el.classList.add("hidden");
    el.textContent = "";
    return;
  }
  el.textContent = msg;
  el.className = `alert ${type === "error" ? "alert-error" : "alert-success"}`;
}

function renderKpis(o) {
  const grid = $("kpi-grid");
  grid.textContent = "";
  const cards = [
    { label: "Net Sales", value: formatMoney(o.net_cents), sub: "Revenue orders only", cls: "ok" },
    { label: "Gross Sales", value: formatMoney(o.gross_cents), sub: `${o.total_units_sold} units sold` },
    { label: "Discounts", value: formatMoney(o.disc_cents), sub: `Avg order: ${formatMoney(o.avg_order_cents)}` },
    { label: "Revenue Orders", value: o.revenue_orders, sub: `${o.completed_orders} completed, ${o.pending_orders} pending` },
    { label: "Cancelled Excluded", value: o.cancelled_orders, sub: "Always excluded", cls: "warn" },
    { label: "Returned Orders", value: o.returned_orders, sub: `Ref: ${formatMoney(o.returned_net_cents)} (${o.returned_policy})` },
    { label: "Duplicates Skipped", value: o.duplicate_orders_skipped, sub: "Not double-counted", cls: o.duplicate_orders_skipped > 0 ? "warn" : "" },
    { label: "Invalid Rows", value: o.invalid_rows_reported, sub: "Flagged in Error Report", cls: o.invalid_rows_reported > 0 ? "bad" : "ok" },
    { label: "Reconciled", value: o.reconciled.toUpperCase(), sub: "Day/Month/Cat/Prod", cls: o.reconciled === "yes" ? "ok" : "bad" },
  ];

  for (const c of cards) {
    const card = document.createElement("div");
    card.className = "kpi-card";
    const lbl = document.createElement("div"); lbl.className = "kpi-label"; lbl.textContent = c.label;
    const val = document.createElement("div"); val.className = `kpi-value ${c.cls || ""}`; val.textContent = String(c.value);
    const sub = document.createElement("div"); sub.className = "kpi-sub"; sub.textContent = c.sub;
    card.append(lbl, val, sub);
    grid.appendChild(card);
  }
}

function renderTable(id, rows, wrapCols = []) {
  const wrap = $(id);
  wrap.textContent = "";
  if (!rows || rows.length === 0) {
    const p = document.createElement("p"); p.className = "muted small"; p.textContent = "No records to display.";
    wrap.appendChild(p);
    return;
  }
  const cols = Object.keys(rows[0]);
  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const hr = document.createElement("tr");
  for (const c of cols) {
    const th = document.createElement("th"); th.textContent = c.replace(/_/g, " "); hr.appendChild(th);
  }
  thead.appendChild(hr);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  const wrapSet = new Set(wrapCols);
  for (const r of rows) {
    const tr = document.createElement("tr");
    for (const c of cols) {
      const td = document.createElement("td");
      if (wrapSet.has(c)) td.className = "wrap-cell";
      td.textContent = r[c] ?? "";
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  wrap.appendChild(table);
}

function drawMonthlyChart(byMonthRaw) {
  const canvas = $("chart-monthly");
  const ctx = canvas.getContext("2d");
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  if (!byMonthRaw.length) return;
  const pad = { top: 36, right: 24, bottom: 44, left: 68 };
  const plotW = w - pad.left - pad.right;
  const plotH = h - pad.top - pad.bottom;
  const maxVal = Math.max(100, ...byMonthRaw.map((r) => r.gross_cents / 100));

  ctx.strokeStyle = "#334155";
  ctx.fillStyle = "#94a3b8";
  ctx.font = "11px sans-serif";
  for (let i = 0; i <= 4; i++) {
    const y = pad.top + plotH - (plotH * i) / 4;
    ctx.beginPath(); ctx.moveTo(pad.left, y); ctx.lineTo(w - pad.right, y); ctx.stroke();
    ctx.textAlign = "right";
    ctx.fillText(`$${Math.round((maxVal * i) / 4)}`, pad.left - 8, y + 4);
  }

  const groupW = plotW / byMonthRaw.length;
  const barW = Math.min(44, groupW * 0.3);

  byMonthRaw.forEach((r, i) => {
    const cx = pad.left + groupW * i + groupW / 2;
    const gH = (r.gross_cents / 100 / maxVal) * plotH;
    const nH = (r.net_cents / 100 / maxVal) * plotH;

    ctx.fillStyle = "#64748b";
    ctx.fillRect(cx - barW - 3, pad.top + plotH - gH, barW, gH);
    ctx.fillStyle = "#3b82f6";
    ctx.fillRect(cx + 3, pad.top + plotH - nH, barW, nH);

    ctx.fillStyle = "#e2e8f0";
    ctx.textAlign = "center";
    ctx.font = "10px sans-serif";
    ctx.fillText(`$${(r.gross_cents / 100).toFixed(0)}`, cx - barW / 2 - 3, pad.top + plotH - gH - 6);
    ctx.fillText(`$${(r.net_cents / 100).toFixed(0)}`, cx + barW / 2 + 3, pad.top + plotH - nH - 6);

    ctx.fillStyle = "#94a3b8";
    ctx.font = "12px sans-serif";
    ctx.fillText(r.order_month, cx, h - 18);
  });

  // Legend
  ctx.fillStyle = "#64748b"; ctx.fillRect(w - 185, 12, 12, 12);
  ctx.fillStyle = "#e2e8f0"; ctx.textAlign = "left"; ctx.font = "12px sans-serif"; ctx.fillText("Gross Sales", w - 168, 22);
  ctx.fillStyle = "#3b82f6"; ctx.fillRect(w - 92, 12, 12, 12);
  ctx.fillStyle = "#e2e8f0"; ctx.fillText("Net Sales", w - 75, 22);
}

function drawCategoryChart(byCatRaw) {
  const canvas = $("chart-category");
  const ctx = canvas.getContext("2d");
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  const cats = byCatRaw.filter((r) => r.net_cents > 0);
  if (!cats.length) return;
  const total = cats.reduce((a, r) => a + r.net_cents, 0);
  const colors = ["#3b82f6", "#0ea5e9", "#10b981", "#f59e0b", "#8b5cf6", "#ec4899"];
  const pad = { top: 28, right: 90, bottom: 24, left: 135 };
  const plotW = w - pad.left - pad.right;
  const plotH = h - pad.top - pad.bottom;
  const maxVal = Math.max(...cats.map((r) => r.net_cents));
  const rowH = plotH / cats.length;
  const barH = Math.min(34, rowH * 0.62);

  cats.forEach((r, i) => {
    const y = pad.top + rowH * i + (rowH - barH) / 2;
    const bw = (r.net_cents / maxVal) * plotW;

    ctx.fillStyle = colors[i % colors.length];
    ctx.fillRect(pad.left, y, bw, barH);

    ctx.fillStyle = "#e2e8f0";
    ctx.textAlign = "right";
    ctx.font = "12px sans-serif";
    ctx.fillText(r.category, pad.left - 10, y + barH / 2 + 4);

    const pct = ((r.net_cents / total) * 100).toFixed(1);
    ctx.textAlign = "left";
    ctx.font = "11px sans-serif";
    ctx.fillStyle = "#cbd5e1";
    ctx.fillText(`${formatMoney(r.net_cents)} (${pct}%)`, pad.left + bw + 8, y + barH / 2 + 4);
  });
}

function renderDownloads(res) {
  const grid = $("downloads-grid");
  grid.textContent = "";

  const o = res.overall;
  const overallRows = Object.entries({
    total_valid_orders: o.total_valid_orders,
    revenue_orders: o.revenue_orders,
    completed_orders: o.completed_orders,
    pending_orders: o.pending_orders,
    cancelled_orders: o.cancelled_orders,
    returned_orders: o.returned_orders,
    returned_policy: o.returned_policy,
    duplicate_orders_skipped: o.duplicate_orders_skipped,
    invalid_rows_reported: o.invalid_rows_reported,
    total_units_sold: o.total_units_sold,
    gross_sales: centsToStr(o.gross_cents),
    discounts: centsToStr(o.disc_cents),
    net_sales: centsToStr(o.net_cents),
    returned_net_sales_reference: centsToStr(o.returned_net_cents),
    average_order_value: centsToStr(o.avg_order_cents),
    reconciled: o.reconciled,
  }).map(([metric, value]) => ({ metric, value: String(value) }));

  const mgmtSections = [
    "SECTION,EXECUTIVE SUMMARY",
    rowsToCsv(overallRows).trim(),
    "",
    "SECTION,TOP 5 PRODUCTS BY NET SALES",
    rowsToCsv(res.top5).trim(),
    "",
    "SECTION,SUMMARY BY MONTH",
    rowsToCsv(res.byMonth).trim(),
    "",
    "SECTION,SUMMARY BY CATEGORY",
    rowsToCsv(res.byCategory).trim(),
    "",
    "SECTION,SUMMARY BY PRODUCT",
    rowsToCsv(res.byProduct).trim(),
    "",
    "SECTION,SUMMARY BY DAY",
    rowsToCsv(res.byDay).trim(),
  ].join("\r\n") + "\r\n";

  const exports = [
    { name: "management_report.csv", data: mgmtSections },
    { name: "cleaned_orders.csv", data: rowsToCsv(res.cleaned) },
    { name: "error_report.csv", data: rowsToCsv(res.errors) },
    { name: "duplicate_report.csv", data: rowsToCsv(res.duplicates) },
    { name: "summary_overall.csv", data: rowsToCsv(overallRows) },
    { name: "top_5_products.csv", data: rowsToCsv(res.top5) },
    { name: "summary_by_month.csv", data: rowsToCsv(res.byMonth) },
    { name: "summary_by_category.csv", data: rowsToCsv(res.byCategory) },
    { name: "summary_by_product.csv", data: rowsToCsv(res.byProduct) },
    { name: "summary_by_day.csv", data: rowsToCsv(res.byDay) },
  ];

  for (const exp of exports) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "download-btn";
    const span = document.createElement("span"); span.textContent = exp.name;
    const tag = document.createElement("span"); tag.className = "download-tag"; tag.textContent = "CSV";
    btn.append(span, tag);
    btn.addEventListener("click", () => downloadCsv(exp.name, exp.data));
    grid.appendChild(btn);
  }
}

function renderAll(res, label) {
  currentResult = res;
  $("source-label").textContent = label;
  renderKpis(res.overall);
  drawMonthlyChart(res.byMonthRaw);
  drawCategoryChart(res.byCategoryRaw);
  renderTable("top5-table-wrap", res.top5);
  renderTable("month-table-wrap", res.byMonth);
  renderTable("category-table-wrap", res.byCategory);
  renderTable("product-table-wrap", res.byProduct);
  renderTable("day-table-wrap", res.byDay);
  renderTable("errors-table-wrap", res.errors, ["reason", "raw_row"]);
  renderTable("duplicates-table-wrap", res.duplicates, ["raw_row"]);
  renderFilteredCleaned();
  renderDownloads(res);
}

function renderFilteredCleaned() {
  if (!currentResult) return;
  const q = ($("cleaned-search").value || "").trim().toLowerCase();
  const rows = !q
    ? currentResult.cleaned
    : currentResult.cleaned.filter((r) => Object.values(r).some((v) => String(v).toLowerCase().includes(q)));
  renderTable("cleaned-table-wrap", rows);
}

function runSample() {
  const dateOrder = $("date-order").value;
  const policy = $("returned-policy").value;
  const res = runClientPipeline(SAMPLE_FILES, dateOrder, policy);
  renderAll(res, `Sample marketplace dataset (${dateOrder.toUpperCase()}, returned=${policy})`);
  setBanner("Loaded sample data (4 files: 2 processed, 2 skipped, 19 valid orders, reconciled).", "success");
}

function updateSelectedFiles(fileList) {
  selectedFiles = Array.from(fileList || []).filter((f) => f.name.toLowerCase().endsWith(".csv"));
  if (!selectedFiles.length) {
    $("drop-label").textContent = "Drop one or more marketplace .csv files here, or click to browse";
    $("process-btn").disabled = true;
  } else {
    $("drop-label").textContent = `${selectedFiles.length} CSV file(s) selected: ${selectedFiles.map((f) => f.name).join(", ")}`;
    $("process-btn").disabled = false;
  }
}

$("csv-input").addEventListener("change", (e) => updateSelectedFiles(e.target.files));
const dropZone = $("drop-zone");
dropZone.addEventListener("dragover", (e) => { e.preventDefault(); dropZone.classList.add("dragover"); });
dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
dropZone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropZone.classList.remove("dragover");
  updateSelectedFiles(e.dataTransfer.files);
});

$("sample-btn").addEventListener("click", runSample);

$("process-btn").addEventListener("click", async () => {
  if (!selectedFiles.length) return;
  try {
    const loaded = [];
    for (const f of selectedFiles) {
      loaded.push({ name: f.name, content: await f.text() });
    }
    const dateOrder = $("date-order").value;
    const policy = $("returned-policy").value;
    const res = runClientPipeline(loaded, dateOrder, policy);
    renderAll(res, `${loaded.length} uploaded file(s) (${dateOrder.toUpperCase()}, returned=${policy})`);
    setBanner(`Processed ${loaded.length} CSV file(s) securely inside your browser.`, "success");
  } catch (err) {
    setBanner(`Error reading files: ${err.message || err}`, "error");
  }
});

$("date-order").addEventListener("change", () => {
  if (selectedFiles.length) $("process-btn").click();
  else runSample();
});
$("returned-policy").addEventListener("change", () => {
  if (selectedFiles.length) $("process-btn").click();
  else runSample();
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

// Auto-load sample dataset on first visit
runSample();
