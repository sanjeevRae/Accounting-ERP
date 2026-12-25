"use strict";
const bookTabs = {
  "Cash book": "cash",
  "Bank book": "bank",
  "Account ledger": "all",
};
const registerNames = [
  "Day book",
  ...Object.keys(bookTabs),
  "Sales register",
  "Purchase register",
  "VAT summary",
  "Withholding",
  "Group balances",
  "Cost centres",
  "Stock card",
  "Ratios",
];
let bookItem = "",
  bookWarehouse = "*",
  voucherKind = "*",
  bookOffset = 0,
  bookSignature = "";
function registerView() {
  if (!registerNames.includes(tab)) tab = registerNames[0];
  let filters = "";
  if (Object.hasOwn(bookTabs, tab)) {
    const accounts = S.accounts.filter(
      (a) => bookTabs[tab] === "all" || a.book === bookTabs[tab],
    );
    if (!accounts.some((a) => a.code === account)) account = accounts[0].code;
    filters = choose(
      "account",
      Object.fromEntries(
        accounts.map((a) => [a.code, a.code + " · " + a.name]),
      ),
      account,
    );
  } else if (tab === "Day book") {
    filters = choose(
      "voucherKind",
      {
        "*": "All posted vouchers",
        ...Object.fromEntries(
          Object.entries(kinds).filter(([k]) => k !== "quote"),
        ),
      },
      voucherKind,
    );
  } else if (tab === "Stock card") {
    const items = S.items.filter((p) => p.stock);
    if (!items.some((p) => p.id == bookItem))
      bookItem = String(items[0]?.id || "");
    filters =
      choose(
        "bookItem",
        Object.fromEntries(items.map((i) => [i.id, i.sku + " · " + i.name])),
        bookItem,
      ) +
      choose(
        "bookWarehouse",
        Object.fromEntries([
          ["*", "All locations"],
          ...S.warehouses.map((w) => [w, w]),
        ]),
        bookWarehouse,
      );
  }
  const selector = choose(
    "registerName",
    Object.fromEntries(registerNames.map((t) => [t, t])),
    tab,
  );
  return (
    heading(
      "Books & tax",
      esc(S.company.name) + " · Posted amounts in NPR",
      button("Refresh", "refreshFinance", "refresh-cw") +
        button("Print", "bookPrint", "printer") +
        button("Export CSV", "bookCSV", "download", "primary"),
    ) +
    `<article class="sheet"><div class="bar bookSwitch">${selector}${filters}<div class="grow"></div>
    <label>From<input type="date" id="from" value="${rangeFrom}" max="${rangeTo}"></label>
    <label>Through<input type="date" id="to" value="${rangeTo}" max="${S.today}"></label>
    ${button("This FY", "fy", "", "link")}</div>
    <h2 class="printonly">${esc(S.company.name)} · ${esc(tab)} · ${rangeFrom} – ${rangeTo}</h2>
    <section id="registerBody" aria-live="polite">Loading entries…</section></article>`
  );
}
const bookMetrics = (items) =>
  `<div class="bookMetrics">${items.map(([label, n]) => `<div><small>${label}</small><b>${typeof n === "number" ? fmt(n) : n}</b></div>`).join("")}</div>`;
