"use strict";
function billingView() {
  const tabs = [
    "Invoices",
    "Day close",
    "Price lists",
    "Batches & serials",
    "Reorder",
    "Cheques",
    "Performance",
  ];
  if (!tabs.includes(tab)) tab = tabs[0];
  const active = S.shifts.find(
    (s) => !s.ended && s.cashier__username === S.username,
  );
  const actions =
    actionBtn(
      active ? "Close register" : "Open register",
      active ? "close_shift" : "open_shift",
    ) +
    button("Held bills", "drafts", "pause") +
    create("sale", "Credit invoice") +
    create("pos", "POS sale");
  const today = S.entries.filter(
    (e) => e.doc.day === S.today && e.doc.kind !== "year_end",
  );
  const sales = -sum(
    today.filter((e) => e.code === "4000"),
    (e) => e.amount,
  );
  const profit = -sum(
    today.filter((e) => ["Expense", "Income"].includes(e.kind)),
    (e) => e.amount,
  );
  const cards = [
    ["Today's net sales", sales],
    ["Today's net profit", profit],
    ["Customer dues", S.balances.get("1100") || 0],
    ["Supplier dues", -(S.balances.get("2000") || 0)],
  ];
  let body = "",
    tools = "";
  switch (tab) {
    case "Day close":
      if (
        S.write &&
        !S.access.denied?.includes("funds") &&
        drawerChoices().length
      )
        tools = button("Cash in / out", "drawerTransfer", "arrow-left-right");
      body = dayClosing();
      break;
    case "Invoices":
      if (ownerOnly())
        tools = button("Bill layout", "new:bill_layout", "settings");
      body = documents(
        S.docs.filter((d) => ["sale", "pos", "credit"].includes(d.kind)),
      );
      break;
    case "Price lists":
      tools = ownerOnly() ? create("price_rule", "Set price") : "";
      body = table(
        ["SKU", "Item", "Tier", "Customer", "Rate (NPR)"],
        S.prices.map((r) => [
          "",
          esc(S.i[r.product_id].sku),
          esc(S.i[r.product_id].name),
          esc(r.tier),
          esc(S.p[r.customer_id]?.name || "All"),
          money(r.price),
        ]),
      );
      break;
    case "Batches & serials": {
      const index = new Map();
      for (const moves of S.stockIndex.values())
        for (const m of moves)
          if (m.lot) {
            if (!index.has(m.lot)) index.set(m.lot, new Map());
            const w = index.get(m.lot);
            w.set(m.warehouse, (w.get(m.warehouse) || 0) + m.qty);
          }
      const lots = [...S.lots].sort((a, b) =>
        (a.expiry || "z").localeCompare(b.expiry || "z"),
      );
      body = table(
        [
          "Item",
          "Batch / serial",
          "Location",
          "Units",
          "Made",
          "Expiry",
          "Status",
        ],
        lots.flatMap((l) =>
          [...(index.get(l.id) || [])].map(([w, q]) => [
            "trace:" + l.id,
            esc(S.i[l.product_id].name),
            esc(l.code),
            esc(w),
            q / 1000,
            l.manufactured || "N/A",
            l.expiry || "N/A",
            !q
              ? badge("Depleted", "blue")
              : l.expiry && l.expiry < S.today
                ? badge("Expired", "red")
                : l.expiry && l.expiry <= shift(S.today, 30)
                  ? badge("Within 30 days", "amber")
                  : badge("Available"),
          ]),
        ),
      );
      break;
    }
    case "Reorder": {
      const sold = new Map(),
        last = new Map(),
        vendors = new Map();
      for (const d of S.docs)
        if (
          !d.reversed &&
          ["sale", "pos", "purchase", "credit"].includes(d.kind)
        )
          for (const l of d.data.lines || []) {
            if (d.kind === "purchase") {
              if (!vendors.has(l.product)) vendors.set(l.product, new Map());
              const prices = vendors.get(l.product);
              if (!prices.has(d.party))
                prices.set(d.party, (l.net * 1000) / l.qty);
            } else {
              if (d.kind !== "credit" && !last.has(l.product))
                last.set(l.product, d.day);
              if (d.day >= shift(S.today, -29))
                sold.set(
                  l.product,
                  (sold.get(l.product) || 0) +
                    ((d.kind === "credit" ? -1 : 1) * l.qty) / 1000,
                );
            }
          }
      body =
        '<div class="bar">Suggested units cover 30 days of net sales plus the low stock threshold.</div>' +
        table(
          [
            "Stock item",
            "Available",
            "Sold · 30 days",
            "Last sale",
            "Suggested",
            "Latest unit costs by supplier (NPR)",
          ],
          S.items
            .filter((p) => p.stock)
            .map((p) => {
              const q = quantity(p),
                units = sold.get(p.id) || 0;
              return [
                "product:" + p.id,
                esc(p.name),
                q,
                Number(units.toFixed(3)),
                !last.has(p.id)
                  ? badge("Never sold", "blue")
                  : last.get(p.id) < shift(S.today, -90)
                    ? badge(last.get(p.id), "amber")
                    : last.get(p.id),
                Math.max(
                  0,
                  Math.ceil(Math.max(0, units) + p.reorder - q - 1e-8),
                ),
                [...(vendors.get(p.id) || [])]
                  .sort((a, b) => a[1] - b[1])
                  .map(([id, price]) => esc(S.p[id].name) + " · " + fmt(price))
                  .join("<br>"),
              ];
            }),
        );
      break;
    }
    case "Cheques":
      tools = create("cheque", "Record cheque");
      body = table(
        ["Cheque", "Bill", "Bank", "Due", "NPR", "Status", ""],
        S.cheques.map((c) => [
          "",
          button(esc(c.number), "chequePrint:" + c.id, "printer", "link"),
          button(S.d[c.bill_id].number, "doc:" + c.bill_id, "", "link"),
          esc(S.a[c.bank_id].name),
          c.due,
          money(c.amount),
          badge(
            c.status,
            c.status === "Pending" && c.due <= S.today ? "amber" : "",
          ),
          c.settlement_id
            ? button(S.d[c.settlement_id].number, "doc:" + c.settlement_id) +
              (S.write && c.status === "Deposited"
                ? button("Bounce", "new:bounce:" + c.id)
                : "")
            : S.write && c.status === "Pending"
              ? button("Process", "new:cheque_action:" + c.id)
              : "",
        ]),
      );
      break;
    case "Performance": {
      const totals = new Map(),
        products = new Map();
      for (const e of S.entries) {
        if (e.doc.kind === "year_end") continue;
        const key = e.doc.day.slice(0, 7);
        if (!totals.has(key))
          totals.set(key, { sales: 0, expenses: 0, profit: 0 });
        const t = totals.get(key);
        if (e.code === "4000") t.sales -= e.amount;
        if (e.kind === "Expense") t.expenses += e.amount;
        if (["Income", "Expense"].includes(e.kind)) t.profit -= e.amount;
      }
      for (const d of S.docs)
        if (
          !d.reversed &&
          d.day >= S.fy &&
          ["sale", "pos", "credit"].includes(d.kind)
        )
          for (const l of d.data.lines || [])
            products.set(
              l.product,
              (products.get(l.product) || 0) +
                l.net * (d.kind === "credit" ? -1 : 1),
            );
      body =
        table(
          [
            "Month (AD)",
            "Net sales",
            "Expenses incl. cost of sales",
            "Net profit",
          ],
          [...totals].map(([m, t]) => [
            "",
            m,
            money(t.sales),
            money(t.expenses),
            money(t.profit),
          ]),
        ) +
        table(
          ["Current fiscal year · items by net sales", "NPR"],
          [...products]
            .sort((a, b) => b[1] - a[1])
            .map(([id, n]) => ["product:" + id, esc(S.i[id].name), money(n)]),
        );
      break;
    }
  }
  return (
    heading(
      "Billing",
      (active ? "Register #" + active.id + " open" : "No open register") +
        " · F2 POS · F4 Credit invoice · NPR",
      actions,
    ) +
    (tab === "Day close"
      ? ""
      : '<div class="billStats">' +
        cards
          .map(
            ([label, v]) =>
              "<article><small>" +
              label +
              "</small><strong>" +
              fmt(v) +
              "</strong></article>",
          )
          .join("") +
        "</div>") +
    '<article class="sheet"><div class="tools"><div class="tabs">' +
    tabs
      .map((l) => button(l, "tab:" + l, "", l === tab ? "selected" : ""))
      .join("") +
    "</div>" +
    tools +
    button("CSV", "csv", "download", "bare") +
    "</div>" +
    (tab === "Day close"
      ? ""
      : '<div class="bar"><input id="filter" placeholder="Filter records…" aria-label="Filter records"></div>') +
    body +
    "</article>"
  );
}
function tradeForm(kind, id) {
  let title, fields;
  if (kind === "price_rule") {
    title = "Set selling price";
    fields =
      itemField("product", "Item", true) +
      select(
        "tier",
        "Price list",
        ["Wholesale", "Dealer", "Customer"].map((t) => [t, t]),
      ) +
      select(
        "customer",
        "For customer pricing",
        [
          ["0", "All"],
          ...S.parties
            .filter((p) => p.kind === "customer")
            .map((p) => [p.id, p.name]),
        ],
        "0",
        "",
      ) +
      input("price", "NPR (zero removes rule)", "", "number");
  } else if (kind === "cheque") {
    title = "Record cheque";
    fields =
      select(
        "bill",
        "Open invoice or bill",
        S.open.map((d) => [
          d.id,
          d.number + " · " + partyName(d) + " · " + fmt(d.balance),
        ]),
      ) +
      cashField("bank", "Bank account", "bank") +
      input("number", "Cheque number") +
      input("due", "Cheque date", S.today, "date") +
      input("amount", "Amount (NPR)", "", "number") +
      '<p class="full">Pending cheques do not settle bills. Process the cheque when presented, then reconcile the bank entry.</p>';
  } else {
    const c = S.cheques.find((x) => x.id == id);
    title = "Process cheque " + esc(c.number);
    fields =
      hidden("id", id) +
      select("status", "Action", [
        [
          "Deposited",
          "Post " +
            (S.d[c.bill_id].kind === "sale" ? "receipt" : "payment") +
            " today",
        ],
        ["Bounced", "Bounced before posting"],
        ["Cancelled", "Cancel cheque"],
      ]) +
      "<p>NPR " +
      fmt(c.amount) +
      " · " +
      c.due +
      "</p>";
  }
  show(
    title,
    '<form data-type="' +
      kind +
      '"><div class="fields">' +
      fields +
      '</div><div class="error" role="alert"></div><footer>' +
      button("Cancel", "close") +
      '<button class="primary">Save</button></footer></form>',
  );
}
function pricingTier() {
  return select(
    "tier",
    "Suggested rates (NPR)",
    [
      ["Retail", "Retail / customer"],
      ["Wholesale", "Wholesale"],
      ["Dealer", "Dealer"],
    ],
    "Retail",
    "",
  );
}
function suggestedRate(f, p) {
  const tier = f.elements.namedItem("tier")?.value;
  if (!tier || f.elements.namedItem("currency")?.value !== "NPR")
    return p.price / 100;
  const rule = S.prices.find(
    (r) =>
      r.product_id === p.id &&
      (tier === "Retail"
        ? r.customer_id && r.customer_id == f.elements.namedItem("party")?.value
        : r.tier === tier),
  );
  return (rule?.price ?? p.price) / 100;
}
function lotFields(p, purchase, suffix = "") {
  if (!p || p.tracking === "none") return "";
  return (
    input(
      "lot" + suffix,
      esc(p.sku) + (p.tracking === "serial" ? " · serial / IMEI" : " · batch"),
      "",
      "text",
      p.tracking === "serial"
        ? 'maxlength=6000 placeholder="S1,S2"'
        : 'maxlength=6000 placeholder="A or A:2,B:3"',
    ) +
    (purchase
      ? input("manufactured" + suffix, "Manufactured", "", "date", "", true) +
        input("expiry" + suffix, "Expiry", "", "date", "", true)
      : "")
  );
}
function trackingInputs(line) {
  const kind = line.closest("form").dataset.type;
  if (["produce", "wip_start"].includes(kind)) {
    const slot = line.querySelector("span");
    slot.innerHTML = lotFields(
      S.i[line.querySelector("[name=product]").value],
      false,
    );
    return;
  }
  if (!["purchase", "sale", "pos", "quote"].includes(kind)) return;
  line.querySelector(".lotFields")?.remove();
  const p = S.i[line.querySelector("[name=product]").value];
  if (!p) return;
  const fields =
    (kind === "quote" ? "" : lotFields(p, kind === "purchase")) +
    (Object.keys(p.units).length
      ? optionalSelect(
          "pack",
          "Pack",
          Object.entries(p.units).map(([n, k]) => [n, n + " × " + k]),
          esc(p.unit),
        )
      : "") +
    (p.buy && kind !== "purchase"
      ? select(
          "promotion",
          "Buy " + p.buy + " get " + p.free + " free",
          yn,
          "no",
          "",
        )
      : "");
  if (fields)
    line.insertAdjacentHTML(
      "beforeend",
      '<div class="full fields lotFields">' + fields + "</div>",
    );
}
function denominationFields() {
  return (
    '<details class="full"><summary>Count by denomination</summary><div class="fields">' +
    [1000, 500, 100, 50, 20, 10, 5, 2, 1]
      .map((n) => input("note_" + n, "NPR " + n, "", "number", "", true))
      .join("") +
    "</div></details>"
  );
}
document.addEventListener("input", (e) => {
  if (e.target.name?.startsWith("note_")) {
    const f = e.target.form;
    f.elements.counted.value = sum(
      [...f.querySelectorAll("[name^=note_]")],
      (el) => Number(el.name.slice(5)) * Number(el.value),
    );
  }
});
document.addEventListener("keydown", (e) => {
  if (
    page !== "billing" ||
    (!S.write &&
      !(S.role === "Cashier" && S.shifts.length && S.items.length)) ||
    e.repeat
  )
    return;
  if (S.role === "Cashier" && e.key === "F4") return;
  if (!modal.open && ["F2", "F4"].includes(e.key)) {
    e.preventDefault();
    checkpoints.open(e.key === "F2" ? "pos" : "sale");
    $("#scanSku")?.focus();
  }
  if (modal.open && $("#scanSku") && e.key === "F8") {
    e.preventDefault();
    go("hold");
  }
});

