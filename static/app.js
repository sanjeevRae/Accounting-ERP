"use strict";
const $ = (s) => document.querySelector(s),
  $$ = (s) => [...document.querySelectorAll(s)];
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (x) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        x
      ],
  );
const icon = (name) => `<i data-lucide="${name}"></i>`;
const icons = () =>
  lucide.createIcons({ attrs: { width: 18, height: 18, "stroke-width": 1.8 } });
const sum = (list, fn = (x) => x) => list.reduce((s, x) => s + fn(x), 0);
const fmt = (v, dp = 2) =>
  (Object.is(v, -0) ? 0 : v / 100).toLocaleString("en-US", {
    minimumFractionDigits: dp,
    maximumFractionDigits: dp,
  });
const money = (v) => `<span class="num">${fmt(v)}</span>`;
const date = (d) => new Date(d + "T12:00:00Z");
const pretty = (
  d,
  opt = { month: "short", day: "numeric", year: "numeric" },
) =>
  d ? date(d).toLocaleDateString("en-US", { timeZone: "UTC", ...opt }) : "N/A";
const iso = (d) => d.toISOString().slice(0, 10);
const month = (d, n = 0) =>
  iso(
    new Date(Date.UTC(date(d).getUTCFullYear(), date(d).getUTCMonth() + n, 1)),
  );
const shift = (d, n) => iso(new Date(+date(d) + 86400000 * n));
const button = (label, action, i = "", style = "") =>
  `<button type="button" class="${style}" data-go="${action}">${i ? icon(i) : ""}${label}</button>`;
const badge = (label, style = "") =>
  `<span class="badge ${style}">${esc(label)}</span>`;
const brand = `<div class="brand"><svg width="32" height="32" viewBox="0 0 36 36" fill="currentColor"><path d="M2 8 17 1l16 7-16 7z"/><path d="M2 13l15 7 16-7v7l-16 7L2 20z" opacity=".76"/><path d="M2 24l15 7 16-7v5l-16 7L2 29z"/></svg>Khata <small>ERP</small></div>`;
const pages = {
  controls: ["Control desk", "sliders-horizontal"],
  operations: ["Operations", "layers"],
  dashboard: ["Dashboard", "layout-dashboard"],
  billing: ["Billing", "receipt-text"],
  sales: ["Sales", "file-text"],
  purchases: ["Purchases", "shopping-cart"],
  expenses: ["Expenses", "wallet"],
  banking: ["Banking", "landmark"],
  contacts: ["Contacts", "users"],
  inventory: ["Inventory", "package"],
  accounting: ["Accounting", "book-open"],
  registers: ["Books & tax", "notebook-tabs"],
  finance: ["Finance desk", "landmark"],
  resources: ["Payroll & assets", "briefcase-business"],
  reports: ["Reports", "chart-column"],
  insights: ["Financial review", "chart-column"],
  periods: ["Period review", "calendar-check"],
  review: ["Review desk", "clipboard-check"],
  audit: ["Audit trail", "history"],
  settings: ["Settings", "settings"],
};
const kinds = {
  sale: "Sales invoice",
  receipt: "Receipt",
  quote: "Quotation",
  pos: "POS sale",
  purchase: "Purchase bill",
  payment: "Payment",
  expense: "Expense",
  journal: "Journal entry",
  asset: "Asset purchase",
  depreciation: "Depreciation",
  payroll: "Salary payment",
  reversal: "Reversal",
};
const glyphs = {
  sale: "file-text",
  receipt: "arrow-down-left",
  purchase: "shopping-cart",
  payment: "arrow-up-right",
  quote: "scroll-text",
  journal: "book-open",
  pos: "shopping-bag",
  expense: "wallet",
  payroll: "users",
  asset: "building",
  depreciation: "calendar-check",
  reversal: "undo-2",
};
let pinned = [],
  recentDocs = [];
let S = {},
  page = "dashboard",
  tab = "",
  period = "6",
  rangeFrom = "",
  rangeTo = "",
  account = "",
  partyFilter = "",
  timer;
const modal = $("#modal");
// Keep navigation checkpoints, autosaves and posting in arrival order in this tab.
let queue = Promise.resolve();
function api(data) {
  const request = { cid: S.company?.id, ...data };
  const next = queue.then(() => sendRequest(request));
  queue = next.catch(() => {});
  return next;
}
async function sendRequest(data) {
  const response = await fetch("/api/", {
    method: "POST",
    keepalive:
      data.action === "checkpoint" && JSON.stringify(data).length < 45000,
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": $("[name=csrfmiddlewaretoken]").value,
    },
    body: JSON.stringify({ cid: S.company?.id, ...data }),
  });
  if (!response.headers.get("content-type")?.includes("json"))
    throw Error("Could not connect. Reload and check your session.");
  const result = await response.json();
  if (!response.ok) throw Error(result.error);
  return result;
}
function toast(msg) {
  clearTimeout(timer);
  $("#toast").textContent = msg;
  $("#toast").className = "show";
  timer = setTimeout(() => ($("#toast").className = ""), 3100);
}
function show(title, body, wide = false) {
  modal.className = wide ? "wide" : "";
  modal.innerHTML = `<header><h2>${title}</h2>${button("", "close", "x", "bare")}</header><div class="inside">${body}</div>`;
  if (!modal.open) modal.showModal();
  icons();
}
const byId = (rows) => Object.fromEntries(rows.map((r) => [r.id, r]));
async function refresh() {
  const prev = S;
  const current = await api({
    action: "state",
    view: new URLSearchParams(location.search).get("view") || "auto",
    scope: prev.scope,
    after: prev.cursor,
  });
  if (current.company) {
    const incoming = current.docs;
    let more = current.more;
    while (more) {
      const chunk = await api({
        action: "history",
        scope: current.scope,
        cid: current.company.id,
        after: incoming.at(-1).id,
      });
      incoming.push(...chunk.docs);
      more = chunk.more;
    }
    current.cursor = incoming.at(-1)?.id || prev.cursor || 0;
    if (prev.scope === current.scope && current.role !== "Cashier") {
      for (const d of prev.docs)
        for (const e of d.entries) e.cleared = current.cleared?.[e.id] || null;
      current.docs = incoming.concat(prev.docs);
    } else if (prev.scope && prev.scope !== current.scope) {
      location.reload();
      return;
    }
    current.docs.sort((a, b) => b.day.localeCompare(a.day) || b.id - a.id);
  }
  S = current;
  if (S.company) {
    S.a = byId(S.accounts);
    S.p = byId(S.parties);
    S.i = byId(S.items);
    S.d = byId(S.docs);
    S.accounts.sort((a, b) => a.code.localeCompare(b.code));
    S.entries = S.docs.flatMap((d) =>
      d.entries.map((e) => ({
        ...e,
        doc: d,
        ...{ code: S.a[e.account].code, kind: S.a[e.account].kind },
      })),
    );
    for (const d of S.docs) {
      if (d.original) S.d[d.original].reversed = d.id;
      if (d.source) S.d[d.source].converted = d.id;
      d.balance = d.total;
      d.writtenOff = 0;
    }
    for (const d of S.docs)
      if (!d.reversed)
        for (const a of d.allocations) {
          S.d[a.invoice].balance -= a.amount;
          if (d.kind === "writeoff") S.d[a.invoice].writtenOff += a.amount;
        }
    S.stockIndex = new Map();
    for (const doc of S.docs)
      for (const item of doc.moves) {
        if (!S.stockIndex.has(item.product)) S.stockIndex.set(item.product, []);
        S.stockIndex.get(item.product).push(item);
      }
    S.open = S.docs.filter(
      (d) => !d.reversed && ["sale", "purchase"].includes(d.kind) && d.balance,
    );
    S.outstanding = new Map();
    for (const d of S.open)
      S.outstanding.set(d.party, (S.outstanding.get(d.party) || 0) + d.balance);
    S.balances = new Map();
    for (const e of S.entries)
      S.balances.set(e.code, (S.balances.get(e.code) || 0) + e.amount);
    S.write =
      ["Owner", "Accountant"].includes(S.role) && !S.access.requests_only;
    rangeFrom ||= S.fy;
    rangeTo ||= S.today;
  }
  render();
}
function nav(key) {
  const [label, i] = pages[key];
  return button(label, key, i, page === key ? "active" : "");
}
function render() {
  if (S.enroll) {
    $("#app").innerHTML =
      '<div class="auth"><article>' +
      brand +
      "<h1>Protect your account</h1><p>An authenticator is required to access your books.</p>" +
      button("Set up authenticator", "new:begin_mfa", "shield", "primary") +
      button("Sign out", "logout") +
      "</article></div>";
    return;
  }
  if (S.role === "Cashier") return counterView();
  if (S.ledgerDesk) return ledgerDesk();
  if (S.requestDesk) return requestDesk();
  if (S.portals?.length) return portalView();
  if (S.guest || !S.company) {
    auth();
    return;
  }
  const name = S.demo ? "Demo Admin" : S.username;
  $("#app").innerHTML = `<aside>${brand}
 ${button(`<span class="companyLogo">${icon("building-2")}</span><span>${esc(S.company.name)}</span>${icon("chevrons-up-down")}`, "companies", "", "company")}
 <nav><small>Workspace</small>${["dashboard", "billing", "sales", "purchases", "expenses", "banking"].map(nav).join("")}
 <small>Management</small>${["contacts", "inventory", "accounting", "registers", "finance", ...(canReview() ? ["periods", "insights"] : []), "operations", "resources", "controls", "reports"].map(nav).join("")}</nav>
 <div class="bottom">${canReview() ? nav("review") : ""}${nav("audit")}${nav("settings")}</div>
 </aside><div class="veil" data-go="menu"></div>
 <main><div class="top">
 ${button("", "menu", "menu", "bare hamburger")}
 ${button(`<span>Search anything…</span><kbd>⌘ K</kbd>`, "search", "search", "search")}
 <div class="grow"></div>
 ${button('<span id="drafts">Drafts</span>', "drafts", "files", "bare draftbtn")}
 ${button("FY " + S.fyLabel, "year", "calendar-days", "bare year")}
 ${button("", "alerts", "bell", "bare alerts" + (S.open.some((d) => d.due < S.today) ? " dot" : ""))}
 <div class="divider"></div>
 ${button(
   `<span class="avatar">${esc(
     name
       .split(" ")
       .map((x) => x[0])
       .join("")
       .slice(0, 2)
       .toUpperCase(),
   )}</span><span>${esc(name)}<small>${S.role}</small></span>${icon("chevron-down")}`,
   "profile",
   "",
   "profile",
 )}
 </div><section id="content">${page === "dashboard" ? dashboard() : workspace()}</section></main>`;
  document.title = pages[page][0] + " · Khata ERP";
  checkpoints.count();
  checkpoints.savePlace();
  if (page === "insights" && canReview()) loadInsights();
  if (page === "periods" && canReview()) loadPeriod();
  if (page === "controls" && tab === "Branches")
    loadBranchHistory().catch((e) => toast(e.message));
  if (page === "review" && canReview()) loadReview();
  if (page === "registers") registerLoad();
  icons();
}
function heading(title, subtitle, controls = "") {
  return `<div class="heading"><div><h1>${title}</h1><p>${subtitle}</p></div><div class="actions">${controls}</div></div>`;
}
const create = (kind, label) =>
  S.write
    ? button(
        label || "New " + kinds[kind].toLowerCase(),
        "new:" + kind,
        "plus",
        "primary",
      )
    : "";
