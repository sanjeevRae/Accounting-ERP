"use strict";
const extraKinds = {
  goods_in: "Goods receipt note",
  goods_out: "Delivery challan",
  credit: "Credit note",
  debit: "Debit note",
  advance: "Advance",
  apply: "Advance allocation",
  disposal: "Asset disposal",
  transfer: "Stock transfer",
  produce: "Production run",
  count: "Stock count",
};
Object.assign(kinds, extraKinds);
Object.assign(glyphs, {
  goods_in: "package",
  goods_out: "truck",
  credit: "file-minus",
  debit: "file-minus",
  advance: "wallet",
  apply: "list-checks",
  disposal: "archive",
  transfer: "truck",
  produce: "factory",
  count: "clipboard-list",
});
const extraTitles = {
  goods_note: "Record stock movement",
  match_note: "Match invoice to goods note",
  ...extraKinds,
  recipe: "New bill of materials",
  match_exact: "Review exact matches",
  opening: "Opening invoice or bill",
  warehouse: "Add warehouse",
  project: "New project",
  lead: "Add opportunity",
  stage: "Update opportunity",
  order: "Submit order",
  review: "Review order",
  fulfill: "Fulfill order",
  policy: "Purchase approval policy",
  statement: "Import bank statement",
  match: "Match statement",
  group_match: "Match multiple bank records",
  unmatch: "Remove match",
  open_shift: "Open register",
  close_shift: "Close register",
  evidence: "Attach document",
  change_password: "Change password",
  begin_mfa: "Set up an authenticator",
  confirm_mfa: "Verify authenticator",
};
const warehouseField = (name = "warehouse", label = "Warehouse") =>
  select(
    name,
    label,
    S.warehouses.map((w) => [w, w]),
    name === "warehouse" ? "Main" : "",
    name === "warehouse" ? "" : "Select…",
  );
const projectField = () =>
  S.projects.length
    ? select(
        "project",
        "Project / cost centre",
        [["0", "Unassigned"], ...S.projects.map((p) => [p.id, p.name])],
        "0",
        "",
      )
    : "";
const amountField = (name = "amount", label = "Amount (NPR)") =>
  input(name, label, "", "number");
const qtyField = (name = "qty", label = "Quantity") =>
  input(name, label, "", "text", 'inputmode="decimal"');
const partiesField = () =>
  select(
    "party",
    "Contact",
    S.parties.map((p) => [p.id, p.name + " · " + p.kind]),
  );
const itemField = (name = "product", label = "Item", all = false) =>
  select(
    name,
    label,
    S.items
      .filter((p) => p.stock || all)
      .map((p) => [p.id, p.sku + " · " + p.name]),
  );
const ownerOnly = () => S.role === "Owner";
const writeBtn = (label, dest, style = "link") =>
  S.write ? button(label, "new:" + dest, "", style) : "";