function billingDetail(d) {
  if (
    !d.data.lines ||
    !["sale", "pos", "purchase", "quote", "credit", "debit"].includes(d.kind)
  )
    return "";
  const payments = (d.data.tenders || [])
    .map((t) => esc(t.name) + " · NPR " + fmt(t.amount))
    .join("<br>");
  const margin =
    d.total -
    d.tax -
    (d.data.rounding || 0) +
    sum(S.d[d.data.note]?.moves || d.moves, (m) => m.value);
  return (
    (payments
      ? "<p>" + payments + " " + esc(d.data.payment_ref) + "</p>"
      : "") +
    (d.data.bill_discount
      ? "<p>Invoice discount " +
        esc(d.data.currency) +
        " " +
        fmt(d.data.bill_discount) +
        " included in line discounts.</p>"
      : "") +
    '<div class="internal">' +
    (S.role !== "Cashier" && ["sale", "pos"].includes(d.kind) && !d.reversed
      ? "<p>Gross profit before service costs · NPR " + fmt(margin) + "</p>"
      : "") +
    '<div class="actions">' +
    choose(
      "billPaper",
      { A4: "A4", A5: "A5", thermal80: "80 mm", thermal58: "58 mm" },
      d.data.layout?.paper || "A4",
    ) +
    button("Print / PDF", "billPrint:" + d.id, "printer") +
    "</div></div>"
  );
}
async function printBill(id) {
  const d = S.d[id],
    paper = $("#billPaper").value;
  if (!["A4", "A5", "thermal80", "thermal58"].includes(paper)) return;
  const receipt = document.createElement("div");
  receipt.id = "billReceipt";
  receipt.className = paper;
  const entity = (v) =>
    v
      ? "<b>" +
        esc(v[0]) +
        "</b><br>" +
        esc(v[2]) +
        (v[1] ? " · PAN " + esc(v[1]) : "")
      : "";
  const pair = (a, b) =>
    '<div class="billPair"><span>' + a + "</span><b>" + b + "</b></div>";
  const layout = d.data.layout || {};
  receipt.innerHTML =
    (layout.heading ? "<h3>" + esc(layout.heading) + "</h3>" : "") +
    "<h2>" +
    esc(kinds[d.kind]) +
    (d.data.bilingual
      ? " · " +
        ({
          sale: "बिक्री बीजक",
          quote: "मूल्य प्रस्ताव",
          pos: "नगद बिक्री",
          credit: "क्रेडिट नोट",
        }[d.kind] || "")
      : "") +
    (d.reversed ? " · REVERSED" : "") +
    "</h2>" +
    entity(d.data.issuer) +
    "<hr>" +
    pair(d.number, d.day) +
    "BS " +
    d.bs +
    (d.due ? " · Due " + d.due : "") +
    "<p>" +
    entity(d.data.party) +
    "</p>" +
    esc(d.data.reference || d.data.original) +
    "<hr>" +
    d.data.lines
      .map(
        (l) =>
          "<section>" +
          pair(esc(l.name), fmt(l.net + l.tax)) +
          (l.lot ? esc(l.lot) + " " + esc(l.expiry) + "<br>" : "") +
          billedUnits(l) +
          " × " +
          esc(d.data.currency || "NPR") +
          " " +
          fmt(l.price) +
          (l.discount ? " − " + fmt(l.discount) : "") +
          "<br>" +
          (l.taxable
            ? "VAT " + fmt(l.tax)
            : l.zero_rated
              ? "Zero-rated"
              : "Exempt") +
          "</section>",
      )
      .join("") +
    "<hr>" +
    pair(
      d.data.bilingual ? "Net · खुद रकम" : "Net",
      fmt(d.total - d.tax - (d.data.rounding || 0)),
    ) +
    pair(
      (d.data.bilingual ? "VAT · मू.अ.कर " : "VAT ") + d.data.vat / 100 + "%",
      fmt(d.tax),
    ) +
    (d.data.rounding ? pair("Rounding", fmt(d.data.rounding)) : "") +
    pair(d.data.bilingual ? "Total NPR · जम्मा" : "Total NPR", fmt(d.total)) +
    (d.data.tenders || [])
      .map((t) => pair(esc(t.name), fmt(t.amount)))
      .join("") +
    esc(d.data.payment_ref) +
    (d.kind === "sale" && !d.reversed
      ? pair("Outstanding", fmt(d.balance))
      : "") +
    "<p>Rates " +
    (d.data.pricing === "inclusive" ? "include" : "exclude") +
    " VAT. Totals in NPR.</p>" +
    esc(d.memo) +
    (layout.footer ? "<hr>" + esc(layout.footer) : "");
  if (layout.logo) {
    const logo = new Image(160, 64);
    const source = $("#billPaper");
    logo.src = "/logo/" + layout.logo + "/";
    await logo.decode();
    if (!source.isConnected || !modal.open) return;
    receipt.prepend(logo);
  }
  const style = document.createElement("style");
  style.textContent =
    "@page { margin:" +
    (paper.startsWith("thermal") ? "2mm" : "10mm;size:" + paper) +
    " }";
  document.head.append(style);
  document.body.append(receipt);
  try {
    window.print();
  } finally {
    receipt.remove();
    style.remove();
  }
}