function registerPage(labels, records, build, all = false) {
  const limit = 75;
  const start = all ? 0 : bookOffset;
  const rows = all ? records : records.slice(start, start + limit);
  return (
    table(labels, rows.map(build)) +
    (all ? "" : bookPager(start, records.length, limit))
  );
}
function bookPager(start, total, limit) {
  if (!total) return "";
  return `<div class="bar bookPager">${start + 1}–${Math.min(start + limit, total)} of ${total} <div class="grow"></div>
 ${start ? button("Previous", "bookPage:" + (start - limit), "chevron-left") : ""}
 ${start + limit < total ? button("Next", "bookPage:" + (start + limit), "chevron-right") : ""}</div>`;
}
function bookRows(data) {
  return data.rows.map((row) => {
    const d = S.d[row.document_id];
    return [
      "doc:" + d.id,
      d.day,
      d.number,
      esc(partyName(d)),
      ...drcr(row.amount),
      row.balance < 0 && tab === "Cash book"
        ? badge(fmt(row.balance), "red")
        : money(row.balance),
    ];
  });
}
const ledgerLabels = [
  "Date",
  "Voucher",
  "Description",
  "Debit",
  "Credit",
  "Running (Dr +)",
];
async function ledgerPage(node, offset) {
  const data = await api({
    action: "account_book",
    scope: S.scope,
    account,
    start: rangeFrom,
    end: rangeTo,
    offset,
    through: S.cursor,
  });
  if (!node.isConnected) return;
  node.innerHTML =
    bookMetrics([
      ["Opening", data.opening],
      ["Debits", data.debit],
      ["Credits", data.credit],
      ["Closing", data.closing],
    ]) +
    reconcileClosing(data) +
    table(ledgerLabels, bookRows(data)) +
    bookPager(offset, data.count, data.pageSize);
  const observed = node.querySelector("#observedClosing");
  if (observed)
    observed.oninput = () => {
      const difference = Number(observed.value) * 100;
      const output = node.querySelector("#closingDifference");
      if (
        !observed.value ||
        !observed.validity.valid ||
        !Number.isSafeInteger(Math.round(difference))
      ) {
        output.textContent = "";
        return;
      }
      const delta = Math.round(difference) - (data.cleared ?? data.closing);
      output.innerHTML = delta
        ? badge("Difference NPR " + fmt(delta), "amber")
        : badge("Balanced");
    };
  icons();
}
function reconcileClosing(data) {
  if (tab !== "Bank book" && tab !== "Cash book") return "";
  const bank = tab === "Bank book";
  const status = bank
    ? "Cleared " + fmt(data.cleared) + " · Uncleared " + fmt(data.uncleared)
    : "Count at " + pretty(rangeTo);
  return `<div class="bar closingCheck"><span>${status}</span><label>${bank ? "Statement closing balance" : "Physical cash count"}<input type="number" step="0.01" ${bank ? "" : 'min="0"'} id="observedClosing" placeholder="NPR"></label>
  <output id="closingDifference" aria-live="polite"></output><small>Comparison only · no entry posted</small></div>`;
}
function registerLoad() {
  const node = $("#registerBody");
  const key = JSON.stringify([
    tab,
    rangeFrom,
    rangeTo,
    account,
    bookItem,
    bookWarehouse,
    voucherKind,
    S.cursor,
  ]);
  if (key !== bookSignature) bookOffset = 0;
  bookSignature = key;
  if (rangeFrom > rangeTo || rangeTo > S.today) {
    node.textContent = "Select a valid date range through today.";
    return;
  }
  if (Object.hasOwn(bookTabs, tab)) {
    ledgerPage(node, bookOffset).catch(
      (err) => (node.textContent = err.message),
    );
  } else node.innerHTML = buildRegister(false);
}
function exportBook() {
  if (rangeFrom > rangeTo || rangeTo > S.today) return;
  const temp = document.createElement("section");
  if (Object.hasOwn(bookTabs, tab)) {
    let balance = 0;
    const rows = [];
    for (const doc of [...S.docs].reverse())
      for (const e of doc.entries) {
        if (S.a[e.account].code !== account || doc.day > rangeTo) continue;
        balance += e.amount;
        if (doc.day >= rangeFrom)
          rows.push([
            "",
            doc.day,
            doc.number,
            esc(partyName(doc)),
            ...drcr(e.amount),
            money(balance),
          ]);
      }
    const open =
      balance -
      sum(
        S.entries.filter(
          (e) =>
            e.code === account &&
            e.doc.day >= rangeFrom &&
            e.doc.day <= rangeTo,
        ),
        (e) => e.amount,
      );
    temp.innerHTML = table(ledgerLabels, [
      ["", rangeFrom, "Opening", accountName(account), "", "", money(open)],
      ...rows,
      ["", rangeTo, "Closing", accountName(account), "", "", money(balance)],
    ]);
  } else temp.innerHTML = buildRegister(true);
  return temp;
}
function buildRegister(all) {
  const chronological = S.docs
    .filter((d) => d.kind !== "quote" && d.day <= rangeTo)
    .reverse();
  const docs = chronological.filter((d) => d.day >= rangeFrom);
  const entries = S.entries.filter((e) => e.doc.day <= rangeTo);
  const during = entries.filter((e) => e.doc.day >= rangeFrom);
  if (tab === "Day book") {
    const list = docs.filter(
      (d) => voucherKind === "*" || d.kind === voucherKind,
    );
    const totals = (d) => sum(d.entries, (e) => Math.max(0, e.amount));
    const debits = sum(list, totals),
      credits = sum(list, (d) => sum(d.entries, (e) => Math.max(0, -e.amount)));
    return (
      bookMetrics([
        ["Posted vouchers", String(list.length)],
        ["Debits", debits],
        ["Credits", credits],
        ["Difference", debits - credits],
      ]) +
      registerPage(
        ["Date", "Voucher", "Type", "Party / memo", "Debit", "Credit"],
        list,
        (d) => [
          "doc:" + d.id,
          d.day,
          d.number,
          kinds[d.kind],
          esc(partyName(d)),
          money(totals(d)),
          money(sum(d.entries, (e) => Math.max(0, -e.amount))),
        ],
        all,
      )
    );
  }
  if (tab === "Stock card") return stockCard(chronological, all);
  if (tab === "Withholding") {
    const items = during
      .filter((e) => ["1310", "2200"].includes(e.code))
      .reverse();
    const net = (code) =>
      sum(
        items.filter((e) => e.code === code),
        (e) => e.amount,
      );
    return (
      bookMetrics([
        ["TDS receivable change", net("1310")],
        ["TDS payable change", -net("2200")],
      ]) +
      registerPage(
        [
          "Date",
          "Voucher",
          "Party / memo",
          "Account",
          "Base",
          "Rate",
          "Debit",
          "Credit",
        ],
        items,
        (e) => {
          const d = e.doc,
            ref = S.d[d.original] || d;
          return [
            "doc:" + d.id,
            d.day,
            d.number,
            esc(partyName(d)),
            accountName(e.code),
            ref.data.tds_base ? money(ref.data.tds_base) : "N/A",
            ref.data.tds_rate ? ref.data.tds_rate / 100 + "%" : "N/A",
            ...drcr(e.amount),
          ];
        },
        all,
      )
    );
  }
  if (tab === "Cost centres" || tab === "Group balances" || tab === "Ratios")
    return performanceReport(entries, during);
  return taxBooks(entries, docs, all);
}