const choose = (id, values, current) =>
  `<select id="${id}">${Object.entries(values)
    .map(
      ([k, v]) =>
        `<option value="${esc(k)}" ${k == current ? "selected" : ""}>${esc(v)}</option>`,
    )
    .join("")}</select>`;
function path(points) {
  return points
    .map(([x, y], i) => {
      if (!i) return `M${x} ${y}`;
      const [a, b] = points[i - 1],
        m = (a + x) / 2;
      return `C${m} ${b} ${m} ${y} ${x} ${y}`;
    })
    .join(" ");
}
function spark(values, color) {
  const lo = Math.min(...values),
    hi = Math.max(...values);
  const line = path(
    values.map((v, i) => [
      (i * 84) / (values.length - 1),
      27 - (23 * (v - lo)) / (hi - lo || 1),
    ]),
  );
  return `<svg class="spark" viewBox="0 0 86 32"><defs><linearGradient id="s${color}" x2="0" y2="1"><stop stop-color="${color}" stop-opacity=".18"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs><path d="${line} V32H0Z" fill="url(#s${color})"/><path d="${line}" fill="none" stroke="${color}" stroke-width="2"/></svg>`;
}
const colors = ["#0ca680", "#6964e9", "#ed9a33", "#388ded", "#d2659a"];
function dashboard() {
  const n = +period;
  const start = month(S.today, 1 - n);
  const windows = Array.from({ length: n * 2 }, (_, i) => month(start, i - n));
  const data = windows.map((day) => {
    const end = month(day, 1),
      rows = S.entries.filter(
        (e) => e.doc.kind !== "year_end" && e.doc.day >= day && e.doc.day < end,
      );
    const income = -sum(
      rows.filter((e) => e.kind === "Income"),
      (e) => e.amount,
    );
    const expense = sum(
      rows.filter((e) => e.kind === "Expense"),
      (e) => e.amount,
    );
    return {
      day,
      income,
      expense,
      profit: income - expense,
      receivable: sum(
        S.entries.filter((e) => e.code === "1100" && e.doc.day < end),
        (e) => e.amount,
      ),
    };
  });
  const recent = data.slice(n);
  const cards = [
    ["income", "Total income", "trending-up"],
    ["expense", "Total expenses", "trending-down"],
    ["profit", "Net profit", "chart-no-axes-combined"],
    ["receivable", "Receivables", "hand-coins"],
  ]
    .map(([key, label, i], idx) => {
      const values = recent.map((m) => m[key]),
        v = idx === 3 ? values.at(-1) : sum(values),
        before =
          idx === 3 ? data[n - 1][key] : sum(data.slice(0, n), (m) => m[key]);
      const delta = before ? ((v - before) / Math.abs(before)) * 100 : 0;
      return `<article class="metric" style="--accent:${colors[[0, 2, 1, 3][idx]]}"><div><span class="tile">${icon(i)}</span>${label}</div><strong><small>NPR</small> ${fmt(v, v % 100 ? 2 : 0)}</strong>
  <footer>${before ? `<span class="trend ${(idx === 1 || idx === 3 ? delta > 0 : delta < 0) ? "bad" : ""}">${icon(delta >= 0 ? "arrow-up-right" : "arrow-down-right")}${Math.abs(delta).toFixed(1)}%</span>` : "N/A"} <small>vs prior</small>${spark(values, colors[[0, 2, 1, 3][idx]])}</footer></article>`;
    })
    .join("");
  const groups = S.accounts
    .filter((a) => a.kind === "Expense")
    .map((a) => [
      a.name,
      sum(
        S.entries.filter(
          (e) =>
            e.doc.kind !== "year_end" &&
            e.account === a.id &&
            e.doc.day >= start,
        ),
        (e) => e.amount,
      ),
    ])
    .filter((g) => g[1] > 0)
    .sort((a, b) => b[1] - a[1]);
  if (groups.length > 4)
    groups.splice(3, groups.length - 3, [
      "Other",
      sum(groups.slice(3), (g) => g[1]),
    ]);
  const cost = sum(groups, (g) => g[1]);
  let offset = 0;
  const ring = groups
    .map(([label, v], i) => {
      const percent = (v / cost) * 100;
      const seg = `<circle cx="80" cy="80" r="65" pathLength="100" stroke="${colors[i]}" stroke-dasharray="${Math.max(0.1, percent - (groups.length > 1 ? 0.6 : 0))} 100" stroke-dashoffset="-${offset}"><title>${esc(label)} · ${fmt(v)}</title></circle>`;
      offset += percent;
      return seg;
    })
    .join("");
  return (
    heading(
      "Dashboard",
      pretty(S.today, {
        weekday: "long",
        day: "numeric",
        month: "long",
        year: "numeric",
      }) +
        " &nbsp;·&nbsp; " +
        S.bs +
        " BS",
      `<label class="period">${icon("calendar-days")}${choose("period", { 3: "Last 3 months", 6: "Last 6 months", 12: "Last 12 months" }, period)}</label>` +
        (canReview()
          ? button(
              S.role === "Auditor" ? "Audit period" : "Period review",
              "periods",
              "calendar-check",
            )
          : "") +
        button("Quick ledger", "deskView:ledger", "book-open") +
        create("pick", "New transaction"),
    ) +
    `<div class="metrics">${cards}</div>
 <div class="charts"><article><header><h2>Income vs expenses</h2><div class="legend"><span>Income</span><span>Expenses</span></div></header>
 ${chart(recent)}</article>
 <article class="breakdown"><header><h2>Expense breakdown</h2>${button("", "expenses", "arrow-up-right", "bare")}</header>
 <div class="donut"><svg viewBox="0 0 160 160"><g fill="none" stroke-width="21" transform="rotate(-90 80 80)"><circle cx="80" cy="80" r="65" stroke="#f1f3f7"/>${ring}</g></svg>
 <div><small>Total expenses</small><b>NPR ${compact(cost)}</b></div></div>
 <div class="categories">${groups.map(([name, v], i) => `<div><i style="background:${colors[i]}"></i>${esc(name)} <b>${((100 * v) / cost).toFixed(1)}%</b></div>`).join("") || "No expenses"}</div>
 </article></div>
 <article class="recent"><header><h2>Recent transactions</h2>${button("View all " + icon("arrow-right"), "all", "", "link")}</header>${documents(S.docs.filter((d) => d.kind !== "quote").slice(0, 6))}</article>`
  );
}
const compact = (v) =>
  Intl.NumberFormat("en", {
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(v / 100);
function chart(data) {
  const max = Math.max(100, ...data.flatMap((x) => [x.income, x.expense]));
  const min = Math.min(0, ...data.flatMap((x) => [x.income, x.expense]));
  const step = 10 ** Math.floor(Math.log10((max - min) / 4));
  const tick = Math.ceil((max - min) / 4 / step) * step;
  const low = Math.floor(min / tick) * tick,
    rows = Math.ceil((max - low) / tick);
  const x = (i) => (i * 600) / (data.length - 1),
    y = (v) => 210 - (200 * (v - low)) / tick / rows;
  return `<div class="plot">${Array.from({ length: rows + 1 }, (_, i) => `<div class="gridline" style="top:${y(low + i * tick) / 2.2}%"><small>${compact(low + i * tick)}</small></div>`).join("")}
 <svg viewBox="0 0 600 220" preserveAspectRatio="none">${["income", "expense"]
   .map((k, j) => {
     const line = path(data.map((m, i) => [x(i), y(m[k])]));
     return `<defs><linearGradient id="${k}" x2="0" y2="1"><stop stop-color="${colors[j]}" stop-opacity=".15"/><stop offset="1" stop-color="${colors[j]}" stop-opacity=".01"/></linearGradient></defs>
 <path d="${line}V210H0Z" fill="url(#${k})"/><path d="${line}" stroke="${colors[j]}" fill="none" stroke-width="3" vector-effect="non-scaling-stroke"/>`;
   })
   .join("")}</svg>
 ${data.map((m, i) => `<div class="month" style="left:${x(i) / 6}%"><small>${pretty(m.day, { month: "short" })}</small><div>${pretty(m.day, { month: "long", year: "numeric" })}<br>Income &nbsp; ${fmt(m.income)}<br>Expenses &nbsp; ${fmt(m.expense)}</div>${["income", "expense"].map((k, j) => `<i style="top:${y(m[k]) / 2.2}%;border-color:${colors[j]}"></i>`).join("")}</div>`).join("")}</div>`;
}

function table(labels, rows) {
  return `<div class="scroll"><table><thead><tr>${labels.map((l) => `<th>${l}</th>`).join("")}</tr></thead><tbody>${rows.map(([go, ...cells]) => `<tr ${go ? `tabindex="0" data-go="${go}"` : ""}>${cells.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("") || `<tr><td class="empty" colspan="${labels.length}">No records to display</td></tr>`}</tbody></table></div>`;
}
const partyName = (d) =>
  d.data.party?.[0] || S.p[d.party]?.name || d.memo || kinds[d.kind];
const status = (d) =>
  d.reversed
    ? badge("Reversed", "muted")
    : d.kind === "quote"
      ? badge(d.converted ? "Converted" : "Quoted", "blue")
      : ["sale", "purchase"].includes(d.kind)
        ? !d.balance
          ? d.writtenOff
            ? badge("Settled · write-off", "muted")
            : badge("Paid")
          : d.due < S.today
            ? badge("Overdue", "red")
            : badge(d.balance < d.total ? "Partial" : "Unpaid", "amber")
        : badge(
            !d.data.opening &&
              ["pos", "expense", "payroll", "asset"].includes(d.kind)
              ? "Paid"
              : "Posted",
          );
function documents(docs) {
  return table(
    ["Transaction", "Party / Description", "Date", "Status", "Amount (NPR)"],
    docs.map((d) => [
      "doc:" + d.id,
      `<div class="docname"><span class="tile ${d.kind}">${icon(glyphs[d.kind])}</span><div>${kinds[d.kind]}<small>${d.number}</small></div></div>`,
      esc(partyName(d)),
      pretty(d.day),
      status(d),
      money(d.total),
    ]),
  );
}
function openBalance(p) {
  return S.outstanding.get(p.id) || 0;
}
function contactActions(p) {
  return (
    '<div class="actions">' +
    (ownerOnly() ? writeBtn("Edit contact", "edit_party:" + p.id) : "") +
    (ownerOnly() && p.kind === "customer"
      ? writeBtn("Edit limit", "credit_limit:" + p.id)
      : "") +
    button("View statement", "statementFor:" + p.id, "", "link") +
    "</div>"
  );
}
function itemActions(p) {
  if (!ownerOnly()) return "";
  return (
    '<div class="actions">' +
    writeBtn("Edit item", "edit_product:" + p.id) +
    (p.stock ? writeBtn("Adjust stock", "count:" + p.id) : "") +
    "</div>"
  );
}
function itemStock(p) {
  return S.stockIndex.get(p.id) || [];
}
function quantity(p) {
  return sum(itemStock(p), (m) => m.qty) / 1000;
}
const drcr = (v) => [money(Math.max(0, v)), money(Math.max(0, -v))];
function report() {
  const rows = S.entries.filter((e) => e.doc.day <= rangeTo);
  const during = rows.filter((e) => e.doc.day >= rangeFrom);
  // Each date selection needs just one ledger pass for all accounts and classes.
  const totalsByList = new Map();
  function total(key, list = rows) {
    if (!totalsByList.has(list)) {
      const index = new Map();
      for (const entry of list) {
        for (const k of [entry.account, entry.kind])
          index.set(k, (index.get(k) || 0) + entry.amount);
      }
      totalsByList.set(list, index);
    }
    return totalsByList.get(list).get(key) || 0;
  }
  const balance = (a, list = rows) => total(a.id, list);
  if (tab === "General ledger") {
    account ||= S.accounts[0].code;
    const matches = rows.filter((e) => e.code === account);
    let running = sum(
      matches.filter((e) => e.doc.day < rangeFrom),
      (e) => e.amount,
    );
    return (
      `<div class="bar">${choose("account", Object.fromEntries(S.accounts.map((a) => [a.code, a.code + " · " + a.name])), account)}${button(pinned.includes(account) ? "Unpin" : "Pin ledger", "pinLedger", "star")}</div>` +
      table(
        ["Date", "Voucher", "Description", "Debit", "Credit", "Balance (Dr +)"],
        [
          ["", "", "", "Opening", "", "", money(running)],
          ...matches
            .filter((e) => e.doc.day >= rangeFrom)
            .sort(
              (a, b) =>
                a.doc.day.localeCompare(b.doc.day) ||
                a.doc.id - b.doc.id ||
                a.id - b.id,
            )
            .map((e) => [
              "doc:" + e.doc.id,
              e.doc.day,
              e.doc.number,
              esc(partyName(e.doc)),
              ...drcr(e.amount),
              money((running += e.amount)),
            ]),
          ["", "", "", "Closing", "", "", money(running)],
        ],
      )
    );
  }
  if (tab === "Trial balance" || tab === "Accounts") {
    const edit = tab === "Accounts" && ownerOnly();
    const totals = S.accounts.map((a) =>
      balance(a, tab === "Accounts" ? S.entries : rows),
    );
    return table(
      [
        "Code",
        "Account",
        "Class",
        "Debit",
        "Credit",
        ...(edit ? ["<span data-no-export>Actions</span>"] : []),
      ],
      [
        ...S.accounts.map((a, i) => [
          "ledger:" + a.code,
          a.code,
          esc(a.name),
          a.kind,
          ...drcr(totals[i]),
          ...(edit
            ? [
                "<div data-no-export>" +
                  writeBtn(
                    a.canRename ? "Edit ledger" : "Edit group",
                    "edit_account:" + a.id,
                  ) +
                  "</div>",
              ]
            : []),
        ]),
        [
          "",
          "",
          "Total",
          "",
          money(sum(totals, (v) => Math.max(0, v))),
          money(sum(totals, (v) => Math.max(0, -v))),
          ...(edit ? ["<span data-no-export></span>"] : []),
        ],
      ],
    );
  }
  if (tab === "Profit & loss" || tab === "Balance sheet") {
    const pl = tab === "Profit & loss",
      list = pl ? during.filter((e) => e.doc.kind !== "year_end") : rows;
    const types = pl ? ["Income", "Expense"] : ["Asset", "Liability", "Equity"];
    const net = -total("Income", list) - total("Expense", list);
    return table(
      ["Class", "Account", "NPR"],
      [
        ...types.flatMap((k) => {
          const sign = ["Asset", "Expense"].includes(k) ? 1 : -1;
          return [
            ...S.accounts
              .filter((a) => a.kind === k && balance(a, list))
              .map((a) => [
                "ledger:" + a.code,
                k,
                esc(a.name),
                money(sign * balance(a, list)),
              ]),
            [
              "",
              "",
              `<b>Total ${k.toLowerCase()}</b>`,
              money(sign * total(k, list)),
            ],
          ];
        }),
        ["", "", pl ? "Net profit / loss" : "Cumulative earnings", money(net)],
        ...(pl
          ? []
          : [
              [
                "",
                "",
                "Liabilities + equity (incl. earnings)",
                money(-total("Liability") - total("Equity") + net),
              ],
            ]),
      ],
    );
  }
  if (tab === "VAT & TDS") {
    return (
      table(
        ["Tax account", "Debit", "Credit", "Net (Dr +)"],
        ["1300", "2100", "1310", "2200"].map((k) => {
          const list = during.filter((e) => e.code === k);
          return [
            "ledger:" + k,
            esc(S.a[S.accounts.find((a) => a.code === k).id].name),
            money(sum(list, (e) => Math.max(0, e.amount))),
            money(sum(list, (e) => Math.max(0, -e.amount))),
            money(sum(list, (e) => e.amount)),
          ];
        }),
      ) +
      documents(
        S.docs.filter(
          (d) =>
            d.kind !== "quote" &&
            d.day >= rangeFrom &&
            d.day <= rangeTo &&
            (d.tax ||
              d.data.tds ||
              S.d[d.original]?.data.tds ||
              d.kind === "tax_payment" ||
              S.d[d.original]?.kind === "tax_payment"),
        ),
      )
    );
  }
  if (tab === "Cash flow") return cashFlowReport(rows);
  if (tab === "Cash forecast") return forecastReport(rows);
  if (tab === "Statements") return partyStatement(rows);
  if (tab === "Reconciliation") return reconciliationReport(rows);
  if (tab === "Account movements") return movementReport(rows);
  if (tab === "Monthly results") return monthlyReport(during);
  if (tab === "Aging" || tab === "Aging bands") {
    const valid = S.docs.filter(
      (d) => d.day <= rangeTo && !(S.d[d.reversed]?.day <= rangeTo),
    );
    const payments = new Map();
    for (const d of valid)
      for (const a of d.allocations)
        payments.set(a.invoice, (payments.get(a.invoice) || 0) + a.amount);
    if (tab === "Aging bands") return agingBands(valid, payments);
    return table(
      ["Party", "Invoice", "Due", "Days overdue", "Outstanding"],
      valid
        .filter((d) => ["sale", "purchase"].includes(d.kind))
        .map((d) => [d, d.total - (payments.get(d.id) || 0)])
        .filter(([, v]) => v)
        .map(([d, v]) => [
          "doc:" + d.id,
          esc(partyName(d)),
          d.number,
          d.due,
          Math.max(0, (date(rangeTo) - date(d.due)) / 86400000),
          money(v),
        ]),
    );
  }
}
function workspace() {
  if (page === "insights" && canReview()) return financialView();
  if (page === "periods")
    return canReview()
      ? periodView()
      : heading("Period review", "Access restricted");
  if (page === "review")
    return canReview()
      ? reviewView()
      : heading("Review desk", "Access restricted");
  if (page === "controls") return controlsView();
  if (page === "billing") return billingView();
  if (page === "registers") return registerView();
  if (page === "finance") return financeView();
  if (page === "operations") return operationsView();
  let actions = "",
    body = "",
    tabs = [],
    subtitle = "All amounts in NPR",
    filters = "",
    search = true;
  const init = (names) => {
    tabs = names;
    if (!tabs.includes(tab)) tab = tabs[0];
  };
  if (
    page === "sales" ||
    page === "purchases" ||
    page === "expenses" ||
    page === "accounting"
  ) {
    const type = {
      sales: ["sale", "receipt", "quote", "pos", "credit"],
      purchases: ["purchase", "payment", "debit"],
      expenses: ["expense", "payroll", "asset"],
      accounting: ["journal", "reversal"],
    }[page];
    init(
      page === "accounting"
        ? ["All transactions", "Accounts", "Journal entry", "Reversal"]
        : ["All", ...type.map((k) => kinds[k])],
    );
    const docs = S.docs.filter(
      (d) =>
        tab === "All transactions" ||
        (tab === "All" && type.includes(d.kind)) ||
        tab === kinds[d.kind],
    );
    actions =
      page === "accounting"
        ? S.write
          ? button("Templates", "journalTemplates", "files") +
            (ownerOnly() ? button("Ledger groups", "new:ledger_group") : "") +
            button("Add account", "new:account")
          : ""
        : S.write
          ? button(kinds[type[1]], "new:" + type[1])
          : "";
    actions +=
      page === "purchases" && S.require_po
        ? create("order", "New order")
        : create(type[0]);
    if (S.write && page === "sales")
      actions = button("Quotation", "new:quote") + actions;
    if (type.includes("sale") || type.includes("purchase"))
      subtitle =
        "Outstanding &nbsp; <b>NPR " +
        fmt(
          sum(
            S.open.filter((d) => d.kind === type[0]),
            (d) => d.balance,
          ),
        ) +
        "</b>";
    body = tab === "Accounts" ? report() : documents(docs);
  } else if (page === "contacts") {
    init(["Customers", "Suppliers"]);
    actions = create("party", "Add contact");
    body = table(
      [
        "Name",
        "PAN",
        "Contact",
        "Address",
        "Outstanding",
        "<span data-no-export>Actions</span>",
      ],
      S.parties
        .filter(
          (p) => p.kind === (tab === "Customers" ? "customer" : "supplier"),
        )
        .map((p) => [
          "party:" + p.id,
          esc(p.name),
          esc(p.pan),
          esc(p.contact),
          esc(p.address),
          money(openBalance(p)),
          "<div data-no-export>" + contactActions(p) + "</div>",
        ]),
    );
  } else if (page === "inventory") {
    init(["Items", "Stock movements", "Low stock", "Production"]);
    actions = create("product", "Add item");
    subtitle =
      "Inventory value &nbsp; <b>NPR " +
      fmt(
        sum(
          S.entries.filter((e) => e.code === "1200"),
          (e) => e.amount,
        ),
      ) +
      "</b>";
    if (tab === "Production") {
      actions =
        (ownerOnly() ? create("recipe", "New bill of materials") : "") +
        create("produce", "Production run");
      body =
        table(
          ["Finished item", "Version", "Quantity", "Materials"],
          S.recipes.map((r) => [
            "",
            esc(S.i[r.output_id].name),
            r.version,
            r.quantity / 1000,
            Object.entries(r.materials)
              .map(([p, q]) => esc(S.i[p].name) + " × " + q / 1000)
              .join("<br>"),
          ]),
        ) + documents(S.docs.filter((d) => d.kind === "produce"));
    } else
      body =
        tab === "Stock movements"
          ? table(
              [
                "Item",
                "Warehouse",
                "Date",
                "Voucher",
                "Quantity",
                "Cost change",
              ],
              S.docs.flatMap((d) =>
                d.moves.map((m) => [
                  "doc:" + d.id,
                  esc(S.i[m.product].name),
                  esc(m.warehouse),
                  d.day,
                  d.number,
                  m.qty / 1000,
                  money(m.value),
                ]),
              ),
            )
          : table(
              [
                "SKU",
                "Item",
                "Tax",
                "Selling price",
                "On hand",
                "Stock value",
                ...(ownerOnly() ? ["<span data-no-export>Actions</span>"] : []),
              ],
              S.items
                .filter(
                  (p) =>
                    tab === "Items" || (p.stock && quantity(p) <= p.reorder),
                )
                .map((p) => [
                  "product:" + p.id,
                  esc(p.sku),
                  esc(p.name),
                  p.taxable ? "VAT" : p.zero_rated ? "Zero-rated" : "Exempt",
                  money(p.price),
                  p.stock ? quantity(p) + " " + esc(p.unit) : "Service",
                  money(sum(itemStock(p), (m) => m.value)),
                  ...(ownerOnly()
                    ? ["<div data-no-export>" + itemActions(p) + "</div>"]
                    : []),
                ]),
            );
  } else if (page === "resources") {
    init([
      "Employees",
      "Salary payments",
      "Assets",
      "Depreciation",
      "Budgets",
      ...(ownerOnly() ? ["Attendance"] : []),
    ]);
    const owner = S.role === "Owner";
    if (tab === "Attendance" && owner) {
      actions = create("attendance", "Record attendance");
      const staff = byId(S.staff);
      body = table(
        ["Day", "Employee", "Status", "Overtime (minutes)"],
        S.attendance.map((a) => [
          "new:attendance:" + a.id,
          a.day,
          esc(staff[a.employee_id].name),
          esc(a.status),
          a.overtime,
        ]),
      );
    } else if (tab === "Employees" || tab === "Salary payments") {
      actions =
        (owner ? button("Add employee", "new:employee") : "") +
        (owner && S.staff.length
          ? button("Run payroll", "new:pay_run", "users")
          : "") +
        (owner ? create("payroll") : "");
      body =
        tab === "Employees"
          ? table(
              ["Code", "Employee", "Department", "Monthly salary", ""],
              S.staff.map((e) => [
                "",
                esc(e.code),
                esc(e.name),
                esc(e.department),
                money(e.salary),
                S.write
                  ? button("Pay salary", "new:payroll:" + e.id, "", "link") +
                    button("Revise salary", "revisePay:" + e.id, "", "link")
                  : "",
              ]),
            )
          : documents(S.docs.filter((d) => d.kind === "payroll"));
    } else if (tab === "Budgets") {
      subtitle = "Expense budgets · FY " + S.fyLabel + " · NPR";
      actions = owner ? create("budget", "Set budget") : "";
      body = table(
        ["Account", "Budget", "Actual", "Remaining"],
        S.accounts
          .filter((a) => a.kind === "Expense")
          .map((a) => {
            const plan =
              S.budgets.find(
                (b) =>
                  b.account_id === a.id &&
                  b.year === Number(S.fyLabel.slice(0, 4)),
              )?.amount || 0;
            const actual = sum(
              S.entries.filter(
                (e) =>
                  e.doc.kind !== "year_end" &&
                  e.account === a.id &&
                  e.doc.day >= S.fy,
              ),
              (e) => e.amount,
            );
            return [
              "ledger:" + a.code,
              esc(a.name),
              money(plan),
              money(actual),
              money(plan - actual),
            ];
          }),
      );
    } else {
      actions = create("asset");
      subtitle = "Depreciation starts the month after acquisition";
      body =
        tab === "Depreciation"
          ? documents(S.docs.filter((d) => d.kind === "depreciation"))
          : table(
              [
                "Asset",
                "Acquired",
                "Cost",
                "Depreciated",
                "Book value",
                "Installments",
                "",
              ],
              S.docs
                .filter(
                  (d) => d.kind === "asset" && !d.reversed && !disposed(d.id),
                )
                .map((d) => {
                  const payments = S.docs.filter(
                    (x) =>
                      x.kind === "depreciation" &&
                      x.data.asset === d.id &&
                      !x.reversed,
                  );
                  const value =
                    sum(payments, (x) => x.total) + (d.data.accumulated || 0);
                  return [
                    "doc:" + d.id,
                    esc(d.memo) +
                      "<small>" +
                      esc(d.data.depreciation_method || "Straight line") +
                      "</small>",
                    d.data.acquired || d.day,
                    money(d.total),
                    money(value),
                    money(d.total - value),
                    payments.length + " / " + d.data.life,
                    S.write && payments.length < d.data.life
                      ? button(
                          "Depreciate",
                          "new:depreciation:" + d.id,
                          "",
                          "link",
                        )
                      : "",
                  ];
                }),
            );
    }
  } else if (page === "banking") {
    init(["Bank", "Cash", "Uncleared"]);
    const list = S.entries.filter(
      (e) => S.a[e.account].book === (tab === "Cash" ? "cash" : "bank"),
    );
    subtitle =
      "Book balance &nbsp; <b>NPR " +
      fmt(sum(list, (e) => e.amount)) +
      "</b>" +
      (tab === "Cash"
        ? ""
        : " &nbsp; · &nbsp; Cleared NPR " +
          fmt(
            sum(
              list.filter((e) => e.cleared),
              (e) => e.amount,
            ),
          ));
    actions = writeBtn("Transfer funds", "funds", "") + create("journal");
    body = table(
      [
        "Date",
        "Reference",
        "Account",
        "Party / Description",
        "In",
        "Out",
        "Cleared",
      ],
      list
        .filter((e) => tab !== "Uncleared" || !e.cleared)
        .map((e) => [
          "doc:" + e.doc.id,
          e.doc.day,
          e.doc.number,
          accountName(e.code),
          esc(partyName(e.doc)),
          ...drcr(e.amount),
          tab === "Cash"
            ? "N/A"
            : S.write
              ? button(e.cleared || "Clear", "clear:" + e.id, "", "link")
              : e.cleared || "Open",
        ]),
    );
  } else if (page === "reports") {
    init([
      "Trial balance",
      "Profit & loss",
      "Balance sheet",
      "General ledger",
      "Cash flow",
      "Cash forecast",
      "VAT & TDS",
      "Aging",
      "Aging bands",
      "Statements",
      "Account movements",
      "Monthly results",
      "Reconciliation",
    ]);
    search = false;
    const asOf = [
      "Cash forecast",
      "Trial balance",
      "Balance sheet",
      "Aging",
      "Aging bands",
      "Reconciliation",
    ].includes(tab);
    filters = `<div class="bar">${asOf ? "As of" : `From <input type="date" id="from" value="${rangeFrom}" max="${rangeTo}"> to`} <input type="date" id="to" value="${rangeTo}" max="${S.today}">${button("This fiscal year", "fy", "", "link")}</div>`;
    body = report();
    actions =
      button("Companies", "portfolio", "building-2") +
      button("Period closes", "closings", "lock") +
      button("Print", "print", "printer");
  } else if (page === "audit") {
    subtitle = "Activity in " + esc(S.company.name) + " · Nepal time";
    body =
      table(
        ["Date & time", "User", "Activity"],
        S.events.map((e) => ["", e.time, esc(e.user), esc(e.message)]),
      ) +
      (S.moreEvents
        ? button("Load earlier activity", "earlier", "history", "link")
        : "");
  } else return settingsPage();
  return (
    heading(pages[page][0], subtitle, actions) +
    `<article class="sheet"><h2 class="printonly">${esc(S.company.name)} · ${esc(tab)}</h2><div class="tools"><div class="tabs">${tabs.map((t) => button(t, "tab:" + t, "", t === tab ? "selected" : "")).join("")}</div>
 ${search ? '<input id="filter" placeholder="Filter records…" aria-label="Filter records">' : ""}${button("CSV", "csv", "download", "bare")}</div>${filters}${body}</article>`
  );
}
function settingsPage() {
  const owner = S.role === "Owner";
  return (
    heading(
      "Settings",
      "Manage company details and access",
      button("New company", "new:company", "plus", "primary"),
    ) +
    `<article class="sheet pad"><h2>${esc(S.company.name)}</h2><p>${esc(S.company.address)} · PAN ${esc(S.company.pan) || "N/A"} · VAT ${vatFor(S.today) / 100}%</p>${owner ? button("Edit company", "new:settings") + button("Schedule VAT", "new:vat_rate") : ""}
    ${
      S.vatRates.length
        ? table(
            ["Effective", "VAT rate"],
            S.vatRates.map((r) => ["", r.effective, r.rate / 100 + "%"]),
          )
        : ""
    }
 ${owner && !S.demo ? "<hr><h2>Move to Khata</h2><p>Bring in contacts, items and reconciled opening balances from a spreadsheet export.</p>" + button("Import data", "migrate", "file-input") : ""}
 ${S.write && !S.demo ? button("Import voucher history", "historyImport", "history") : ""}
 <hr><h2>Sign-in security</h2><p>${S.mfa ? "Authenticator enabled" : S.demo ? "Authenticator setup is disabled for shared demo accounts." : "Add a second step to password sign-in."}</p>${!S.demo && !S.mfa ? button("Set up authenticator", "new:begin_mfa", "shield") : ""}
 ${!S.demo ? button("Change password & sign out other devices", "new:change_password") : ""}
 <hr><h2>Accounting period</h2><p>FY ${S.fyLabel} · ${S.fy} – ${S.end} · ${S.company.lock ? "Locked through " + S.company.lock : "Open"}</p>${owner ? button("Lock period", "new:lock", "lock") : ""}<hr>
 ${
   owner
     ? `<h2>Team members</h2><p>Owners manage settings. Accountants post and reverse. Cashiers sell at retail prices. Auditors review vouchers. Viewers can read books. Employee profiles and salary descriptions are owner-only. Financial amounts remain visible.</p>${button("Manage access", "new:member")}${table(
         ["Username", "Role"],
         S.members.map((m) => ["", esc(m.user__username), m.role]),
       )}`
     : "Role · " + S.role
 }</article>`
  );
}

function detail(id) {
  if (S.role === "Cashier") return counterReceipt(S.d[id]);
  recentDocs = [Number(id), ...recentDocs.filter((k) => k != id)].slice(0, 5);
  checkpoints.savePlace();
  const d = S.d[id],
    rows = d.data.lines;
  const entity = ([name, pan, address]) =>
    `<div><h3>${esc(name)}</h3>${esc(address)} ${pan ? " · PAN " + esc(pan) : ""}</div>`;
  const payable =
    ["purchase", "sale"].includes(d.kind) && !d.reversed && d.balance > 0;
  show(
    kinds[d.kind] + " · " + d.number,
    `<div class="spread">${entity(d.data.issuer)}${status(d)}</div>
 <p>${pretty(d.day)} · ${d.bs} BS ${d.due ? " &nbsp; / &nbsp; Due " + pretty(d.due) : ""}</p>
 ${d.data.party ? entity(d.data.party) : ""}<p>${esc(d.memo)} ${esc(d.data.source_id)} ${esc(d.data.reference)} ${esc(d.data.original)}</p>
 ${
   rows
     ? table(
         ["Description", "Qty", "Rate", "Discount", "Treatment", "VAT", "Net"],
         rows.map((r) => [
           "",
           esc(r.name) +
             (r.lot
               ? "<small>" + esc(r.lot) + " " + esc(r.expiry) + "</small>"
               : ""),
           billedUnits(r),
           money(r.price),
           money(r.discount),
           r.taxable ? "Taxable" : r.zero_rated ? "Zero-rated" : "Exempt",
           money(r.tax),
           money(r.net),
         ]),
       ) +
       `<p>Subtotal ${fmt(d.total - d.tax - (d.data.rounding || 0))} ${d.data.rounding ? " · Rounding " + fmt(d.data.rounding) : ""} · VAT (${d.data.vat / 100}% on taxable items) ${fmt(d.tax)} · Rates ${d.data.pricing === "inclusive" ? "include" : "exclude"} VAT</p>`
     : ""
 }
 ${d.data.currency && d.data.currency !== "NPR" ? "<p>Rates and discounts in " + esc(d.data.currency) + " · NPR " + d.data.rate / 1000000 + " per unit · Net and tax in NPR</p>" : ""}
 ${d.data.exchange ? "<p>Exchange " + (d.data.exchange > 0 ? "loss" : "gain") + " NPR " + fmt(Math.abs(d.data.exchange)) + " · Funds transferred NPR " + fmt(d.data.actual) + "</p>" : ""}
 ${d.allocations.map((a) => `<p>Applied to ${S.d[a.invoice].number} &nbsp; ${fmt(a.amount)}</p>`).join("")}
 ${d.kind === "expense" && d.data.pricing ? `<p>Net expense ${fmt(d.data.net)} · Input VAT (${d.data.vat / 100}%) ${fmt(d.tax)}</p>` : ""}
 ${d.data.tds_rate ? `<p>TDS ${d.data.tds_rate / 100}% on NPR ${fmt(d.data.tds_base)}</p>` : ""}
 ${d.data.tds ? `<p>Withheld ${fmt(d.data.tds)} · Net paid ${fmt(d.data.net_pay ?? d.data.actual ?? d.total - d.data.tds)}</p>` : ""}
 ${d.kind === "tax_payment" ? `<p>${esc(d.data.purpose)} · ${d.data.purpose === "VAT" ? "Input VAT applied NPR " + fmt(d.data.offset) + " · " : ""}${d.data.purpose === "TDS recovery" ? "Received" : "Paid"} NPR ${fmt(d.data.paid)}</p>` : ""}
 ${d.kind === "funds" ? `<p>${esc(d.data.purpose)}${d.data.principal ? " · Principal " + fmt(d.data.principal) + " · Interest " + fmt(d.data.interest) : ""}</p>` : ""}
 ${d.kind === "loan" ? `<p>${esc(d.data.lender)} · ${d.data.months} months · ${d.data.annual_rate / 100}% per year</p>${!d.reversed ? button("View schedule", "loanPlan:" + d.id) : ""}` : ""}
 ${d.kind === "loan_payment" ? `<p>Installment ${d.data.installment} · Principal ${fmt(d.data.principal)} · Interest ${fmt(d.data.interest)} · Principal remaining ${fmt(d.data.remaining)}</p>` : ""}
 ${
   d.kind === "year_end"
     ? `<p>Net result transferred to retained earnings · NPR ${fmt(
         -sum(
           d.entries.filter((e) => S.a[e.account].code === "3100"),
           (e) => e.amount,
         ),
       )}</p>`
     : ""
 }
 <h2>${d.kind === "year_end" ? "Total debits" : "Total"} NPR ${fmt(d.total)}</h2>${payable ? `<p>Outstanding NPR ${fmt(d.balance)}</p>` : ""}
 <div class="internal">${d.data.credit_override && ownerOnly() ? "<p>Owner credit exception · NPR " + fmt(d.data.credit_override.excess) + " above limit · " + esc(d.data.credit_override.reason) + "</p>" : ""}${
   d.entries.length
     ? `<h3>Journal entries</h3>` +
       table(
         ["Account", "Debit", "Credit"],
         d.entries.map((e) => [
           "ledger:" + S.a[e.account].code,
           esc(S.a[e.account].name),
           ...drcr(e.amount),
         ]),
       )
     : ""
 }
 <p>Created by ${esc(d.author)} ${d.reversed ? " · Reversed by " + S.d[d.reversed].number : ""}</p></div>
 ${d.kind === "payroll" && ownerOnly() && d.data.employee ? paySlip(d) : ""}
 ${d.data.second_project ? '<p class="internal">Cost centres · ' + esc(S.projects.find((p) => p.id === d.data.project)?.name) + " / " + esc(S.projects.find((p) => p.id === d.data.second_project)?.name) + " (" + esc(d.data.second_percent) + "%)</p>" : ""}
 ${d.data.recipe ? "<p>Bill of materials · version " + d.data.version + "</p>" : ""}
 ${d.data.overhead ? "<p>Overhead absorbed · NPR " + fmt(d.data.overhead) + "</p>" : ""}
 ${documentTools(d)}
 ${billingDetail(d)}
 ${extras(d)}
 <footer>${button("Print", "print", "printer")}${S.write && !d.data.branch && (ownerOnly() || (!d.data.source_id && !d.data.migration && !["accrual", "interest_receipt", "payroll", "staff_advance", "scrap", "writeoff", "count"].includes(d.kind) && !(d.kind === "journal" && (S.reviewJournals || d.data.schedule)))) && !d.reversed && !["quote", "reversal", "year_end"].includes(d.kind) ? button("Reverse", "new:reversal:" + id, "undo-2") : ""}
 ${S.write && payable ? button(d.kind === "sale" ? "Record receipt" : "Record payment", "new:" + (d.kind === "sale" ? "receipt" : "payment") + ":" + id, "", "primary") : ""}
 ${S.write && d.kind === "quote" && !d.converted ? button("Create invoice", "new:sale:" + id, "", "primary") : ""}</footer>`,
    true,
  );
}
function download(source = document) {
  const csv = [
    ...source.querySelectorAll(
      source === document ? ".sheet table tr:not([hidden])" : "table tr",
    ),
  ]
    .map((row) =>
      [...row.cells]
        .filter((cell) => !cell.querySelector("[data-no-export]"))
        .map((c) => {
          let s = c.innerText.trim();
          if (/^[=@+\-]/.test(s) && !/^[-+][\d,.]+$/.test(s)) s = "'" + s;
          return '"' + s.replaceAll('"', '""') + '"';
        })
        .join(","),
    )
    .join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8" }),
  );
  a.download = (tab || page) + ".csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
function go(dest, el) {
  const [key, arg, id] = dest.split(":");
  if (key === "revisePay" && ownerOnly()) return revisePay(arg);
  if (key === "materialsPlan") return materialPreview();
  if (financialCommand(key, arg)) return;
  if (ledgerCommand(key, arg)) return;
  if (periodCommand(key, arg, id)) return;
  if (reviewAction(key, arg, id)) return;
  if (controlAction(key, arg, el)) return;
  if (pages[key] || ["all", "ledger", "tab", "fy", "overdue"].includes(key)) {
    modal.close();
    if (pages[key]) {
      page = key;
      tab = "";
    }
    if (key === "all") {
      page = "accounting";
      tab = "All transactions";
    }
    if (key === "ledger") {
      if (page !== "reports" && page !== "periods" && page !== "insights") {
        rangeFrom = S.docs.at(-1)?.day || S.fy;
        rangeTo = S.today;
      }
      page = "reports";
      tab = "General ledger";
      account = arg;
    }
    if (key === "tab") tab = arg;
    if (key === "fy") {
      rangeFrom = S.fy;
      rangeTo = S.today;
    }
    render();
    window.scrollTo(0, 0);
    return;
  }
  switch (key) {
    case "bsDate":
      calendarEntry(el.parentElement.querySelector("input"));
      break;
    case "trace": {
      const lot = S.lots.find((l) => l.id == arg);
      show(
        "Stock history · " + esc(lot.code),
        table(
          ["Document", "Date", "Location", "Units"],
          S.docs.flatMap((d) =>
            d.moves
              .filter((m) => m.lot == arg)
              .map((m) => [
                "doc:" + d.id,
                d.number,
                d.day,
                esc(m.warehouse),
                m.qty / 1000,
              ]),
          ),
        ),
        true,
      );
      break;
    }
    case "labels":
      barcodeLabel(arg);
      break;
    case "billPrint":
      printBill(arg).catch((e) => toast(e.message));
      break;
    case "hold":
      checkpoints.hold();
      break;
    case "loanPlan":
      showLoan(arg).catch((e) => toast(e.message));
      break;
    case "loanCSV":
      download($("#loanRows"));
      break;
    case "historyImport":
      importCenter().catch((e) => toast(e.message));
      break;
    case "quickHistory":
      historyImport();
      break;
    case "openingReport":
      openingReport(arg).catch((e) => toast(e.message));
      break;
    case "migrate":
      migrationWizard().catch((e) => toast(e.message));
      break;
    case "bookPage":
      bookOffset = Number(arg);
      render();
      window.scrollTo(0, 0);
      break;
    case "bookTab":
      tab = arg;
      render();
      break;
    case "bookCSV":
    case "bookPrint":
      {
        const output = exportBook();
        if (!output) return;
        if (key === "bookCSV") return download(output);
        const old = $("#registerBody");
        old.replaceWith(output);
        try {
          window.print();
        } finally {
          output.replaceWith(old);
        }
      }
      break;
    case "opsTab":
      page = "operations";
      tab = arg;
      render();
      break;
    case "openingCsv":
      openingCsv();
      break;
    case "loadOpening":
      loadOpening();
      break;
    case "refreshFinance":
      refresh().catch((e) => toast(e.message));
      break;
    case "fiscal":
      previewFiscalClose();
      break;
    case "allocateOldest":
      allocateOldest();
      break;
    case "contactEntry": {
      checkpoints.open(arg);
      const party = modal.querySelector("form [name=party]");
      if (party) {
        party.value = id;
        party.dispatchEvent(new Event("input", { bubbles: true }));
      }
      break;
    }
    case "statementFor":
      modal.close();
      partyFilter = arg;
      page = "reports";
      tab = "Statements";
      render();
      break;
    case "portfolio":
      portfolioView();
      break;
    case "closings":
      show(
        "Closed periods",
        S.closings
          .map((r, i) => button("Through " + r.day, "snapshot:" + i, "lock"))
          .join("") || "<p>No closing snapshots recorded yet.</p>",
      );
      break;
    case "snapshot":
      show(
        "Trial balance · " + S.closings[arg].day,
        table(
          ["Code", "Account", "Class", "Debit", "Credit"],
          S.closings[arg].balances.map(([code, name, kind, v]) => [
            "",
            code,
            esc(name),
            kind,
            ...drcr(v),
          ]),
        ),
        true,
      );
      break;
    case "earlier":
      api({ action: "audit", scope: S.scope, before: S.events.at(-1).id })
        .then((data) => {
          S.events.push(...data.events);
          S.moreEvents = data.moreEvents;
          render();
        })
        .catch((err) => toast(err.message));
      break;
    case "menu":
      $("aside").classList.toggle("open");
      break;
    case "close":
      modal.close();
      break;
    case "order":
      show("Order details", orderView(arg));
      break;
    case "project":
      show(
        "Project transactions",
        documents(
          S.docs.filter(
            (d) => d.data.project == arg || d.data.second_project == arg,
          ),
        ),
        true,
      );
      break;
    case "shift":
      show(
        "Shift transactions",
        documents(S.docs.filter((d) => d.data.shift == arg)),
        true,
      );
      break;
    case "drafts":
    case "resume":
    case "discard":
      checkpoints.handle(key, arg);
      break;
    case "new":
      checkpoints.open(arg, id);
      break;
    case "doc":
      detail(arg);
      break;
    case "party": {
      const buyer = S.p[arg].kind === "customer";
      const sale = buyer ? "sale" : "purchase";
      const settlement = buyer ? "receipt" : "payment";
      const quick = S.write
        ? '<div class="actions">' +
          (buyer || !S.require_po
            ? button(
                buyer ? "New invoice" : "New bill",
                "contactEntry:" + sale + ":" + arg,
              )
            : "") +
          (openBalance(S.p[arg]) > 0
            ? button(
                buyer ? "Record receipt" : "Record payment",
                "contactEntry:" + settlement + ":" + arg,
              )
            : "") +
          "</div>"
        : "";
      show(
        esc(S.p[arg].name),
        contactActions(S.p[arg]) +
          quick +
          "<p>Outstanding NPR " +
          fmt(openBalance(S.p[arg])) +
          (S.p[arg].kind === "customer"
            ? " · Credit limit " + customerLimit(S.p[arg])
            : "") +
          "</p>" +
          documents(S.docs.filter((d) => d.party == arg)),
        true,
      );
      break;
    }
    case "product": {
      const p = S.i[arg];
      show(
        esc(p.name),
        '<div class="spread">' +
          itemActions(p) +
          button("Barcode label", "labels:" + arg, "printer") +
          "</div>" +
          "<p>" +
          esc(p.sku) +
          " · NPR " +
          fmt(p.price) +
          " / " +
          esc(p.unit) +
          "</p>" +
          (p.stock
            ? table(
                ["Warehouse", "On hand", "Stock value"],
                S.warehouses.map((w) => {
                  const moves = itemStock(p).filter((m) => m.warehouse === w);
                  return [
                    "",
                    esc(w),
                    sum(moves, (m) => m.qty) / 1000,
                    money(sum(moves, (m) => m.value)),
                  ];
                }),
              )
            : "") +
          "<h3>History</h3>" +
          documents(
            S.docs.filter(
              (d) =>
                d.moves.some((m) => m.product === p.id) ||
                d.data.lines?.some((r) => r.product === p.id),
            ),
          ),
        true,
      );
      break;
    }
    case "csv":
      download();
      break;
    case "print":
      window.print();
      break;
    case "clear":
      form("clear", arg);
      break;
    case "companies":
      show(
        "Companies",
        `<div class="choices">${S.companies.map((c) => button(esc(c.name), "switch:" + c.id, c.id === S.company.id ? "check" : "building-2")).join("")}${button("New company", "new:company", "plus")}</div>`,
      );
      break;
    case "switch":
    case "logout":
      api({ action: key, cid: Number(arg) })
        .then(() => location.reload())
        .catch((e) => toast(e.message));
      break;
    case "profile":
      show(
        esc(S.username),
        `<p>${S.demo ? "Demo workspace · Sample data only. Changes are saved in the demo database." : S.role}</p>${button("Settings", "settings", "settings")} ${S.demo ? "" : button("Sign out", "logout", "log-out")}`,
      );
      break;
    case "year":
      show(
        "Fiscal year " + S.fyLabel,
        `<p>${pretty(S.fy)} – ${pretty(S.end)}</p>${button("Financial reports", "reports", "chart-column")}`,
      );
      break;
    case "alerts":
      show(
        "Overdue invoices & bills",
        documents(S.open.filter((d) => d.due < S.today)),
        true,
      );
      break;
    case "search":
      show(
        "Search",
        '<input type="search" id="find" placeholder="Search vouchers, contacts, items or pages…" autocomplete="off"><div id="results" class="choices"></div>',
      );
      $("#find").focus();
      searchAll("");
      break;
    case "add":
      addLine();
      break;
    case "remove":
      el.closest(".line").remove();
      calculate();
      break;
    case "auth":
      auth(arg);
      break;
  }
}
function searchAll(q) {
  const ledger = (a) => [
    a.code + " · " + a.name,
    "ledger:" + a.code,
    pinned.includes(a.code) ? "star" : "book-open",
  ];
  const rows = [
    ...S.accounts.filter((a) => pinned.includes(a.code)).map(ledger),
    ...recentDocs
      .filter((id) => S.d[id])
      .map((id) => [
        S.d[id].number + " · " + partyName(S.d[id]),
        "doc:" + id,
        "history",
      ]),
    ...Object.entries(pages).map(([k, [l, i]]) => [l, k, i]),
    ...S.accounts.filter((a) => !pinned.includes(a.code)).map(ledger),
    ...S.parties.map((p) => [p.name, "party:" + p.id, "user"]),
    ...S.items.map((p) => [
      p.sku + " · " + p.name,
      "product:" + p.id,
      "package",
    ]),
    ...S.docs.map((d) => [
      d.number + " · " + partyName(d) + " " + d.memo,
      "doc:" + d.id,
      glyphs[d.kind],
    ]),
  ];
  $("#results").innerHTML =
    rows
      .filter(([s]) => s.toLowerCase().includes(q.toLowerCase()))
      .slice(0, 20)
      .map(([s, d, i]) => button(esc(s), d, i))
      .join("") || "<p>No results</p>";
  icons();
}
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-go]");
  if (el) go(el.dataset.go, el);
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.target.matches("tr[data-go]"))
    go(e.target.dataset.go);
  if (
    (e.metaKey || e.ctrlKey) &&
    e.key.toLowerCase() === "k" &&
    S.role !== "Cashier" &&
    S.company &&
    !modal.open
  ) {
    e.preventDefault();
    go("search");
  }
});
document.addEventListener("input", (e) => {
  const t = e.target;
  if (t.id === "find") searchAll(t.value);
  if (t.id === "filter")
    $$(".sheet tbody tr").forEach(
      (row) =>
        (row.hidden = !row.textContent
          .toLowerCase()
          .includes(t.value.toLowerCase())),
    );
});
document.addEventListener("change", (e) => {
  const t = e.target;
  if (!t.value) return;
  switch (t.id) {
    case "registerName":
      tab = t.value;
      break;
    case "bookItem":
      bookItem = t.value;
      break;
    case "bookWarehouse":
      bookWarehouse = t.value;
      break;
    case "voucherKind":
      voucherKind = t.value;
      break;
    case "partyFilter":
      partyFilter = t.value;
      break;
    case "period":
      period = t.value;
      break;
    case "from":
      rangeFrom = t.value;
      if (rangeFrom > rangeTo) rangeTo = rangeFrom;
      break;
    case "to":
      rangeTo = t.value;
      if (rangeTo < rangeFrom) rangeFrom = rangeTo;
      break;
    case "account":
      account = t.value;
      break;
    default:
      return;
  }
  render();
});
window.addEventListener("DOMContentLoaded", () =>
  refresh()
    .then(checkpoints.boot)
    .catch((e) => {
      console.error(e);
      $("#app").textContent = e.message;
    }),
);