async function calendarEntry(target) {
  const panel = document.createElement("dialog");
  panel.innerHTML =
    '<div class="inside"><h2>Bikram Sambat</h2><label>BS date (YYYY-MM-DD)<input id="bsEntry" placeholder="2082-01-01" maxlength="10"></label><p class="error" role="alert"></p><footer><button type="button">Cancel</button><button class="primary" type="button">Use date</button></footer></div>';
  document.body.append(panel);
  panel.addEventListener("close", () => panel.remove(), { once: true });
  panel.querySelector("button").onclick = () => panel.close();
  panel.showModal();
  const field = panel.querySelector("input");
  const apply = async () => {
    try {
      const value = field.value
        .trim()
        .replace(/[०-९]/g, (d) => d.charCodeAt(0) - 2406);
      if (!value) throw Error("Enter a BS date.");
      const result = await api({ action: "calendar", bs: value });
      if (!panel.open || !target.isConnected) return;
      target.value = result.ad;
      target.dispatchEvent(new Event("input", { bubbles: true }));
      target.dispatchEvent(new Event("change", { bubbles: true }));
      panel.close();
    } catch (e) {
      panel.querySelector(".error").textContent = e.message;
    }
  };
  field.onkeydown = (e) => {
    if (e.key === "Enter") apply();
  };
  panel.querySelector("button.primary").onclick = apply;
  if (target.value)
    try {
      const result = await api({ action: "calendar", ad: target.value });
      if (!field.value) field.placeholder = result.bs;
    } catch {
      field.placeholder = "YYYY-MM-DD";
    }
}