const actionBtn = (label, dest) => writeBtn(label, dest, "");
function operationsView() {
  const labels = [
    "Orders",
    "Warehouses",
    "Advances",
    "Bank matches",
    "Projects",
    "CRM",
    "Registers",
  ];
  if (!labels.includes(tab)) tab = labels[0];
  let actions = "",
    body = "",
    info = "",
    summary = "";
  if (tab === "Orders") {
    actions =
      (ownerOnly() ? actionBtn("Approval policy", "policy") : "") +
      create("order", "New order");
    info = S.require_po
      ? "Purchases require an approved order."
      : "A second team member reviews each order. Direct bills are enabled.";
    body = table(
      ["Order", "Type", "Contact", "Author", "Amount", "Status", "Next step"],
      S.orders.map((o) => [
        "order:" + o.id,
        "#" + o.id,
        S.p[o.party_id].kind === "customer" ? "Sales" : "Purchase",
        esc(S.p[o.party_id].name),
        esc(o.author__username),
        money(o.details.total),
        badge(
          o.voucher_id && S.d[o.voucher_id].reversed ? "Reversed" : o.status,
          o.status === "Pending"
            ? "amber"
            : o.status === "Rejected"
              ? "red"
              : "",
        ),
        ["Approved", "Partial"].includes(o.status)
          ? orderActions(o)
          : o.status === "Pending" && o.author__username !== S.username
            ? writeBtn("Review", "review:" + o.id)
            : o.voucher_id
              ? button(
                  S.d[o.voucher_id].number,
                  "doc:" + o.voucher_id,
                  "",
                  "link",
                )
              : "View",
      ]),
    );
  } else if (tab === "Warehouses") {
    actions =
      (ownerOnly()
        ? actionBtn("Add location", "warehouse") +
          actionBtn("Count stock", "count")
        : "") +
      actionBtn("Produce", "produce") +
      create("transfer", "Transfer");
    info = "Stock and moving average value by location";
    const rows = [];
    for (const w of S.warehouses)
      for (const p of S.items.filter((i) => i.stock)) {
        const activity = itemStock(p).filter((m) => m.warehouse === w);
        const units = sum(activity, (m) => m.qty) / 1000;
        rows.push([
          "product:" + p.id,
          esc(w),
          esc(p.sku),
          esc(p.name),
          units + " " + esc(p.unit),
          money(sum(activity, (m) => m.value)),
          units <= p.reorder ? badge("Low", "amber") : badge("In stock"),
        ]);
      }
    body = table(
      ["Warehouse", "SKU", "Item", "On hand", "Value", "Status"],
      rows,
    );
  } else if (tab === "Advances") {
    actions =
      (ownerOnly() ? actionBtn("Opening balance", "opening") : "") +
      create("advance", "New advance");
    info = "Customer deposits and supplier prepayments";
    body = table(
      ["Date", "Voucher", "Contact", "Type", "Amount", "Unused", ""],
      S.docs
        .filter((d) => d.kind === "advance" && !d.reversed)
        .map((d) => [
          "doc:" + d.id,
          d.day,
          d.number,
          esc(partyName(d)),
          S.p[d.party].kind === "customer" ? "Received" : "Paid",
          money(d.total),
          money(d.balance),
          d.balance ? writeBtn("Apply", "apply:" + d.id) : badge("Applied"),
        ]),
    );
  } else if (tab === "Bank matches") {
    const vouchers = new Map(S.entries.map((e) => [e.id, e.doc]));
    actions =
      actionBtn("Review exact matches", "match_exact") +
      create("statement", "Import statement");
    info =
      S.statements.filter((l) => !l.entry_id && !l.match_group).length +
      " unmatched statement lines";
    body = table(
      ["Date", "Bank", "Bank reference", "Amount", "Book reference", ""],
      S.statements.map((l) => {
        const doc = vouchers.get(l.entry_id);
        return [
          doc ? "doc:" + doc.id : "",
          l.day,
          accountName(l.bank),
          esc(l.reference),
          money(l.amount),
          doc?.number ||
            (l.match_group
              ? "Group · " + esc(l.match_group.slice(0, 8))
              : "N/A"),
          doc || l.match_group
            ? writeBtn(
                l.match_group ? "Unmatch group" : "Unmatch",
                "unmatch:" + l.id,
              )
            : writeBtn("Match", "match:" + l.id) +
              writeBtn("Group", "group_match:" + l.id),
        ];
      }),
    );
  } else if (tab === "Projects") {
    actions = ownerOnly() ? create("project", "Add project") : "";
    info = "Project and cost centre performance · All time";
    const shares = new Map(S.projects.map((p) => [p.id, []]));
    for (const e of S.entries)
      for (const [id, value] of projectShares(e))
        if (id) shares.get(id).push({ kind: e.kind, amount: value });
    body = table(
      ["Name", "Budget", "Income", "Expenses", "Budget left", "Profit"],
      S.projects.map((p) => {
        const rows = shares.get(p.id);
        const income = -sum(
            rows.filter((e) => e.kind === "Income"),
            (e) => e.amount,
          ),
          expenses = sum(
            rows.filter((e) => e.kind === "Expense"),
            (e) => e.amount,
          );
        return [
          "project:" + p.id,
          esc(p.name),
          money(p.budget),
          money(income),
          money(expenses),
          money(p.budget - expenses),
          money(income - expenses),
        ];
      }),
    );
  } else if (tab === "CRM") {
    actions = create("lead", "New opportunity");
    info =
      "Open pipeline · NPR " +
      fmt(
        sum(
          S.leads.filter((l) => !["Won", "Lost"].includes(l.stage)),
          (l) => l.value,
        ),
      );
    body = table(
      ["Opportunity", "Contact", "Value", "Follow-up", "Stage", ""],
      S.leads.map((l) => [
        l.customer_id ? "party:" + l.customer_id : "",
        esc(l.name),
        esc(l.contact),
        money(l.value),
        l.follow_up,
        badge(
          l.stage,
          l.stage === "Lost" ? "red" : l.stage === "Won" ? "" : "blue",
        ),
        ["Won", "Lost"].includes(l.stage)
          ? ""
          : writeBtn("Update", "stage:" + l.id),
      ]),
    );
  } else {
    const active = S.shifts.some(
      (x) => !x.ended && x.cashier__username === S.username,
    );
    actions = active
      ? actionBtn("Close register", "close_shift") + create("pos", "POS sale")
      : create("open_shift", "Open register");
    info = "Cash drawer totals include cash POS sales during your open shift.";
    body = table(
      [
        "Shift",
        "Cashier",
        "Opened",
        "Opening",
        "Expected",
        "Counted",
        "Variance",
      ],
      S.shifts.map((x) => [
        "shift:" + x.id,
        "#" + x.id,
        esc(x.cashier__username),
        new Date(x.started).toLocaleString(),
        money(x.opening),
        x.ended ? money(x.expected) : "N/A",
        x.ended ? money(x.counted) : "N/A",
        x.ended ? money(x.counted - x.expected) : badge("Open"),
      ]),
    );
  }
  return (
    heading("Operations", info, actions) +
    `<article class="sheet"><div class="tools"><div class="tabs">${labels.map((l) => button(l, "tab:" + l, "", l === tab ? "selected" : "")).join("")}</div>${button("CSV", "csv", "download", "bare")}</div>${body}</article>`
  );
}
function orderIndex() {
  if (S.orderIndex) return S.orderIndex;
  const deliveries = new Map(),
    pending = new Map(),
    billed = new Set();
  for (const d of S.docs) {
    if (d.reversed) continue;
    if (d.data.order) {
      if (!deliveries.has(d.data.order)) deliveries.set(d.data.order, []);
      deliveries.get(d.data.order).push(d);
      if (d.data.note) billed.add(d.data.note);
    }
  }
  for (const d of S.docs) {
    const id = d.data.dispatch_order;
    if (!id || d.reversed || billed.has(d.id)) continue;
    if (!pending.has(id)) pending.set(id, []);
    pending.get(id).push(d);
  }
  for (const notes of pending.values()) notes.sort((a, b) => a.id - b.id);
  S.orderIndex = { deliveries, pending };
  return S.orderIndex;
}
function pendingNote(id) {
  return orderIndex().pending.get(Number(id))?.[0];
}
function orderActions(o) {
  const note = pendingNote(o.id);
  const open = note
    ? orderIndex()
        .pending.get(o.id)
        .map((n) => button(esc(n.number), "doc:" + n.id, "", "link"))
        .join("") + writeBtn("Match invoice", "match_note:" + o.id)
    : writeBtn("Fulfill", "fulfill:" + o.id);
  return (
    open +
    (o.details.lines.some((r) => orderLeft(o.id, r) > 0)
      ? writeBtn(
          S.p[o.party_id].kind === "supplier" ? "Receive stock" : "Dispatch",
          "goods_note:" + o.id,
        )
      : "")
  );
}
function deliveries(id) {
  return orderIndex().deliveries.get(Number(id)) || [];
}
function orderLeft(id, r) {
  return (
    (Math.round(Number(r.qty) * 1000) -
      sum(
        [...deliveries(id), ...(orderIndex().pending.get(Number(id)) || [])],
        (d) =>
          (d.data.order_lines || d.data.lines).find(
            (l) => l.product == r.product,
          )?.qty || 0,
      )) /
    1000
  );
}
function orderView(id) {
  const o = S.orders.find((i) => i.id == id);
  return (
    `<p>${esc(S.p[o.party_id].name)} · Order #${o.id} · ${o.day}</p>${table(
      ["Item", "Quantity", "Rate", "Remaining"],
      o.details.lines.map((r) => [
        "",
        esc(S.i[r.product].name),
        esc(r.qty),
        esc(r.price),
        orderLeft(id, r),
      ]),
    )}<p>${esc(o.details.memo)}</p><b>NPR ${fmt(o.details.total)}</b><p>Submitted by ${esc(o.author__username)} · ${o.status} ${esc(o.reviewer__username)}</p>` +
    (modal.open && modal.querySelector("form")
      ? ""
      : deliveries(id)
          .map((d) => button(d.number, "doc:" + d.id, "", "link"))
          .join(""))
  );
}
function updateCount(f) {
  const p = S.i[f.elements.product.value];
  const warehouse = f.elements.warehouse.value;
  const moves = p ? itemStock(p).filter((m) => m.warehouse === warehouse) : [];
  const units = sum(moves, (m) => m.qty);
  f.elements.expected_qty.value = units;
  f.querySelector("#countStock").textContent = p
    ? warehouse +
      " · " +
      units / 1000 +
      " " +
      p.unit +
      " on hand · NPR " +
      fmt(sum(moves, (m) => m.value)) +
      " stock value"
    : "Select an item to see the warehouse balance.";
  f.querySelector("#countLots").innerHTML =
    p && p.tracking !== "none"
      ? '<p class="full">Enter codes for the difference only. For increases, use matching batch dates.</p>' +
        lotFields(p, true)
      : "";
  countPreview(f);
}
function countPreview(f) {
  const actual = f.elements.qty.value.trim();
  const delta =
    Math.round(Number(actual) * 1000) - Number(f.elements.expected_qty.value);
  const cost = f.elements.price;
  cost.required = delta > 0;
  f.querySelector("#countDelta").textContent =
    !actual || !Number.isFinite(delta) || !f.elements.product.value
      ? ""
      : delta === 0
        ? "No change in quantity."
        : delta < 0
          ? "Decrease by " + -delta / 1000 + " at the recorded inventory cost."
          : "Increase by " +
            delta / 1000 +
            " · NPR " +
            fmt(
              Math.round((delta * Math.round(Number(cost.value) * 100)) / 1000),
            ) +
            " added to inventory.";
}
function operationForm(kind, id) {
  const d = S.d[id];
  const key = hidden("id", id);
  let content = "",
    wide = false,
    submit = "Save";
  switch (kind) {
    case "change_password":
      content =
        input("password", "Current password", "", "password") +
        input("new_password", "New password", "", "password") +
        input("repeat_password", "Repeat new password", "", "password");
      break;
    case "begin_mfa":
      content = input("password", "Confirm password", "", "password");
      submit = "Start enrollment";
      break;
    case "confirm_mfa":
      content =
        `<div class="full"><p>Add this key to your authenticator app. Keep it private. Enter a fresh code within five minutes.</p><code>${esc(id)}</code></div>` +
        input(
          "token",
          "Six-digit code",
          "",
          "text",
          'inputmode="numeric" autocomplete="one-time-code"',
        );
      submit = "Enable";
      break;
    case "policy":
      content = select(
        "require_po",
        "Require approved purchase orders",
        yn,
        S.require_po ? "yes" : "no",
        "",
      );
      break;
    case "warehouse":
      content = input("name", "Location name");
      break;
    case "project":
      content =
        input("name", "Project or cost centre") +
        amountField("budget", "Expense budget");
      break;
    case "lead":
      content =
        input("name", "Prospect name") +
        input("contact", "Phone / email") +
        amountField("value", "Forecast value") +
        input("follow_up", "Follow-up date", S.today, "date");
      break;
    case "stage":
      content =
        key +
        select(
          "stage",
          "Stage",
          ["Qualified", "Proposal", "Won", "Lost"].map((k) => [k, k]),
        ) +
        "<p>Winning creates a customer record. Won and lost stages are final.</p>";
      break;
    case "recipe":
    case "order":
    case "produce":
      wide = true;
      content =
        (kind === "recipe" ? "" : todayField()) +
        (kind === "order"
          ? partiesField() + pricingField() + memoField(true)
          : (kind === "recipe" ? "" : warehouseField() + recipeFields()) +
            itemField("output", "Finished item") +
            qtyField("outputQty", "Output quantity")) +
        (kind === "produce"
          ? '<div class="full fields" id="outputLots"></div>'
          : "") +
        '<div class="full"><h3>' +
        (kind === "order" ? "Order lines" : "Materials consumed") +
        '</h3><div id="lines"></div>' +
        button("Add item", "add", "plus", "link") +
        (kind === "produce"
          ? button("Check materials", "materialsPlan", "list-checks") +
            '<div id="materialPlan" aria-live="polite"></div>'
          : "") +
        "</div>";
      submit =
        kind === "recipe"
          ? "Save new version"
          : kind === "order"
            ? "Send for approval"
            : "Record production";
      break;
    case "review":
      content =
        key +
        `<div class="full">${orderView(id)}</div>` +
        select("status", "Decision", [
          ["Approved", "Approve"],
          ["Rejected", "Reject"],
        ]);
      break;
    case "match_note": {
      const note = pendingNote(id);
      if (!note) return toast("Reload to review the open goods note.");
      content =
        key +
        hidden("note", note.id) +
        '<p class="full">Order #' +
        id +
        " · " +
        note.number +
        " · " +
        esc(note.data.warehouse) +
        " · NPR " +
        fmt(note.data.gross) +
        " including VAT " +
        fmt(note.data.expected_tax) +
        '. Check all quantities against the invoice before confirming.</p><div class="full">' +
        table(
          ["Item", "Qty", "Price"],
          note.data.order_lines.map((l) => [
            "",
            esc(l.name),
            l.qty / 1000,
            money(l.price),
          ]),
        ) +
        "</div>" +
        todayField() +
        input("due", "Due date", shift(S.today, 30), "date") +
        amountField("bill_total", "Invoice total") +
        amountField("bill_vat", "Invoice VAT") +
        (note.kind === "goods_in"
          ? input("reference", "Supplier bill no.")
          : "");
      submit = "Confirm and post invoice";
      break;
    }
    case "goods_note":
    case "fulfill": {
      wide = true;
      const order = S.orders.find((x) => x.id == id);
      content =
        key +
        `<div class="full">${orderView(id)}</div>` +
        order.details.lines
          .filter((r) => orderLeft(id, r) > 0)
          .map(
            (r) =>
              input(
                "deliver_" + r.product,
                esc(S.i[r.product].name) + " · quantity now",
                orderLeft(id, r),
                "number",
                'data-delivery="' +
                  r.product +
                  '" max="' +
                  orderLeft(id, r) +
                  '"',
              ) +
              lotFields(
                S.i[r.product],
                S.p[order.party_id].kind === "supplier",
                "_" + r.product,
              ),
          )
          .join("") +
        todayField() +
        (kind === "goods_note"
          ? memoField(false)
          : input("due", "Due date", shift(S.today, 30), "date")) +
        warehouseField() +
        projectField() +
        (kind !== "goods_note" && S.p[order.party_id].kind === "supplier"
          ? input("reference", "Supplier bill no.")
          : "");
      submit =
        kind === "goods_note" ? "Post stock movement only" : "Post delivery";
      break;
    }
    case "open_shift":
      content = amountField("opening", "Opening cash");
      break;
    case "close_shift":
      content =
        registerCount() +
        amountField("counted", "Counted cash") +
        denominationFields();
      break;
    case "disposal":
      content =
        hidden("asset", id) +
        todayField() +
        cashField() +
        amountField("amount", "Proceeds (before any tax)") +
        "<p>Use zero for a write-off. Tax on disposal requires separate review.</p>";
      break;
    case "statement":
      content = `<div class="full"><p>Choose or paste CSV with AD dates and unique references. Use negative amounts for withdrawals, or use date,reference,debit,credit with withdrawals under debit and deposits under credit.</p><label>Statement CSV<input type="file" accept=".csv,text/csv" id="bankCSV"></label><textarea name="csv" rows="9" required placeholder="date,reference,amount&#10;${S.today},BANK-001,-120.50"></textarea></div>`;
      content = cashField("bank", "Bank account", "bank") + content;
      submit = "Import";
      break;
    case "match_exact": {
      const matches = exactMatches();
      if (!matches.length)
        return show(
          "Exact matches",
          "<p>No unique same-day matches. Use the individual matching tools.</p>",
        );
      content =
        '<div class="full"><p>Same bank, date, direction and amount, one eligible row on each side.</p>' +
        table(
          ["Reference", "Voucher", "Day", "Bank", "NPR"],
          matches.map(([l, e]) => [
            "",
            '<input type="checkbox" data-match="' +
              l.id +
              '" data-entry="' +
              e.id +
              '"> ' +
              esc(l.reference),
            e.doc.number,
            l.day,
            esc(l.bank),
            money(l.amount),
          ]),
        ) +
        "</div>";
      submit = "Match selected";
      wide = true;
      break;
    }
    case "group_match": {
      const line = S.statements.find((l) => l.id == id);
      const same = (v) => Math.sign(v) === Math.sign(line.amount);
      const box = (name, r, label) =>
        `<label class="matchRow"><input type="checkbox" data-side="${name}" data-value="${r.amount}" value="${r.id}" ${r === line ? "checked disabled" : ""}><span>${esc(label)}</span>${money(r.amount)}</label>`;
      const lines = S.statements.filter(
        (l) =>
          l.bank === line.bank &&
          l.day === line.day &&
          !l.entry_id &&
          !l.match_group &&
          same(l.amount),
      );
      const entries = S.entries.filter(
        (e) =>
          e.code === line.bank &&
          !e.cleared &&
          e.doc.day <= line.day &&
          same(e.amount),
      );
      wide = true;
      content = `<div class="full"><p>${accountName(line.bank)} · ${line.day} · Select up to 100 records on each side with the same direction and total.</p>
        <h3>Statement lines</h3><div class="matchList">${lines.map((l) => box("statements", l, l.reference)).join("")}</div>
        <h3>Uncleared ledger entries</h3><div class="matchList">${entries.map((e) => box("entries", e, e.doc.day + " · " + e.doc.number + " · " + partyName(e.doc))).join("") || "No eligible entries"}</div>
        <output id="matchTotals" aria-live="polite"></output></div>`;
      submit = "Match group";
      break;
    }
    case "match":
    case "unmatch": {
      const l = S.statements.find((x) => x.id == id);
      if (kind === "unmatch" && l.match_group) {
        const entries = S.bankGroups.filter(
          ([group]) => group === l.match_group,
        );
        const lines = S.statements.filter(
          (row) => row.match_group === l.match_group,
        );
        content =
          key +
          hidden("group", l.match_group) +
          `<div class="full"><p>Remove the entire match on ${l.day} for ${accountName(l.bank)}?</p>
          <p>Statement lines · ${lines.map((row) => esc(row.reference)).join(", ")}</p>
          <p>Vouchers · ${entries.map(([, , doc]) => esc(S.d[doc].number)).join(", ")}</p></div>`;
        submit = "Remove group";
        break;
      }
      const opts = S.entries
        .filter(
          (e) =>
            e.code === l.bank &&
            !e.cleared &&
            e.doc.day <= l.day &&
            e.amount === l.amount,
        )
        .map((e) => [
          e.id,
          e.doc.number + " · " + e.doc.day + " · " + partyName(e.doc),
        ]);
      content =
        key + `<p>${esc(l.reference)} · ${l.day} · NPR ${fmt(l.amount)}</p>`;
      if (kind === "match") {
        if (!opts.length)
          return show(
            "No matching transaction",
            content +
              "<p>Post the bank transaction first, or check the date, amount and clearance.</p>",
          );
        content += select("entry", "Equal amount in bank ledger", opts);
      }
      submit = kind === "match" ? "Confirm match" : "Remove match";
      break;
    }
    case "evidence":
      content =
        key +
        '<label class="full">PDF, JPG or PNG up to 2 MB<input type="file" name="file" required accept=".pdf,.jpg,.jpeg,.png"></label>';
      break;
    case "advance":
      content =
        partiesField() +
        todayField() +
        amountField() +
        cashField() +
        memoField(true);
      break;
    case "opening":
      content =
        partiesField() +
        todayField() +
        input("reference", "Old invoice reference") +
        amountField() +
        input("due", "Original due date", S.today, "date") +
        "<p>Offsets account 3300. Include previously recognized tax in the outstanding amount.</p>";
      break;
    case "apply": {
      const opts = S.open
        .filter((b) => b.party === d.party)
        .map((b) => [b.id, b.number + " · " + fmt(b.balance)]);
      if (!opts.length)
        return show(
          "Apply advance",
          "<p>No open invoices for this contact.</p>",
        );
      content =
        hidden("advance", id) +
        todayField() +
        select("invoice", "Outstanding document", opts) +
        amountField() +
        `<p>Available NPR ${fmt(d.balance)}</p>`;
      break;
    }
    case "count":
    case "transfer":
      content =
        todayField() +
        warehouseField() +
        itemField() +
        qtyField(
          "qty",
          kind === "count" ? "Actual quantity" : "Transfer quantity",
        ) +
        (kind === "transfer"
          ? warehouseField("target", "Destination") +
            input(
              "lot",
              "Batch / serial if tracked",
              "",
              "text",
              "maxlength=60",
              true,
            )
          : hidden("expected_qty", "") +
            '<p class="full" id="countStock"></p>' +
            input(
              "price",
              "Unit cost for increases (NPR)",
              "",
              "number",
              "",
              true,
            ) +
            '<div class="full fields" id="countLots"></div>' +
            '<p class="full" role="status" id="countDelta"></p>' +
            select(
              "opening",
              "Opening inventory",
              yn,
              id === "opening" ? "yes" : "no",
              "",
            ) +
            memoField(false));
      break;
    case "credit":
    case "debit":
      content =
        hidden("against", id) +
        todayField() +
        select(
          "product",
          "Original item",
          d.data.lines.map((l) => [l.product, l.name + " · " + l.qty / 1000]),
        ) +
        qtyField("qty", "Base units returned") +
        input("lot", "Batch or serials if multiple", "", "text", "", true) +
        cashField() +
        memoField(false) +
        `<p class="full">Apply the original rates and VAT to ${d.number}. Reduce the outstanding balance first and post any excess as a refund to the selected account.</p>`;
      submit = "Post return";
      break;
  }
  show(
    extraTitles[kind],
    `<form data-type="${kind}"><div class="fields">${content}</div><div class="error" role="alert"></div><footer>${button("Cancel", "close")}<button class="primary">${submit}</button></footer></form>`,
    wide,
  );
  if (kind === "count") {
    const f = modal.querySelector("form");
    if (S.i[id]?.stock) f.elements.product.value = id;
    f.elements.product.onchange = f.elements.warehouse.onchange = () => {
      f.elements.qty.value = f.elements.price.value = "";
      updateCount(f);
    };
    f.oninput = () => countPreview(f);
    updateCount(f);
  }
  if (kind === "statement") {
    const file = $("#bankCSV"),
      csv = modal.querySelector("[name=csv]");
    file.onchange = async () => {
      const selected = file.files[0];
      if (!selected) return;
      if (selected.size > 1500000) return toast("Select a smaller statement.");
      try {
        const contents = await selected.text();
        if (!file.isConnected || selected !== file.files[0]) return;
        csv.value = contents;
        csv.dispatchEvent(new Event("input", { bubbles: true }));
      } catch {
        toast("Could not read statement.");
      }
    };
  }
  if (["order", "produce", "recipe"].includes(kind)) addMaterial(kind);
  if (kind === "produce") {
    const f = modal.querySelector("form");
    f.addEventListener("input", () => $("#materialPlan").replaceChildren());
    f.elements.output.onchange = () => outputTracking(f);
    f.elements.recipe.onchange = () => loadRecipe(f, true);
    f.elements.outputQty.onchange = () => loadRecipe(f, false);
  }
  if (kind === "group_match") {
    const update = () => {
      const total = (side) =>
        sum($$(`[data-side="${side}"]:checked`), (e) =>
          Number(e.dataset.value),
        );
      const a = total("statements"),
        b = total("entries");
      $("#matchTotals").textContent =
        "Statement " +
        fmt(a) +
        " · Ledger " +
        fmt(b) +
        " · Difference " +
        fmt(a - b);
      modal.querySelector("button.primary").disabled = a !== b;
    };
    modal.querySelector("form").addEventListener("change", update);
    update();
  }
  $$("[data-delivery]").forEach((el) => (el.step = "0.001"));
}
function addMaterial(kind) {
  $("#lines").insertAdjacentHTML(
    "beforeend",
    `<div class="line journal">${itemField("product", "Item", kind === "order")}${qtyField()}${kind === "order" ? amountField("price", "Rate") : "<span></span>"}${button("", "remove", "trash-2", "bare")}</div>`,
  );
  icons();
}
function extras(d) {
  const files = S.files.filter((f) => f.document_id === d.id);
  const canReturn =
    ["sale", "purchase", "pos"].includes(d.kind) && d.data.lines && !d.reversed;
  return `${d.kind === "count" && d.data.counted != null ? "<p>" + esc(d.data.item_name) + " · Previous quantity " + d.data.previous / 1000 + " · Counted " + d.data.counted / 1000 + "</p>" : ""}${d.data.refund ? "<p>Refund NPR " + fmt(d.data.refund) + "</p>" : ""}${d.kind === "disposal" ? "<p>Proceeds " + fmt(d.data.proceeds) + " · Gain / loss " + fmt(d.data.gain) + "</p>" : ""}
 ${
   d.moves.length
     ? table(
         ["Item", "Location", "Batch / serial", "Quantity", "Cost change"],
         d.moves.map((m) => [
           "",
           esc(S.i[m.product].name),
           esc(m.warehouse),
           esc(S.lots.find((l) => l.id === m.lot)?.code || "—"),
           m.qty / 1000,
           money(m.value),
         ]),
       )
     : ""
 }
 <div class="internal"><div class="actions">${files.map((f) => `<a href="/evidence/${f.id}/" download>${esc(f.name)}</a>`).join(" ")}
 ${ownerOnly() || ![d.kind, S.d[d.original]?.kind].some((k) => ["payroll", "staff_advance"].includes(k)) ? writeBtn("Attach evidence", "evidence:" + d.id) : ""}
 ${canReturn ? writeBtn(d.kind === "purchase" ? "Debit note" : "Credit note", (d.kind === "purchase" ? "debit:" : "credit:") + d.id) : ""}
 ${ownerOnly() && !d.reversed && d.balance > 0 && ["sale", "purchase"].includes(d.kind) ? writeBtn("Write off balance", "writeoff:" + d.id) : ""}
 ${d.kind === "asset" && !d.reversed && !disposed(d.id) ? writeBtn("Dispose asset", "disposal:" + d.id) : ""}</div></div>`;
}
function disposed(id) {
  return S.docs.some(
    (d) => d.kind === "disposal" && d.data.asset === id && !d.reversed,
  );
}
async function encodeEvidence(data) {
  const file = data.file;
  if (!file || file.size > 2000000) throw Error("Choose a file up to 2 MB.");
  data.filename = file.name;
  const bytes = new Uint8Array(await file.arrayBuffer());
  let raw = "";
  for (let i = 0; i < bytes.length; i += 16384)
    raw += String.fromCharCode(...bytes.subarray(i, i + 16384));
  data.content = btoa(raw);
  delete data.file;
}

