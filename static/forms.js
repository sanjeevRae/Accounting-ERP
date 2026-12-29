"use strict";
function input(
  name,
  label,
  value = "",
  type = "text",
  extra = "",
  optional = false,
) {
  return `<label>${label}${type === "date" ? button("Enter BS", "bsDate", "", "link bsButton") : ""}<input type="${type}" name="${name}" value="${esc(value)}" ${type === "number" ? 'min="0" step="0.01" inputmode="decimal"' : ""} ${extra} ${optional ? "" : "required"}></label>`;
}
function select(name, label, opts, v = "", placeholder = "Select…") {
  return `<label>${label}<select name="${name}" required>${placeholder ? `<option value="">${placeholder}</option>` : ""}${opts.map(([k, l]) => `<option value="${esc(k)}" ${v == k ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></label>`;
}
const hidden = (k, v) => `<input type="hidden" name="${k}" value="${esc(v)}">`;
const panField = (value) =>
  input(
    "pan",
    "PAN (optional)",
    value,
    "text",
    'maxlength="9" pattern="[0-9]{9}"',
    true,
  );
const address = (value) =>
  input("address", "Address (optional)", value, "text", "maxlength=180", true);
const companyFields = (c = {}) =>
  input("name", "Company name", c.name) +
  panField(c.pan) +
  address(c.address) +
  input(
    "vat",
    "Default VAT (%)",
    c.vat == null ? 13 : c.vat / 100,
    "number",
    'max="100"',
  );
const todayField = (name = "day", label = "Posting date") =>
  input(name, label, S.today, "date", 'max="' + S.today + '"');
const cashField = (name = "cash", label = "Cash / bank", book = "") =>
  select(
    name,
    label,
    S.accounts
      .filter((a) => a.book && (!book || a.book === book))
      .map((a) => [a.code, a.code + " · " + a.name]),
    "1010",
    "",
  );
const tdsField = () =>
  input("tds", "Manual TDS (NPR)", 0, "number") +
  input("tds_rate", "Or TDS rate (%)", "", "number", "max=100", true) +
  input("tds_base", "Optional TDS base (NPR)", "", "number", "", true);
const pricingField = (value = "exclusive", expense = false) =>
  select(
    "pricing",
    "VAT pricing",
    [
      ...(expense ? [["none", "No input VAT"]] : []),
      ["exclusive", "VAT added to price"],
      ["inclusive", "VAT included in price"],
    ],
    value,
    "",
  );
const vatFor = (day) =>
  S.vatRates.find((r) => r.effective <= day)?.rate ?? S.company.vat;
const memoField = (optional) =>
  `<div class="full">${input("memo", optional ? "Notes (optional)" : "Description", "", "text", "maxlength=350", optional)}</div>`;
const controls = [
  "BRREC",
  "BRPAY",
  "GRNI",
  "SHIPPED",
  "INTREC",
  "INTINC",
  "BADDEBT",
  "ALLOW",
  "FXAR",
  "FXAP",
  "FXPL",
  "RND",
  "WIP",
  "STAFF",
  "1400",
  "2400",
  "1500",
  "1510",
  "5700",
  "5800",
  "5901",
  "4200",
  "1100",
  "1200",
  "1300",
  "1310",
  "2000",
  "2100",
  "5000",
];
const accounts = (kind) =>
  S.accounts
    .filter(
      (a) =>
        !a.code.startsWith("LN") &&
        !controls.includes(a.code) &&
        (!kind || a.kind === kind),
    )
    .map((a) => [a.code, a.code + " · " + a.name]);
const yn = [
  ["yes", "Yes"],
  ["no", "No"],
];
function auth(mode = "login") {
  const register = mode === "register",
    company = !S.guest;
  $("#app").innerHTML =
    `<div class="auth"><article>${brand}<h1>${company ? "Create a company" : register ? "Set up your books" : "Sign in"}</h1><form data-type="${company ? "company" : mode}">
 ${company ? "" : input("username", "Username", "", "text", "autocomplete=username") + input("password", "Password", "", "password", register ? "autocomplete=new-password" : "autocomplete=current-password")}
 ${!company && !register ? input("token", "Authenticator code (if enabled)", "", "text", 'inputmode="numeric" autocomplete="one-time-code"', true) : ""}
 ${company || register ? companyFields() : ""}<div class="error" role="alert"></div><button class="primary">${company ? "Create company" : register ? "Create account" : "Sign in"}</button>
 </form>${company ? button("Sign out", "logout", "", "link") : S.registration === false ? "" : button(register ? "Already registered? Sign in" : "Create an account", "auth:" + (register ? "login" : "register"), "", "link")}</article></div>`;
}
function form(kind, id) {
  if (Object.hasOwn(controlForms, kind)) return controlForm(kind, id);
  if (kind === "bill_layout") return layoutForm();
  if (["price_rule", "cheque", "cheque_action"].includes(kind))
    return tradeForm(kind, id);
  if (kind === "ledger_group") {
    financeDialog(
      kind,
      select(
        "account",
        "Ledger",
        S.accounts.map((a) => [a.code, a.code + " · " + a.name]),
      ) +
        input(
          "group",
          "Group path (use / between levels)",
          "",
          "text",
          "maxlength=70",
          true,
        ) +
        "<p>Leave blank to clear. Changes affect reports for all periods.</p>",
      "Update group",
    );
    const f = modal.querySelector("form");
    f.elements.account.onchange = () => {
      const account = S.accounts.find(
        (a) => a.code === f.elements.account.value,
      );
      f.elements.group.value = account?.group || "";
    };
    return;
  }
  if (Object.hasOwn(financeTitles, kind)) return financeForm(kind, id);
  if (Object.hasOwn(extraTitles, kind)) return operationForm(kind, id);
  const original = S.d[id];
  const titles = {
    employee: "Add employee",
    budget: "Set annual expense budget",
    account: "Add account",
    party: "Add contact",
    edit_party: "Edit contact",
    edit_account: "Edit ledger",
    product: "Add item",
    edit_product: "Edit item",
    settings: "Edit company",
    company: "New company",
    lock: "Lock accounting period",
    clear: "Bank reconciliation",
    member: "Manage access",
  };
  const invoice = ["sale", "purchase", "pos", "quote"].includes(kind);
  const settle = ["receipt", "payment"].includes(kind);
  if (kind === "pick") {
    show(
      "New transaction",
      `<div class="choices two">${Object.entries(kinds)
        .filter(
          ([k]) =>
            ![
              "goods_in",
              "goods_out",
              "accrual",
              "interest_receipt",
              "scrap",
              "staff_advance",
              "wip_start",
              "wip_finish",
              "reversal",
              "year_end",
              "writeoff",
              "depreciation",
              "apply",
              "disposal",
              "credit",
              "debit",
            ].includes(k) &&
            (k !== "purchase" || !S.require_po) &&
            ((k !== "payroll" && k !== "count") || ownerOnly()),
        )
        .map(([k, n]) => button(n, "new:" + k, glyphs[k]))
        .join("")}</div>`,
    );
    return;
  }
  let body = "",
    submit = kinds[kind] ? "Post transaction" : "Save";
  if (invoice || settle) {
    const supplier = ["purchase", "payment"].includes(kind);
    const parties = S.parties.filter(
      (p) =>
        p.kind === (supplier ? "supplier" : "customer") &&
        (!settle || S.open.some((d) => d.party === p.id)),
    );
    if ((kind !== "pos" && !parties.length) || (invoice && !S.items.length)) {
      const needParty = kind !== "pos" && !parties.length;
      show(
        kinds[kind],
        settle
          ? `<p>No outstanding ${supplier ? "bills" : "invoices"} to settle.</p>${create(supplier ? "purchase" : "sale")}`
          : `<p>Add ${needParty ? (supplier ? "a supplier" : "a customer") : "an item or service"} first.</p>${create(needParty ? "party" : "product", needParty ? "Add contact" : "Add item")}`,
      );
      return;
    }
    body +=
      kind === "pos"
        ? cashField() +
          select(
            "party",
            "Customer",
            [["", "Walk-in"], ...parties.map((p) => [p.id, p.name])],
            "",
            "",
          ).replace(" required", "")
        : select(
            "party",
            supplier ? "Supplier" : "Customer",
            parties.map((p) => [p.id, p.name]),
            original?.party,
          );
    body += todayField();
    if (invoice) {
      if (kind !== "pos")
        body += input(
          "due",
          kind === "quote" ? "Valid through" : "Due date",
          shift(S.today, 30),
          "date",
        );
      body += warehouseField();
      if (kind === "purchase")
        body +=
          input(
            "landed",
            "Capitalize booked freight or customs (NPR)",
            0,
            "number",
            "",
            true,
          ) +
          select(
            "landed_account",
            "Expense to reclassify",
            accounts("Expense"),
            "5600",
            "",
          );
      if (["sale", "pos"].includes(kind) && S.holds.length)
        body += select(
          "reservation",
          "Fulfill reservation",
          [
            ["0", "None"],
            ...S.holds.map((r) => [
              r.id,
              "#" +
                r.id +
                " · " +
                S.p[r.party_id].name +
                " · " +
                S.i[r.product_id].sku +
                " × " +
                r.quantity / 1000,
            ]),
          ],
          "0",
          "",
        );
      body += pricingField(original?.data.pricing);
      if (["sale", "pos"].includes(kind))
        body += select(
          "round_step",
          "Round NPR total to",
          [
            [0, "Exact paisa"],
            ...[5, 10, 25, 50, 100, 500].map((n) => [
              n,
              "NPR " + (n / 100).toFixed(2),
            ]),
          ],
          0,
          "",
        );
      body += select(
        "currency",
        "Currency of rates and discounts",
        ["NPR", "USD", "INR", "EUR", "GBP", "AUD", "CNY"].map((k) => [k, k]),
        original?.data.currency || "NPR",
        "",
      );
      body += input(
        "rate",
        "NPR per foreign unit (ignored for NPR)",
        original?.data.rate ? original.data.rate / 1000000 : 1,
        "text",
        'inputmode="decimal"',
      );
      if (!supplier) body += pricingTier();
      if (S.role === "Cashier") {
        body =
          input(
            "counter_shift",
            "Register",
            S.shifts[0]?.id || "",
            "text",
            "readonly",
          ) +
          hidden("currency", "NPR") +
          hidden("day", S.today) +
          warehouseField() +
          cashField();
      }
      if (kind === "pos")
        body +=
          cashField("split_account", "Second account (optional)") +
          input("split_amount", "Second payment (NPR)", 0, "number", "", true) +
          (S.accounts.filter((a) => a.book).length > 2
            ? '<div class="full" id="extraPayments"></div>' +
              button("Add payment", "addTender", "plus", "link")
            : "") +
          input(
            "payment_ref",
            "Bank / wallet reference",
            "",
            "text",
            "maxlength=80",
            true,
          );
      if (S.role !== "Cashier")
        body += input(
          "bill_discount",
          "Invoice discount",
          0,
          "number",
          "",
          true,
        );
      if (supplier) body += input("reference", "Supplier bill no.");
      body +=
        '<label class="full">Scan or enter SKU and press Enter<input id="scanSku" maxlength="40" autocomplete="off" placeholder="Item SKU"></label>';
      if (original) body += hidden("source", id);
      body +=
        '<div class="full"><div id="lines"></div>' +
        button("Add line", "add", "plus", "link") +
        '</div><div class="full summary"></div>';
      if (kind === "sale") {
        body += '<div class="full" id="creditStatus" role="status"></div>';
        if (ownerOnly())
          body +=
            '<div id="creditException" class="full" hidden>' +
            '<label>Reason for one-time credit exception<input maxlength="200" id="creditReason"></label>' +
            "<small>Only this invoice will be approved. The customer’s limit stays the same.</small></div>";
      }
      if (page === "billing")
        body +=
          '<small class="full">F8 holds this bill in Drafts. Enter a SKU to add items.</small>';
      if (kind === "quote") submit = "Save quotation";
      body += memoField(true);
    } else
      body +=
        cashField() +
        tdsField() +
        input(
          "actual",
          "Net NPR transferred (single FX bill only)",
          "",
          "number",
          "",
          true,
        ) +
        '<div class="full bar"><label>Gross settlement before TDS (NPR)<input id="allocationBudget" type="number" min="0.01" step="0.01" placeholder="Amount to distribute"></label>' +
        button("Apply oldest first", "allocateOldest") +
        '</div><small class="full" role="status" id="allocationStatus"></small>' +
        '<div class="full" id="lines"></div><div class="full summary"></div>' +
        memoField(true);
  } else if (kind === "journal") {
    if (S.reviewJournals) submit = "Submit for review";
    body =
      todayField() +
      memoField(false) +
      (S.series.length
        ? optionalSelect(
            "series",
            "Voucher series",
            S.series.map((s) => [s.id, s.name + " · " + s.prefix]),
            "Standard",
          )
        : "") +
      button("Paste spreadsheet", "pasteJournal", "clipboard") +
      '<div class="full"><div id="lines"></div>' +
      button("Add line", "add", "plus", "link") +
      '</div><div class="full summary"></div>';
  } else if (kind === "employee") {
    body =
      input("name", "Full name") +
      input("code", "Employee ID") +
      input("department", "Department") +
      input("salary", "Monthly salary (NPR)", "", "number");
  } else if (kind === "budget") {
    body =
      select(
        "account",
        "Expense account",
        S.accounts
          .filter((a) => a.kind === "Expense")
          .map((a) => [a.code, a.name]),
      ) + input("amount", "Budget for FY " + S.fyLabel, "", "number");
  } else if (kind === "depreciation") {
    body =
      hidden("asset", id) +
      todayField() +
      `<p>Post the next installment on ${esc(original.memo)}. Cost NPR ${fmt(original.total)}, residual NPR ${fmt(original.data.residual)}, life ${original.data.life} months.</p>`;
  } else if (["expense", "asset", "payroll"].includes(kind)) {
    body =
      todayField() +
      cashField() +
      input("amount", "Gross amount (NPR)", "", "number") +
      tdsField() +
      (kind === "expense"
        ? select("account", "Category", accounts("Expense"))
        : "") +
      memoField(false);
    if (kind === "asset")
      body +=
        select(
          "depreciation_method",
          "Method",
          [
            ["Straight line", "Straight line"],
            ["Sum of digits", "Sum of digits · accelerated"],
          ],
          "Straight line",
          "",
        ) +
        input("life", "Useful life (months)", 60, "number", 'max="1200"') +
        input("residual", "Residual value (NPR)", 0, "number");
    if (kind === "expense")
      body +=
        pricingField("none", true) +
        input(
          "reference",
          "Bill reference for VAT",
          "",
          "text",
          "maxlength=60",
          true,
        );
    body += '<div class="full summary"></div>';
    if (kind === "payroll") body += contributionFields(false);
    if (kind === "payroll" && id) {
      const employee = S.staff.find((e) => e.id == id);
      body =
        hidden("employee", id) +
        hidden("pay_version", employee.revisions.length) +
        attendanceFields() +
        salaryMonthFields() +
        body
          .replace(
            'name="amount" value=""',
            'name="amount" value="' + employee.salary / 100 + '"',
          )
          .replace(memoField(false), memoField(true));
      titles.payroll = "Salary · " + esc(employee.name);
    }
  } else if (kind === "reversal") {
    body =
      hidden("original", id) +
      `<p class="full">Reverse ${original.number} for NPR ${fmt(original.total)} with an offsetting entry. The original stays in your books.</p>` +
      (original.data.schedule
        ? input(
            "day",
            "Original installment date",
            original.day,
            "date",
            "readonly",
          )
        : todayField()) +
      input("memo", "Reason");
    submit = "Post reversal";
  } else if (kind === "account") {
    body =
      input(
        "code",
        "Account code",
        "",
        "text",
        'pattern="[0-9]+" maxlength=12',
      ) +
      input("name", "Account name") +
      input(
        "group",
        "Reporting group (optional)",
        "",
        "text",
        "maxlength=70",
        true,
      ) +
      select(
        "book",
        "Register",
        [
          ["regular", "General ledger"],
          ["cash", "Cash book (asset)"],
          ["bank", "Bank book (asset)"],
        ],
        "regular",
        "",
      ) +
      select(
        "kind",
        "Class",
        ["Asset", "Liability", "Equity", "Income", "Expense"].map((k) => [
          k,
          k,
        ]),
      );
  } else if (kind === "edit_account") {
    const a = S.a[id];
    body =
      hidden("id", id) +
      hidden("revision", a.revision) +
      '<p class="full">' +
      esc(a.code + " · " + a.kind) +
      " · Changes to ledger labels and groups appear in all reporting periods.</p>" +
      input(
        "name",
        "Account name",
        a.name,
        "text",
        a.canRename ? "maxlength=100" : "readonly",
      ) +
      input(
        "group",
        "Reporting group (use / for subgroups)",
        a.group,
        "text",
        "maxlength=70",
        true,
      );
    submit = "Save changes";
  } else if (kind === "party" || kind === "edit_party") {
    const p = kind === "edit_party" ? S.p[id] : null;
    if (p) submit = "Save changes";
    body =
      (p
        ? hidden("party", p.id) +
          hidden("revision", p.revision) +
          '<p class="full">Posted invoices keep their original details. Changing the phone or email cancels queued messages and disables weekly reminders.</p>'
        : select(
            "kind",
            "Type",
            [
              ["customer", "Customer"],
              ["supplier", "Supplier"],
            ],
            tab === "Suppliers" || page === "purchases"
              ? "supplier"
              : "customer",
            "",
          )) +
      input("name", "Name", p?.name, "text", "maxlength=120") +
      panField(p?.pan) +
      input(
        "contact",
        "Phone / email",
        p?.contact,
        "text",
        "maxlength=120",
        true,
      ) +
      address(p?.address);
  } else if (kind === "product" || kind === "edit_product") {
    const edit = kind === "edit_product";
    const p = edit ? S.i[id] : {};
    if (edit) submit = "Save changes";
    body =
      (edit
        ? hidden("product", id) +
          hidden("revision", p.revision) +
          '<p class="full">Changes apply to future transactions. Use Adjust stock to record a physical count.</p>'
        : "") +
      input("name", "Name", p.name, "text", "maxlength=120") +
      input("sku", "SKU", p.sku, "text", "maxlength=40") +
      select(
        "stock",
        "Track inventory",
        yn,
        p.stock === false ? "no" : "yes",
        "",
      ) +
      input("unit", "Unit", p.unit || "pcs", "text", "maxlength=20") +
      input(
        "price",
        "Selling price (NPR)",
        edit ? p.price / 100 : "",
        "number",
      ) +
      select(
        "taxable",
        "VAT treatment",
        [
          ["yes", "Taxable"],
          ["no", "Exempt"],
          ["zero", "Zero-rated"],
        ],
        p.zero_rated ? "zero" : p.taxable === false ? "no" : "yes",
        "",
      ) +
      select(
        "tracking",
        "Stock tracking",
        [
          ["none", "Standard"],
          ["batch", "Batch"],
          ["serial", "Serial / IMEI"],
        ],
        p.tracking || "none",
        "",
      ) +
      input("reorder", "Low stock threshold", p.reorder || 0, "number") +
      stockPolicy(p);
  } else if (kind === "clear") {
    const e = S.entries.find((e) => e.id == id);
    body =
      hidden("id", id) +
      `<p class="full">${e.doc.number} · NPR ${fmt(e.amount)}</p>` +
      (e.cleared
        ? "Remove bank clearance?"
        : todayField("day", "Statement date"));
  } else if (kind === "settings" || kind === "company")
    body = companyFields(kind === "settings" ? S.company : {});
  else if (kind === "lock") {
    body =
      '<p class="full">Permanently block postings and bank clearance changes through this date, inclusive. Reconcile the period first.</p>' +
      todayField("day", "Lock through");
    submit = "Confirm lock";
  } else if (kind === "vat_rate") {
    titles.vat_rate = "Schedule VAT rate";
    body =
      input("effective", "Effective date", S.today, "date") +
      input("vat", "VAT (%)", vatFor(S.today) / 100, "number", "max=100") +
      '<p class="full">Applies to new taxable lines from this date. Existing vouchers keep their original tax. Check the rate and date before saving.</p>';
  } else if (kind === "member") {
    body =
      input("username", "Registered username") +
      select(
        "role",
        "Access",
        [
          "Viewer",
          "Auditor",
          "Cashier",
          "Accountant",
          "Department",
          "Remove",
        ].map((k) => [k, k]),
      );
  }
  if (
    [
      "sale",
      "purchase",
      "quote",
      "pos",
      "journal",
      "expense",
      "asset",
      "payroll",
    ].includes(kind)
  )
    body += projectField();
  if (["receipt", "payment", "expense", "asset", "payroll"].includes(kind)) {
    const rules = S.policies.filter(
      (p) =>
        p.rules.category === (kind === "payroll" ? "Salary" : "Withholding"),
    );
    if (rules.length)
      body +=
        optionalSelect(
          "tax_policy",
          "Tax rule",
          rules.map((p) => [p.id, p.name + " · " + p.effective]),
          "Manual",
        ) +
        (kind === "payroll"
          ? input("annual_deduction", "Annual deductions (NPR)", 0, "number")
          : "");
  }
  if (S.projects.length > 1 && ["expense", "journal"].includes(kind))
    body +=
      select(
        "second_project",
        "Second cost centre",
        [["0", "No split"], ...S.projects.map((p) => [p.id, p.name])],
        "0",
        "",
      ) +
      input(
        "second_percent",
        "Second share (%)",
        "",
        "number",
        "max=99.99",
        true,
      );
  show(
    titles[kind] || kinds[kind],
    `<form data-type="${kind}"><div class="fields">${body}</div><div class="error" role="alert"></div><footer>${invoice ? button("Hold", "hold") : ""}${button("Cancel", "close")}<button class="primary">${submit}</button></footer></form>`,
    invoice || settle || kind === "journal" || kind === "edit_product",
  );
  if (kind === "edit_product" && itemStock(S.i[id]).length) {
    const f = modal.querySelector("form");
    for (const name of ["unit", "stock", "tracking", "costing"]) {
      const field = f.elements[name];
      field.disabled = true;
      field.insertAdjacentHTML("afterend", hidden(name, field.value));
    }
    f.querySelector("p").textContent +=
      " Unit, tracking, inventory type and valuation are fixed after stock activity.";
  }
  if (invoice) {
    if (original) original.data.lines.forEach((r) => addLine(r));
    else addLine();
  }
  if (kind === "journal") {
    addLine();
    addLine();
  }
  if (settle) allocations(id);
  if ($(".summary")) calculate();
}
function allocateOldest() {
  const field = $("#allocationBudget");
  const form = field.form;
  const status = $("#allocationStatus");
  let left = Math.round(100 * Number(field.value));
  if (!field.checkValidity() || !Number.isSafeInteger(left) || left <= 0) {
    status.textContent = "Enter a positive amount with up to two decimals.";
    return;
  }
  const bills = S.open
    .filter(
      (d) =>
        d.party == form.elements.party.value &&
        d.day <= form.elements.day.value &&
        (d.data.currency || "NPR") === "NPR",
    )
    .sort(
      (a, b) =>
        a.due.localeCompare(b.due) || a.day.localeCompare(b.day) || a.id - b.id,
    );
  const plan = new Map();
  for (const d of bills) {
    if (left <= 0) break;
    const value = Math.min(left, d.balance);
    plan.set(d.id, (value / 100).toFixed(2));
    left -= value;
  }
  if (left || plan.size > 100 || form.elements.actual.value) {
    status.textContent =
      "Check the gross amount, posting date and customer or supplier. Apply up to 100 NPR bills at a time. Settle foreign invoices separately.";
    return;
  }
  for (const line of $$("#lines .allocation"))
    line.querySelector("[name=amount]").value =
      plan.get(Number(line.querySelector("[name=invoice]").value)) || "";
  status.textContent =
    "Applied by earliest due date to " +
    plan.size +
    " document(s). Review before posting.";
  field.value = "";
  calculate();
  checkpoints.capture();
}
function allocations(id) {
  $("#allocationBudget").value = "";
  $("#allocationStatus").textContent = "";
  const selected = $('[name="party"]').value;
  $("#lines").innerHTML =
    S.open
      .filter((d) => d.party == selected)
      .map(
        (d) =>
          `<div class="line allocation">${hidden("invoice", d.id)}<span>${d.number} · Due ${d.due}<br>Outstanding ${fmt(d.balance)}</span>${input("amount", "Apply (NPR)", d.id == id ? d.balance / 100 : "", "number", 'max="' + d.balance / 100 + '"', true)}</div>`,
      )
      .join("") || "<p>Choose a contact to allocate payment.</p>";
  calculate();
}
function addLine(r) {
  if (
    ["recipe", "produce", "wip_start", "order"].includes($("form").dataset.type)
  )
    return addMaterial($("form").dataset.type);
  const journal = $("form").dataset.type === "journal";
  const fields = journal
    ? select("account", "Account", accounts()) +
      input("debit", "Debit", "", "number", "", true) +
      input("credit", "Credit", "", "number", "", true)
    : select(
        "product",
        "Item",
        S.items.map((p) => [p.id, p.name]),
        r?.product,
      ) +
      input(
        "qty",
        "Quantity",
        r ? (r.billed_qty ?? r.qty) / 1000 : 1,
        "number",
        'data-qty="true"',
      ) +
      input(
        "price",
        "Rate",
        r ? r.price / 100 : "",
        "number",
        S.role === "Cashier" ? "readonly" : "",
      ) +
      (S.role === "Cashier"
        ? hidden("discount", 0)
        : input("discount", "Discount", r ? r.discount / 100 : 0, "number"));
  $("#lines").insertAdjacentHTML(
    "beforeend",
    `<div class="line ${journal || S.role === "Cashier" ? "journal" : ""}">${fields}${button("", "remove", "trash-2", "bare")}</div>`,
  );
  const line = $("#lines").lastElementChild;
  trackingInputs(line);
  if (r?.pack && line.querySelector("[name=pack]"))
    line.querySelector("[name=pack]").value = r.pack;
  if (r?.bonus && line.querySelector("[name=promotion]"))
    line.querySelector("[name=promotion]").value = "yes";
  $$("[data-qty]").forEach((t) => (t.step = "0.001"));
  calculate();
  icons();
}
function rows() {
  return $$(".line").map((l) =>
    Object.fromEntries(
      [...l.querySelectorAll("[name]")].map((t) => [t.name, t.value]),
    ),
  );
}
document.addEventListener("keydown", (e) => {
  if (e.target.id !== "scanSku" || e.key !== "Enter") return;
  e.preventDefault();
  const field = e.target,
    sku = field.value.trim().toUpperCase();
  const item = S.items.find((p) => p.sku === sku);
  const err = field.form.querySelector(".error");
  field.select();
  if (!item) {
    err.textContent = "Unknown SKU. Check the item code.";
    return;
  }
  const products = $$("#lines [name=product]");
  const match = products.find((el) => el.value == item.id);
  if (match) {
    const qty = match.closest(".line").querySelector("[name=qty]");
    qty.value = (Math.round(Number(qty.value) * 1000) + 1000) / 1000;
    qty.dispatchEvent(new Event("input", { bubbles: true }));
  } else {
    let blank = products.find((el) => !el.value);
    if (!blank) {
      addLine();
      blank = $$("#lines [name=product]").at(-1);
    }
    blank.value = item.id;
    blank.dispatchEvent(new Event("input", { bubbles: true }));
  }
  err.textContent = "";
  field.value = "";
});
function creditPreview(total) {
  const status = $("#creditStatus");
  if (!status) return;
  const f = status.closest("form"),
    p = S.p[f.elements.party.value];
  const limited = p?.credit_limit != null && total != null;
  const outstanding = limited ? openBalance(p) : 0;
  const excess = limited ? outstanding + total - p.credit_limit : 0;
  status.textContent = limited
    ? "Outstanding NPR " +
      fmt(outstanding) +
      " · Limit NPR " +
      fmt(p.credit_limit) +
      " · " +
      (excess > 0
        ? "Above limit by NPR " + fmt(excess)
        : "Remaining credit NPR " + fmt(-excess))
    : "";
  if (!ownerOnly()) return;
  const reason = $("#creditReason");
  const scope =
    excess > 0
      ? JSON.stringify({
          party: p.id,
          limit: p.credit_limit,
          outstanding,
          total,
        })
      : "";
  if (reason.dataset.scope !== scope) reason.value = "";
  reason.dataset.scope = scope;
  reason.required = !!scope;
  $("#creditException").hidden = !scope;
}
function calculate() {
  const box = $(".summary");
  if (!box) return;
  const type = $("form").dataset.type,
    lines = rows();
  const cents = (x) => Math.round((Number(x) || 0) * 100);
  if (type === "journal")
    box.textContent =
      "Debit " +
      fmt(sum(lines, (l) => cents(l.debit))) +
      "  ·  Credit " +
      fmt(sum(lines, (l) => cents(l.credit)));
  else
    try {
      const value = (k) => $("form").elements.namedItem(k)?.value || "";
      const scaled = (v, n = 2) => {
        if (!v) return 0n;
        const [whole, part = ""] = v.split(".");
        if (!/^\d+(\.\d*)?$/.test(v) || part.length > n || whole.length > 14)
          throw Error("Check decimal precision.");
        return BigInt(whole + part.padEnd(n, "0"));
      };
      const round = (v, n) => (v + n / 2n) / n;
      const showAmount = (v) => fmt(Number(v));
      const percent = BigInt(vatFor(value("day")));
      const inclusive = value("pricing") === "inclusive";
      const split = (gross, taxable) => {
        const vat = taxable
          ? round(gross * percent, inclusive ? 10000n + percent : 10000n)
          : 0n;
        return [inclusive ? gross - vat : gross, vat];
      };
      if (
        ["expense", "payroll", "asset", "payment", "receipt"].includes(type)
      ) {
        const allocated = ["payment", "receipt"].includes(type);
        const raw = allocated
          ? lines.reduce((v, l) => v + scaled(l.amount), 0n)
          : scaled(value("amount"));
        const [net, vat] = split(
          raw,
          type === "expense" && value("pricing") !== "none",
        );
        const base = value("tds_base") ? scaled(value("tds_base")) : net;
        let tds = value("tds_rate")
          ? round(base * scaled(value("tds_rate")), 10000n)
          : scaled(value("tds"));
        if (value("tax_policy")) {
          const rule = S.policies.find(
            (r) => r.id == value("tax_policy"),
          ).rules;
          const taxable =
            type === "payroll"
              ? 12n * net - scaled(value("annual_deduction"))
              : base;
          let floor = 0n,
            tax = 0n;
          for (const [cap, rate] of rule.bands) {
            if (floor >= taxable) break;
            const top = cap && BigInt(cap) < taxable ? BigInt(cap) : taxable;
            tax += (top - floor) * BigInt(rate);
            floor = top;
          }
          tds = round(tax, type === "payroll" ? 120000n : 10000n);
        }
        const deductions =
          type === "payroll"
            ? ["SSF", "PF", "CIT"].reduce(
                (s, k) =>
                  s +
                  round(
                    contributionBasis(
                      k,
                      value("day"),
                      scaled(value("contribution_base")) || net,
                    ) * scaled(value(k + "_employee")),
                    10000n,
                  ),
                0n,
              )
            : 0n;
        const actual = value("actual")
          ? scaled(value("actual"))
          : net + vat - tds - deductions;
        if (value("tds_rate") && scaled(value("tds")))
          throw Error("Use either manual TDS or a percentage.");
        box.textContent = `${vat ? "VAT " + showAmount(vat) + " · " : ""}TDS ${showAmount(tds)} · Net transfer NPR ${showAmount(actual)}`;
        return;
      }
      const rate =
        value("currency") === "NPR" ? 1000000n : scaled(value("rate"), 6);
      let net = 0n,
        vat = 0n;
      const bases = lines.map(
        (line) =>
          round(scaled(line.qty, 3) * scaled(line.price), 1000n) -
          scaled(line.discount),
      );
      const bill = scaled(value("bill_discount")),
        total = bases.reduce((a, b) => a + b, 0n);
      let before = 0n,
        allocated = 0n;
      if (bill && bill >= total) throw Error("Check invoice discount.");
      for (const [index, line] of lines.entries()) {
        before += bases[index];
        const target = bill ? round(before * bill, total) : 0n;
        const discounted =
          round(scaled(line.qty, 3) * scaled(line.price), 1000n) -
          scaled(line.discount) -
          (target - allocated);
        allocated = target;
        if (discounted < 0n || (bill && !discounted))
          throw Error("Discount exceeds line value.");
        const [base, tax] = split(
          round(discounted * rate, 1000000n),
          S.i[line.product]?.taxable,
        );
        net += base;
        vat += tax;
      }
      const step = BigInt(value("round_step") || 0),
        gross = step ? round(net + vat, step) * step : net + vat;
      const paid = $$("#extraPayments input").reduce(
        (n, x) => n + scaled(x.value),
        scaled(value("split_amount")),
      );
      if (paid && paid >= gross) throw Error("Leave a positive first payment.");
      if (type === "sale") creditPreview(Number(gross));
      box.textContent =
        (step ? "Rounding " + showAmount(gross - net - vat) + " · " : "") +
        `Net NPR ${showAmount(net)} · VAT (${Number(percent) / 100}%) ${showAmount(vat)} · Total NPR ${showAmount(gross)}${paid > 0n ? " · First payment NPR " + showAmount(gross - paid) : ""}`;
    } catch (e) {
      if (type === "sale") creditPreview(null);
      box.textContent = e.message;
    }
}
document.addEventListener("input", (e) => {
  const t = e.target;
  if (
    t.name === "product" &&
    t.value &&
    t.closest(".line")?.querySelector("[name=price]")
  )
    t.closest(".line").querySelector("[name=price]").value = suggestedRate(
      t.form,
      S.i[t.value],
    );
  if (t.name === "pack" && t.form.dataset.type !== "purchase") {
    const l = t.closest(".line"),
      p = S.i[l.querySelector("[name=product]").value];
    l.querySelector("[name=price]").value = (
      suggestedRate(t.form, p) * (p.units[t.value] || 1)
    ).toFixed(2);
  }
  if (t.name === "product" && t.closest("#lines"))
    trackingInputs(t.closest(".line"));
  if (
    ["tier", "party"].includes(t.name) &&
    t.form?.elements.namedItem("tier") &&
    $("#lines")
  ) {
    for (const el of $$("#lines [name=product]"))
      if (el.value)
        el.closest(".line").querySelector("[name=price]").value =
          suggestedRate(t.form, S.i[el.value]) *
          (S.i[el.value].units[
            el.closest(".line").querySelector("[name=pack]")?.value
          ] || 1);
  }
  if (
    t.name === "party" &&
    ["payment", "receipt"].includes(t.form.dataset.type)
  )
    allocations();
  if (t.form?.dataset.type === "payroll" && t.form.elements.use_attendance) {
    const f = t.form;
    if (t.name === "period" && t.value) {
      const employee = S.staff.find((e) => e.id == f.elements.employee.value);
      f.elements.amount.value = (salaryAt(employee, f) / 100).toFixed(2);
    }
    attendanceTotal(f);
  }
  if (
    t.form &&
    $("#allocationStatus") &&
    ["amount", "day", "actual"].includes(t.name)
  )
    $("#allocationStatus").textContent = "";
  if (t.form) calculate();
});
document.addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target,
    submit = form.querySelector("button.primary"),
    error = form.querySelector(".error");
  if (submit.disabled) return;
  const action = form.dataset.type;
  checkpoints.capture();
  const data = Object.fromEntries(new FormData(form));
  if (["payment", "receipt"].includes(action) && $("#allocationBudget").value) {
    error.textContent =
      "Apply the gross settlement amount first, or clear it to enter allocations manually.";
    return;
  }
  if (action === "ledger_group")
    data.revision = S.accounts.find((a) => a.code === data.account)?.revision;
  if (action === "sale" && ownerOnly()) {
    calculate();
    const reason = $("#creditReason");
    if (reason?.dataset.scope) {
      const approval = JSON.parse(reason.dataset.scope);
      if (!reason.value.trim()) {
        error.textContent = "Enter a reason to authorize a credit exception.";
        return;
      }
      if (
        !confirm(
          "Approve this invoice for " +
            S.p[approval.party].name +
            " at NPR " +
            fmt(approval.outstanding + approval.total - approval.limit) +
            " above the credit limit?",
        )
      )
        return;
      data.credit_override = { ...approval, reason: reason.value.trim() };
    }
  }
  if (action === "pos" && $("#extraPayments")?.childElementCount) {
    data.extra_tenders = $$("#extraPayments .extraTender").map((row) => {
      const ledger = row.querySelector("select"),
        paid = row.querySelector("input");
      delete data[ledger.name];
      delete data[paid.name];
      return { account: ledger.value, amount: paid.value };
    });
  }
  if (action === "permissions" && $("#postingRights input"))
    data.denied = $$("#postingRights input:checked").map((t) => t.value);
  if (action === "permissions" && data.requests_only === "department")
    data.ledger_projects = $$("#projectScope input:checked").map((el) =>
      Number(el.value),
    );
  if (action === "valuation") data.rates = closingRates(form);
  if (action === "pay_run") data.employees = payRows();
  if (action === "match_exact")
    data.lines = $$("[data-match]:checked").map((t) => ({
      id: Number(t.dataset.match),
      entry: Number(t.dataset.entry),
    }));
  if (action === "group_match") {
    for (const side of ["entries", "statements"])
      data[side] = $$(`[data-side="${side}"]:checked`).map((el) =>
        Number(el.value),
      );
  }
  if (action === "fulfill" || action === "goods_note") {
    data.deliver = {};
    for (const el of $$("[data-delivery]")) {
      data.deliver[el.dataset.delivery] = el.value;
      delete data[el.name];
    }
  }
  if (action === "retain_worksheet") data.branches = JSON.parse(data.branches);
  if (data.book === "regular") delete data.book;
  if (["purchase", "sale", "quote", "pos", "order", "expense"].includes(action))
    data.expected_vat = vatFor(data.day);
  if (action === "clear") data.expected_cleared = !data.day;
  if ($("#lines")) {
    $$(".line [name]").forEach((t) => delete data[t.name]);
    data.lines = rows().filter((l) => !l.invoice || Number(l.amount));
  }
  form.dataset.key ||= crypto.randomUUID();
  submit.disabled = true;
  error.textContent = "";
  try {
    if (data.project === "0") delete data.project;
    if (action === "produce") data.qty = data.outputQty;
    if (action === "evidence") await encodeEvidence(data);
    if (action === "bill_layout") await encodeLogo(data);
    if (action === "pos" && !navigator.onLine) {
      if (
        !confirm(
          "Queue this sale for automatic posting when this tab reconnects? Stock and VAT will be rechecked. Wait for a voucher number before issuing a receipt.",
        )
      ) {
        submit.disabled = false;
        return;
      }
      await checkpoints.queueSale(form, data);
      return;
    }
    checkpoints.sending(form.dataset.key);
    const result = await api({ ...data, action, key: form.dataset.key });
    checkpoints.sending(form.dataset.key, true);
    checkpoints.forget(form.dataset.key);
    if (action === "begin_mfa") {
      operationForm("confirm_mfa", result.secret);
      return;
    }
    if (
      action === "login" ||
      action === "register" ||
      (action === "confirm_mfa" && S.enroll)
    ) {
      location.reload();
      return;
    }

    if (action === "company") {
      location.reload();
      return;
    }
    await refresh();
    // A late receipt must not replace the cashier's next bill.
    if (action === "pos" && (!form.isConnected || !modal.open)) {
      toast("Posted " + (S.d[result.doc]?.number || "sale"));
      return;
    }
    modal.close();
    modal.replaceChildren();
    if (result.doc) detail(result.doc);
    else if (result.payments)
      show(
        "Salary payments",
        documents(result.payments.map((id) => S.d[id])),
        true,
      );
    else
      toast(
        result.pending ? "Journal submitted for review" : "Saved successfully",
      );
  } catch (err) {
    error.textContent = err.message;
    submit.disabled = false;
  }
});