function layoutForm() {
  const l = S.layout || {};
  const fields =
    input(
      "heading",
      "Heading",
      l.heading || "",
      "text",
      "maxlength=100",
      true,
    ) +
    select(
      "paper",
      "Default paper",
      [
        ["A4", "A4"],
        ["A5", "A5"],
        ["thermal80", "80 mm"],
        ["thermal58", "58 mm"],
      ],
      l.paper || "A4",
      "",
    ) +
    input(
      "footer",
      "Payment details or footer",
      l.footer || "",
      "text",
      "maxlength=350",
      true,
    ) +
    select(
      "remove_logo",
      "Existing logo",
      [
        ["no", "Keep"],
        ["yes", "Remove"],
      ],
      "no",
      "",
    ) +
    '<label>Replace logo (PNG or JPEG, up to 1 MB)<input type="file" name="logo" accept="image/png,image/jpeg"></label>';
  show(
    "Bill layout",
    '<p>Applies to new invoices, quotations, POS sales and credit notes. Use Print / PDF on the voucher.</p><form data-type="bill_layout"><div class="fields">' +
      fields +
      '</div><div class="error" role="alert"></div><footer><button class="primary">Save layout</button></footer></form>',
  );
}
async function encodeLogo(data) {
  const file = data.logo;
  delete data.logo;
  if (!file?.size) return;
  if (file.size > 1000000 || !["image/png", "image/jpeg"].includes(file.type))
    throw Error("Choose a PNG or JPEG up to 1 MB.");
  const source = await createImageBitmap(file);
  const surface = document.createElement("canvas");
  surface.width = 160;
  surface.height = 64;
  const ctx = surface.getContext("2d");
  const scale = Math.min(160 / source.width, 64 / source.height);
  const w = source.width * scale,
    h = source.height * scale;
  ctx.drawImage(source, (160 - w) / 2, (64 - h) / 2, w, h);
  source.close();
  data.pixels = btoa(
    String.fromCharCode(...ctx.getImageData(0, 0, 160, 64).data),
  );
}