function stockCard(docs, all) {
  let qty = 0,
    value = 0,
    opening = 0,
    openingValue = 0;
  const records = [];
  for (const d of docs)
    for (const m of d.moves) {
      if (
        m.product != bookItem ||
        (bookWarehouse !== "*" && m.warehouse !== bookWarehouse)
      )
        continue;
      qty += m.qty;
      value += m.value;
      if (d.day < rangeFrom) {
        opening = qty;
        openingValue = value;
      } else records.push({ d, m, qty, value });
    }
  const units = esc(S.i[bookItem]?.unit || "");
  return (
    bookMetrics([
      ["Opening units", opening / 1000 + " " + units],
      ["Opening value", openingValue],
      ["Closing units", qty / 1000 + " " + units],
      ["Closing value", value],
    ]) +
    registerPage(
      [
        "Date",
        "Voucher",
        "Location",
        "In",
        "Out",
        "On hand",
        "Value change",
        "Value",
        "Avg. cost",
      ],
      records,
      ({ d, m, qty, value }) => [
        "doc:" + d.id,
        d.day,
        d.number,
        esc(m.warehouse),
        Math.max(0, m.qty) / 1000,
        Math.max(0, -m.qty) / 1000,
        qty / 1000,
        money(m.value),
        money(value),
        qty ? money(Math.round((value * 1000) / qty)) : "N/A",
      ],
      all,
    )
  );
}