async function portfolioView() {
  try {
    const result = await api({
      action: "portfolio",
      start: rangeFrom,
      end: rangeTo,
    });
    const rows = result.rows.map((r) => [
      r.name,
      r.income,
      r.expenses,
      r.income - r.expenses,
      r.bank,
      r.receivable,
      r.payable,
    ]);
    const totals = [1, 2, 3, 4, 5, 6].map((i) => sum(rows, (r) => r[i]));
    rows.push(["Combined", ...totals]);
    show(
      "Company comparison",
      `<p>${rangeFrom} – ${rangeTo} · NPR · Cash, receivables and payables as of the end date. Totals include intercompany activity.</p>` +
        table(
          ["Company", "Income", "Expense", "Profit", "Cash & bank", "AR", "AP"],
          rows.map(([name, ...vals]) => ["", esc(name), ...vals.map(money)]),
        ),
      true,
    );
  } catch (e) {
    toast(e.message);
  }
}

function projectShares(e) {
  const data = e.doc.data;
  if (!data.second_project) return [[data.project || 0, e.amount]];
  const basis = BigInt(Math.round(Number(data.second_percent) * 100));
  const share =
    Math.sign(e.amount) *
    Number((BigInt(Math.abs(e.amount)) * basis + 5000n) / 10000n);
  return [
    [data.project, e.amount - share],
    [data.second_project, share],
  ];
}