function barcodeLabel(id) {
  const p = S.i[id];
  // Code 39. Each character has nine alternating bars and spaces, three wide.
  const alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%*";
  const widths = [
    0x034, 0x121, 0x061, 0x160, 0x031, 0x130, 0x070, 0x025, 0x124, 0x064, 0x109,
    0x049, 0x148, 0x019, 0x118, 0x058, 0x00d, 0x10c, 0x04c, 0x01c, 0x103, 0x043,
    0x142, 0x013, 0x112, 0x052, 0x007, 0x106, 0x046, 0x016, 0x181, 0x0c1, 0x1c0,
    0x091, 0x190, 0x0d0, 0x085, 0x184, 0x0c4, 0x0a8, 0x0a2, 0x08a, 0x02a, 0x094,
  ];
  if (
    !p.sku ||
    p.sku.includes("*") ||
    [...p.sku].some((c) => !alphabet.includes(c))
  )
    return toast("Code 39 supports A–Z, digits, spaces and - . $ / + %");
  let x = 12,
    bars = "";
  for (const ch of "*" + p.sku + "*") {
    const pattern = widths[alphabet.indexOf(ch)];
    for (let i = 0; i < 9; i++) {
      const w = pattern & (256 >> i) ? 3 : 1;
      if (i % 2 === 0)
        bars += '<rect x="' + x + '" width="' + w + '" height="60"/>';
      x += w;
    }
    x++;
  }
  show(
    "Barcode label",
    '<div class="skuLabel"><b>' +
      esc(p.name) +
      '</b><svg xmlns="http://www.w3.org/2000/svg" style="width:' +
      x * 0.25 +
      'mm;max-width:100%;display:block;margin:auto" viewBox="0 0 ' +
      (x + 12) +
      ' 60">' +
      bars +
      "</svg>" +
      esc(p.sku) +
      " · NPR " +
      fmt(p.price) +
      "</div><footer>" +
      button("Print", "print", "printer") +
      "</footer>",
    true,
  );
}