function taxBooks(entries, docs, all) {
  const register = [];
  for (const d of docs) {
    const original = S.d[d.original] || d;
    const k = original.kind;
    if (original.data.opening) continue;
    const expense = k === "expense" && original.data.pricing;
    if (!expense && !["sale", "pos", "credit", "purchase", "debit"].includes(k))
      continue;
    const purchase = !!expense || ["purchase", "debit"].includes(k);
    const sign =
      (d.original ? -1 : 1) * (["credit", "debit"].includes(k) ? -1 : 1);
    const base = [0, 0, 0];
    if (expense) base[0] = original.data.net;
    else
      for (const l of original.data.lines)
        base[l.taxable ? 0 : l.zero_rated ? 1 : 2] += l.net;
    register.push({
      d,
      original,
      purchase,
      amounts: [...base, original.tax, original.total].map((v) => v * sign),
    });
  }
  const sales = register.filter((r) => !r.purchase),
    purchases = register.filter((r) => r.purchase);
  const totals = (rows) =>
    rows.reduce(
      (out, r) => out.map((v, i) => v + r.amounts[i]),
      [0, 0, 0, 0, 0],
    );
  const sale = totals(sales),
    buy = totals(purchases);
  const labels = ["Taxable", "Zero-rated", "Exempt", "VAT", "Gross"];
  if (tab === "VAT summary") {
    const opening = entries.filter((e) => e.doc.day < rangeFrom);
    const taxBalance = (list) =>
      -sum(
        list.filter((e) => ["1300", "2100"].includes(e.code)),
        (e) => e.amount,
      );
    const before = taxBalance(opening),
      after = taxBalance(entries);
    const settled = sum(
      docs.filter((d) => (S.d[d.original] || d).kind === "tax_payment"),
      (d) =>
        sum(
          d.entries.filter((e) =>
            ["1300", "2100"].includes(S.a[e.account].code),
          ),
          (e) => e.amount,
        ),
    );
    const migrated = taxBalance(
      entries.filter(
        (e) =>
          e.doc.day >= rangeFrom &&
          (S.d[e.doc.original] || e.doc).data.opening_tax,
      ),
    );
    const net = sale[3] - buy[3],
      expected = before + migrated + net - settled;
    return (
      bookMetrics([
        ["Output VAT", sale[3]],
        ["Input VAT", buy[3]],
        ["Period net", net],
        [after >= 0 ? "Closing payable" : "Closing credit", Math.abs(after)],
      ]) +
      table(
        ["Register", ...labels],
        [
          [
            "bookTab:Sales register",
            "Sales less returns",
            ...sale.map((v) => money(v)),
          ],
          [
            "bookTab:Purchase register",
            "Purchases and expenses less returns",
            ...buy.map((v) => money(v)),
          ],
        ],
      ) +
      table(
        ["VAT reconciliation", "NPR"],
        [
          ["", "Opening payable (credit negative)", money(before)],
          ["", "Imported VAT balances (net of reversals)", money(migrated)],
          ["", "Net VAT on transactions", money(net)],
          ["", "Less payments (net of reversals)", money(settled)],
          ["", "Expected closing balance", money(expected)],
          ["", "Ledger balance", money(after)],
          ["", "Difference", money(after - expected)],
        ],
      )
    );
  }
  const purchasesOnly = tab === "Purchase register",
    rows = purchasesOnly ? purchases : sales;
  const amounts = purchasesOnly ? buy : sale;
  return (
    bookMetrics([
      ["Taxable", amounts[0]],
      ["Zero-rated + exempt", amounts[1] + amounts[2]],
      ["VAT", amounts[3]],
      ["Gross", amounts[4]],
    ]) +
    registerPage(
      [
        "Date",
        "Voucher",
        "Reference",
        "Party / memo",
        "PAN",
        "Rate",
        ...labels,
      ],
      rows,
      ({ d, original, amounts }) => [
        "doc:" + d.id,
        d.day,
        d.number,
        esc(
          d.original
            ? original.number
            : original.data.reference || original.data.original || "N/A",
        ),
        esc(partyName(original)),
        esc(original.data.party?.[1] || "N/A"),
        original.data.vat / 100 + "%",
        ...amounts.map((v) => money(v)),
      ],
      all,
    )
  );
}