function recipeFields() {
  return (
    select(
      "recipe",
      "Bill of materials",
      [
        ["0", "Manual"],
        ...S.recipes.map((r) => [
          r.id,
          S.i[r.output_id].name + " · v" + r.version,
        ]),
      ],
      "0",
      "",
    ) +
    input("overhead", "Overhead to absorb (NPR)", 0, "number") +
    select(
      "overhead_account",
      "Previously booked expense",
      accounts("Expense"),
      "5900",
      "",
    )
  );
}
function outputTracking(f) {
  const box = f.querySelector("#outputLots");
  const id = f.elements.output.value;
  if (box.dataset.product === id) return;
  box.dataset.product = id;
  box.innerHTML = lotFields(S.i[id], true, "Output");
}
function loadRecipe(f, reset) {
  const recipe = S.recipes.find((r) => r.id == f.elements.recipe.value);
  if (!recipe) return;
  f.elements.output.value = recipe.output_id;
  outputTracking(f);
  if (reset) f.elements.outputQty.value = recipe.quantity / 1000;
  const qty = Number(f.elements.outputQty.value) * 1000;
  if (!Number.isSafeInteger(Math.round(qty)) || qty <= 0) return;
  $("#lines").replaceChildren();
  for (const [id, amount] of Object.entries(recipe.materials)) {
    addMaterial("produce");
    const line = $("#lines").lastElementChild;
    line.querySelector("[name=product]").value = id;
    trackingInputs(line);
    line.querySelector("[name=qty]").value =
      Number(
        (BigInt(Math.round(qty)) * BigInt(amount) +
          BigInt(Math.floor(recipe.quantity / 2))) /
          BigInt(recipe.quantity),
      ) / 1000;
  }
  checkpoints.capture();
}
function exactMatches() {
  const map = new Map();
  function add(key, side, row) {
    if (!map.has(key)) map.set(key, [[], []]);
    map.get(key)[side].push(row);
  }
  for (const l of S.statements)
    if (
      !l.entry_id &&
      !l.match_group &&
      (!S.company.lock || l.day > S.company.lock)
    )
      add([l.bank, l.day, l.amount].join("|"), 0, l);
  for (const e of S.entries)
    if (!e.cleared && S.a[e.account].book === "bank")
      add([e.code, e.doc.day, e.amount].join("|"), 1, e);
  return [...map.values()]
    .filter(([a, b]) => a.length === 1 && b.length === 1)
    .slice(0, 100)
    .map(([a, b]) => [a[0], b[0]]);
}