function addTender(index) {
  const box = $("#extraPayments");
  if (!box) return;
  if (index === undefined) {
    const count = S.accounts.filter((a) => a.book).length;
    if (box.childElementCount >= count - 1)
      return toast("Use each account once.");
    index = 0;
    while ($("#tender" + index)) index++;
  }
  box.insertAdjacentHTML(
    "beforeend",
    '<div class="extraTender" id="tender' +
      index +
      '">' +
      select(
        "extraAccount" + index,
        "Payment account",
        S.accounts
          .filter((a) => a.book)
          .map((a) => [a.code, a.code + " · " + a.name]),
      ) +
      input("extraPaid" + index, "Payment (NPR)", "", "number") +
      button("Remove", "removeTender:" + index, "", "link") +
      "</div>",
  );
  icons();
}
function drawerTotals() {
  const totals = new Map();
  for (const d of S.docs) {
    if (!d.data.shift || d.reversed) continue;
    const value = sum(d.entries, (e) =>
      S.a[e.account].book === "cash" ? e.amount : 0,
    );
    totals.set(d.data.shift, (totals.get(d.data.shift) || 0) + value);
  }
  return totals;
}
function registerCount() {
  const active = S.shifts.find(
    (s) => s.cashier__username === S.username && !s.ended,
  );
  if (!active) return "";
  const expected =
    active.expected ?? active.opening + (drawerTotals().get(active.id) || 0);
  return (
    input("expected_shift", "Register", active.id, "text", "readonly") +
    input(
      "expected_drawer",
      "Expected cash (NPR)",
      (expected / 100).toFixed(2),
      "text",
      "readonly",
    ) +
    '<div class="full" id="countDifference" role="status"></div>'
  );
}
let closeDay = "",
  closeCashier = "";