function performanceReport(entries, during) {
  if (tab === "Group balances") {
    const groups = new Map();
    for (const e of entries) {
      const a = S.a[e.account];
      let name = a.kind;
      for (const part of (a.group || a.book || "General").split("/")) {
        name += " · " + part.trim();
        const values = groups.get(name) || [0, 0, 0];
        values[e.doc.day < rangeFrom ? 0 : e.amount > 0 ? 1 : 2] += e.amount;
        groups.set(name, values);
      }
    }
    return table(
      [
        "Group (includes subgroups)",
        "Opening (Dr +)",
        "Debit",
        "Credit",
        "Closing (Dr +)",
      ],
      [...groups]
        .sort()
        .map(([name, [o, d, c]]) => [
          "",
          esc(name),
          money(o),
          money(d),
          money(-c),
          money(o + d + c),
        ]),
    );
  }
  const activity = during.filter((e) => e.doc.kind !== "year_end");
  if (tab === "Cost centres") {
    const groups = new Map([
      [0, ["Unassigned", 0, 0]],
      ...S.projects.map((p) => [p.id, [p.name, 0, 0]]),
    ]);
    for (const e of activity) {
      for (const [id, value] of projectShares(e)) {
        const g = groups.get(id);
        if (e.kind === "Income") g[1] -= value;
        if (e.kind === "Expense") g[2] += value;
      }
    }
    return table(
      ["Project", "Income", "Expenses", "Result"],
      [...groups.values()].map(([name, inc, cost]) => [
        "",
        esc(name),
        money(inc),
        money(cost),
        money(inc - cost),
      ]),
    );
  }
  const total = (list, k) =>
    sum(
      list.filter((e) => e.kind === k || e.code === k),
      (e) => e.amount,
    );
  const revenue = -total(activity, "4000"),
    gross = revenue - total(activity, "5000"),
    income = -total(activity, "Income"),
    result = income - total(activity, "Expense");
  const assets = total(entries, "Asset"),
    liabilities = -total(entries, "Liability"),
    equity = assets - liabilities;
  const ratio = (n, d, pct = false) =>
    d <= 0 ? "N/A" : ((n / d) * (pct ? 100 : 1)).toFixed(2) + (pct ? "%" : "×");
  return (
    table(
      ["Measure", "Calculation", "Result"],
      [
        ["", "Gross profit", "Sales less cost of goods sold", money(gross)],
        [
          "",
          "Gross margin",
          "Gross profit / sales",
          ratio(gross, revenue, true),
        ],
        [
          "",
          "Net margin",
          "Net result / total income",
          ratio(result, income, true),
        ],
        [
          "",
          "Expense ratio",
          "Expenses / total income",
          ratio(total(activity, "Expense"), income, true),
        ],
        [
          "",
          "Liabilities to equity",
          "Total liabilities / closing net assets",
          ratio(liabilities, equity),
        ],
        [
          "",
          "Liabilities to assets",
          "Total liabilities / total assets",
          ratio(liabilities, assets, true),
        ],
        ["", "Net assets", "Assets less liabilities", money(equity)],
      ],
    ) +
    '<p class="bar">Period results exclude closing entries. Ratios with a zero or negative denominator are omitted.</p>'
  );
}