async function materialPreview() {
  const box = $("#materialPlan"),
    f = box.closest("form");
  const marker = document.createElement("div");
  box.replaceChildren(marker);
  const v = Object.fromEntries(new FormData(f));
  if (v.recipe === "0") return toast("Select a bill of materials first.");
  const recipe = S.recipes.find((r) => r.id == v.recipe);
  if (v.output != recipe.output_id) return toast("Select the recipe output.");
  try {
    marker.textContent = "Checking materials…";
    const r = await api({
      action: "material_plan",
      scope: S.scope,
      recipe: v.recipe,
      warehouse: v.warehouse,
      day: v.day,
      overhead: v.overhead,
      outputQty: v.outputQty,
    });
    if (!marker.isConnected) return;
    marker.innerHTML =
      sectionTitle("Recipe requirements · " + esc(v.warehouse)) +
      table(
        [
          "Material",
          "Unit",
          "Required",
          "On hand",
          "Reserved",
          "Short",
          "Cost",
        ],
        r.rows.map(([sku, name, unit, q, n, res, short, cost]) => [
          "",
          esc(sku + " · " + name),
          esc(unit),
          q / 1000,
          n / 1000,
          res / 1000,
          short ? badge(short / 1000, "red") : "0",
          cost ? money(cost) : "",
        ]),
      ) +
      "<p>" +
      (r.cost === null
        ? "Resolve shortages or low material values."
        : "Estimated cost including overhead · NPR " + fmt(r.cost)) +
      "</p>";
  } catch (e) {
    marker.textContent = e.message;
  }
}