function dayClosing() {
  closeDay ||= S.today;
  const users = new Set(S.shifts.map((s) => s.cashier__username));
  const original = (d) => S.d[d.original] || d;
  const methods = new Map(),
    sales = [],
    days = new Map();
  const dayOf = new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Kathmandu",
  });
  const cash = drawerTotals();
  for (const d of S.docs) {
    const source = original(d);
    if (!["pos", "credit", "sale"].includes(source.kind) || source.data.opening)
      continue;
    users.add(source.author);
    if (d.day !== closeDay || (closeCashier && source.author !== closeCashier))
      continue;
    const sign = (d.original ? -1 : 1) * (source.kind === "credit" ? -1 : 1);
    const group = days.get(source.kind) || { count: 0, total: 0, tax: 0 };
    group.count++;
    group.total += sign * d.total;
    group.tax += sign * d.tax;
    days.set(source.kind, group);
    for (const e of d.entries) {
      const a = S.a[e.account];
      if (!a.book) continue;
      const row = methods.get(a.id) || { name: a.name, inflow: 0, outflow: 0 };
      if (e.amount > 0) row.inflow += e.amount;
      else row.outflow -= e.amount;
      methods.set(a.id, row);
    }
    sales.push([
      "doc:" + d.id,
      esc(d.number),
      esc(source.author),
      esc(kinds[d.kind]),
      esc(source.data.payment_ref || ""),
      money(sign * d.tax),
      money(sign * d.total),
    ]);
  }
  const shifts = S.shifts.filter(
    (s) =>
      (!closeCashier || s.cashier__username === closeCashier) &&
      dayOf.format(new Date(s.started)) <= closeDay &&
      (!s.ended || dayOf.format(new Date(s.ended)) >= closeDay),
  );
  const totals = [...days.values()];
  return (
    '<div class="bar reviewFilters">' +
    input(
      "closeDay",
      "Business date",
      closeDay,
      "date",
      'max="' + S.today + '"',
    ) +
    select(
      "closeCashier",
      "Cashier",
      [["", "All cashiers"], ...[...users].sort().map((u) => [u, u])],
      closeCashier,
      "",
    ) +
    "</div>" +
    table(
      ["Sales", "Vouchers", "VAT", "With VAT"],
      [
        ...[...days].map(([k, v]) => [
          "",
          esc(kinds[k]),
          v.count,
          money(v.tax),
          money(v.total),
        ]),
        [
          "",
          "<b>Net billed</b>",
          sales.length,
          money(sum(totals, (v) => v.tax)),
          money(sum(totals, (v) => v.total)),
        ],
      ],
    ) +
    table(
      ["POS and refunds", "Received", "Paid out", "Net"],
      [...methods.values()].map((v) => [
        "",
        esc(v.name),
        money(v.inflow),
        money(v.outflow),
        money(v.inflow - v.outflow),
      ]),
    ) +
    '<div class="bar"><b>Register shifts</b>Full shift amounts</div>' +
    table(
      ["Register", "Cashier", "Opening", "Expected", "Counted", "Difference"],
      shifts.map((s) => {
        const exp = s.ended ? s.expected : s.opening + (cash.get(s.id) || 0);
        const difference = s.counted - exp;
        return [
          "shift:" + s.id,
          "#" + s.id,
          esc(s.cashier__username),
          money(s.opening),
          money(exp),
          s.ended ? money(s.counted) : badge("Open", "blue"),
          s.ended ? badge(fmt(difference), difference ? "red" : "") : "",
        ];
      }),
    ) +
    table(["Voucher", "Cashier", "Type", "Reference", "VAT", "With VAT"], sales)
  );
}
document.addEventListener("change", (e) => {
  if (e.target.name === "closeDay" && e.target.value) closeDay = e.target.value;
  else if (e.target.name === "closeCashier") closeCashier = e.target.value;
  else return;
  render();
});
document.addEventListener("input", (e) => {
  const box = $("#countDifference");
  if (!box || !e.target.form) return;
  const f = e.target.form.elements;
  if (!f.counted || !f.expected_drawer) return;
  const diff =
    Math.round(Number(f.counted.value) * 100) -
    Math.round(Number(f.expected_drawer.value) * 100);
  box.textContent = f.counted.value ? "Difference NPR " + fmt(diff) : "";
});

function counterView() {
  page = "billing";
  const active = S.shifts[0];
  document.title = "Sales counter · Khata ERP";
  $("#app").innerHTML =
    '<section class="portal">' +
    heading(
      esc(S.company.name),
      esc(S.username) + " · Cashier",
      S.companies
        .filter((c) => c.id !== S.company.id)
        .map((c) => button(esc(c.name), "switch:" + c.id))
        .join("") +
        button("Password", "new:change_password", "key-round") +
        (S.mfa ? "" : button("Set up MFA", "new:begin_mfa", "shield")) +
        button("Sign out", "logout", "log-out"),
    ) +
    '<article class="sheet"><div class="tools"><h2>' +
    (active
      ? "Register #" + active.id + " · NPR " + fmt(active.expected)
      : "Register closed") +
    '</h2><div class="actions">' +
    button('<span id="drafts">Held bills</span>', "drafts", "files") +
    (active
      ? button("Close register", "new:close_shift") +
        (S.items.length
          ? button("POS sale · F2", "new:pos", "plus", "primary")
          : "No priced items")
      : button("Open register", "new:open_shift", "lock-open", "primary")) +
    "</div></div>" +
    table(
      ["Recent sales", "Date", "Reference", "VAT", "NPR"],
      S.docs.map((d) => [
        "doc:" + d.id,
        esc(d.number) + (d.reversed ? " " + badge("Reversed", "amber") : ""),
        d.day,
        esc(d.data.payment_ref),
        money(d.tax),
        money(d.total),
      ]),
    ) +
    "</article></section>";
  checkpoints.count();
  checkpoints.savePlace();
  icons();
}
function counterReceipt(d) {
  if (!d) return toast("Refresh the counter to see recent bills.");
  show(
    esc(d.number) + " · " + d.day,
    table(
      ["Item", "Quantity", "VAT", "Total"],
      d.data.lines.map((l) => [
        "",
        esc(l.name),
        billedUnits(l),
        money(l.tax),
        money(l.net + l.tax),
      ]),
    ) +
      "<h2>Total NPR " +
      fmt(d.total) +
      "</h2>" +
      billingDetail(d),
    true,
  );
}
