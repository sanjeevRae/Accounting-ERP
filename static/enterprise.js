"use strict";
const controlForms = {
  mail_invoice: "Email invoice copy",
  mail_reminders: "Weekly reminders",
  valuation: "Post adjustment",
  interest_receipt: "Collect interest",
  interest_policy: "Automatic interest",
  reserve: "Reserve stock",
  release_stock: "Release reservation",
  wip_start: "Start production job",
  wip_finish: "Complete production job",
  scrap: "Write off stock",
  product_policy: "Item policy",
  series: "Journal series",
  tax_policy: "New tax rule",
  request_goods: "Request goods",
  decide: "Review request",
  eligibility: "Fund eligibility",
  fund_policy: "Contribution policy",
  preferences: "Company options",
  history_undo: "Reverse import",
  permissions: "Posting access",
  department_budget: "Payroll budget",
  staff_advance: "Employee advance or recovery",
  portal: "Portal access",
  leave: "Request leave",
  revoke: "Revoke a session",
  bounce: "Dishonoured cheque",
};
Object.assign(kinds, {
  accrual: "Closing adjustment",
  interest_receipt: "Interest receipt",
  scrap: "Stock loss",
  staff_advance: "Employee advance",
  wip_start: "Production started",
  wip_finish: "Production finished",
});
Object.assign(glyphs, {
  accrual: "book-open",
  interest_receipt: "receipt",
  scrap: "trash-2",
  staff_advance: "users",
  wip_start: "factory",
  wip_finish: "package",
});
const optionalSelect = (key, label, options, blank) =>
  select(key, label, options, "", blank).replace(" required", "");
function stockPolicy(p = {}) {
  return (
    select(
      "costing",
      "Valuation",
      [
        ["average", "Moving average"],
        ["fifo", "FIFO"],
      ],
      p.costing || "average",
      "",
    ) +
    input(
      "variant",
      "Variant · size / colour",
      p.variant,
      "text",
      "maxlength=80",
      true,
    ) +
    input(
      "minimum",
      "Minimum per base unit, before VAT",
      (p.minimum || 0) / 100,
      "number",
      "",
      true,
    ) +
    input(
      "mrp",
      "MRP per base unit, with VAT",
      (p.mrp || 0) / 100,
      "number",
      "",
      true,
    ) +
    input("buy", "Promotion · paid units", p.buy || 0, "number", "", true) +
    input("free", "Free units", p.free || 0, "number", "", true) +
    '<label class="full">Packs · one per line<textarea name="units" rows="2" maxlength="500" placeholder="Box=12">' +
    esc(
      Object.entries(p.units || {})
        .map(([n, f]) => n + "=" + f)
        .join("\n"),
    ) +
    "</textarea></label>"
  );
}
const billedUnits = (r) =>
  (r.billed_qty ?? r.qty) / 1000 +
  " " +
  esc(r.pack || r.unit) +
  (r.bonus ? " + " + r.bonus / 1000 + " free" : "");
function controlForm(kind, id) {
  const note = (m) => '<p class="full">' + esc(m) + "</p>",
    key = hidden("id", id),
    opts = (a) => a.map((x) => [x, x]);
  let body = "",
    submit = "Save";
  switch (kind) {
    case "mail_invoice": {
      const d = S.d[id],
        address = S.p[d.party].contact;
      body =
        key +
        hidden("recipient", address) +
        note(
          "Queue an itemized text copy of " +
            d.number +
            " to " +
            address +
            "? Confirm this is the approved billing address.",
        );
      submit = "Queue email";
      break;
    }
    case "mail_reminders": {
      const p = S.p[id],
        active = S.preferences.reminders?.[id];
      body =
        hidden("party", id) +
        hidden("recipient", p.contact) +
        hidden("enabled", active ? "no" : "yes") +
        note(
          active
            ? "Stop weekly payment reminders for " + p.name + "?"
            : "Confirm customer consent and the address " +
                p.contact +
                " for " +
                p.name +
                ". A weekly summary will include unpaid invoice numbers, due dates and amounts.",
        );
      submit = active ? "Disable reminders" : "Enable reminders";
      break;
    }
    case "valuation":
      return adjustmentForm();
    case "interest_receipt":
      body =
        todayField() +
        cashField() +
        select(
          "party",
          "Customer",
          S.parties
            .filter((p) => p.kind === "customer")
            .map((p) => [p.id, p.name]),
        ) +
        amountField() +
        memoField(false);
      submit = "Post receipt";
      break;
    case "interest_policy": {
      const rule = S.preferences.automatic_interest;
      body =
        select(
          "enabled",
          "Daily interest on all overdue sales",
          yn,
          rule ? "yes" : "no",
          "",
        ) +
        input("start", "First chargeable day", rule?.start || S.today, "date") +
        input(
          "rate",
          "Annual interest %",
          rule?.rate || 0,
          "number",
          "max=100",
        ) +
        note(
          "Only enable with agreed customer terms. The daily maintenance job accrues through yesterday using opening balances and ACT/365. It never sends a bill.",
        );
      break;
    }
    case "product_policy":
      body =
        hidden("product", id) +
        hidden("revision", S.i[id].revision) +
        note(S.i[id].sku + " · " + S.i[id].name) +
        stockPolicy(S.i[id]);
      break;
    case "reserve":
      body =
        itemField() +
        warehouseField() +
        select(
          "party",
          "Customer",
          S.parties
            .filter((p) => p.kind === "customer")
            .map((p) => [p.id, p.name]),
        ) +
        qtyField() +
        input("until", "Reserve through", S.today, "date");
      break;
    case "release_stock":
      body = key + note("Release reserved stock #" + id + " for sale?");
      submit = "Release";
      break;
    case "scrap":
      body =
        todayField() +
        itemField() +
        warehouseField() +
        qtyField() +
        input("lot", "Batch or serials", "", "text", "", true) +
        select("reason", "Reason", opts(["Expired", "Damaged", "Scrap"])) +
        memoField(false);
      submit = "Write off";
      break;
    case "wip_start":
      body =
        todayField() +
        warehouseField() +
        itemField("output", "Finished item") +
        qtyField("outputQty", "Expected output") +
        input("memo", "Job name", "", "text", "maxlength=120") +
        '<div class="full"><h3>Issue materials</h3><div id="lines"></div>' +
        button("Add material", "add", "plus", "link") +
        "</div>";
      submit = "Start production";
      break;
    case "wip_finish":
      body =
        hidden("job", id) +
        lotFields(
          S.i[S.jobs.find((j) => j.id == id).output_id],
          true,
          "Output",
        ) +
        todayField() +
        warehouseField() +
        input("overhead", "Booked overhead to absorb", 0, "number") +
        select(
          "overhead_account",
          "Expense account",
          accounts("Expense"),
          "5900",
          "",
        ) +
        memoField(true);
      submit = "Receive finished goods";
      break;
    case "series":
      body =
        input("name", "Voucher type") +
        input(
          "prefix",
          "Prefix",
          "",
          "text",
          'maxlength=8 pattern="[A-Za-z0-9]+"',
        ) +
        input("start", "First number", 1, "number");
      break;
    case "tax_policy":
      body =
        input("name", "Category name") +
        input("effective", "Effective from", S.today, "date") +
        select("category", "Method", opts(["Salary", "Withholding"])) +
        note(
          "Salary uses gross × 12 less annual deductions. Enter increasing annual NPR upper bounds and percentages, one band per line. Finish with *,rate. For flat withholding use only *,rate. Confirm rates with your accountant.",
        ) +
        '<label class="full">Upper bound,rate (%)<textarea required name="bands" rows="6" placeholder="100000,1&#10;*,10"></textarea></label>';
      break;
    case "staff_advance":
      body =
        todayField() +
        cashField() +
        select(
          "employee",
          "Employee",
          S.staff.map((e) => [e.id, e.name]),
        ) +
        select("purpose", "Type", opts(["Advance", "Loan", "Recovery"])) +
        amountField() +
        memoField(false);
      submit = "Post";
      break;
    case "department_budget":
      body =
        input("department", "Department") +
        input("year", "AD year", S.today.slice(0, 4), "number") +
        amountField();
      break;
    case "request_goods":
      body =
        (S.requestDesk
          ? hidden("cid", S.requestDesk.cid) +
            select(
              "product",
              "Item",
              S.requestDesk.items.map((p) => [
                p.id,
                p.sku + " · " + p.name + " (" + p.unit + ")",
              ]),
            )
          : itemField("product", "Item", true)) +
        qtyField() +
        memoField(false);
      submit = "Submit for review";
      break;
    case "decide": {
      const r = S.approvals.find((x) => x.id == id);
      body =
        key +
        note(r.details.name + " · " + r.details.memo + " · " + r.decision) +
        select("status", "Decision", opts(["Approved", "Rejected"])) +
        memoField(false);
      break;
    }
    case "history_undo":
      body =
        key +
        note(
          "Reverse all vouchers in history batch #" +
            id +
            " in reverse order. This posts new vouchers and preserves the source IDs. This cannot be undone.",
        ) +
        todayField() +
        memoField(false);
      submit = "Reverse batch";
      break;
    case "fund_policy":
      body =
        select("fund", "Fund", opts(["SSF", "PF", "CIT"])) +
        input("effective", "From payment date", S.today, "date") +
        select("mode", "Rate policy", opts(["Fixed", "Manual"]), "Fixed", "") +
        input("worker", "Employee %", 0, "number", "max=100") +
        input("business", "Employer %", 0, "number", "max=100") +
        input("cap", "Maximum base (NPR, zero for no limit)", 0, "number") +
        input(
          "reference",
          "Authority or reference",
          "",
          "text",
          "maxlength=100",
        ) +
        note(
          "Fixed rates apply when a fund is used. Set eligibility separately. A manual rule ends fixed rates.",
        );
      break;
    case "eligibility": {
      const policies = S.preferences.funds?.[id] || {};
      body =
        hidden("employee", id) +
        note(
          S.staff.find((e) => e.id == id).name +
            " · Applies to new payroll vouchers for this employee.",
        ) +
        ["SSF", "PF", "CIT"]
          .map((k) =>
            select(
              k,
              k,
              opts(["Optional", "Required", "Excluded"]),
              policies[k] || "Optional",
              "",
            ),
          )
          .join("");
      break;
    }
    case "preferences":
      body =
        select(
          "bilingual",
          "English and Nepali bill headings",
          yn,
          S.preferences.bilingual ? "yes" : "no",
          "",
        ) +
        select(
          "two",
          "Two reviews for new requisitions",
          yn,
          S.preferences.two ? "yes" : "no",
          "",
        ) +
        note(
          "Two reviews require three different people including a final owner.",
        );
      break;
    case "permissions":
      body =
        select(
          "username",
          "Accountant",
          S.members
            .filter((m) => m.role === "Accountant")
            .map((m) => [m.user__username, m.user__username]),
        ) +
        input("department", "Department", "", "text", "maxlength=80", true) +
        select("requests_only", "Posting", [
          ["yes", "Requisitions only"],
          ["department", "Department ledger & requisitions"],
          ["no", "Standard accountant"],
        ]) +
        '<div class="full" id="projectScope" hidden><h3>Allowed projects</h3><p>Only vouchers entirely within these projects are visible. Posting is limited to purchase requests.</p>' +
        (S.projects
          .map(
            (p) =>
              '<label class="restrictAction"><input type="checkbox" value="' +
              p.id +
              '">' +
              esc(p.name) +
              "</label>",
          )
          .join("") || "<p>Create a project first.</p>") +
        '</div><div class="full" id="postingRights"></div>';
      break;
    case "portal":
      body =
        input("username", "Dedicated login") +
        select("profile", "Profile", [
          ["remove", "Revoke access"],
          ...S.staff.map((e) => ["employee-" + e.id, "Staff · " + e.name]),
          ...S.parties.map((p) => ["party-" + p.id, p.kind + " · " + p.name]),
        ]) +
        input(
          "allowance",
          "Staff leave days per AD year",
          0,
          "number",
          "max=366",
        ) +
        select(
          "monthly",
          "Leave entitlement",
          [
            ["no", "Annual"],
            ["yes", "Monthly · whole days earned to date"],
          ],
          "no",
          "",
        ) +
        note(
          "Use an existing login without company memberships. Confirm the username and profile before saving.",
        );
      break;
    case "leave":
      body =
        hidden("cid", id) +
        input("start", "First day", S.today, "date") +
        input("end", "Last day", S.today, "date") +
        memoField(false);
      break;
    case "revoke":
      body = key + note("End this login on its next request?");
      submit = "Revoke";
      break;
    case "bounce":
      body =
        key +
        hidden("status", "Bounced") +
        note(
          "Reverse the deposited settlement and reopen the bill? Unmatch any reconciled bank entry first.",
        );
      submit = "Reverse settlement";
      break;
  }
  financeDialog(kind, body, submit, kind === "wip_start");
  if (kind === "wip_start") addMaterial(kind);
  if (kind === "bounce")
    modal.querySelector("form").dataset.type = "cheque_action";
}
function portalView() {
  $("#app").innerHTML =
    '<section class="portal">' +
    heading("My statements", esc(S.username), button("Sign out", "logout")) +
    S.portals
      .map(
        (p) =>
          '<article class="sheet"><div class="bar"><b>' +
          esc(p.company) +
          " · " +
          esc(p.name) +
          "</b></div>" +
          (p.requests
            ? '<div class="bar">' +
              p.leave +
              " leave days available" +
              button("Request leave", "new:leave:" + p.cid) +
              "</div>" +
              table(
                ["From", "Through", "Status", "Decision"],
                p.requests.map((x) => [
                  "",
                  x.details.start,
                  x.details.end,
                  badge(x.status),
                  esc(x.decision),
                ]),
              )
            : "") +
          table(
            ["Date", "Voucher", "Type", "Gross NPR", "VAT", "Due"],
            p.docs.map((d) => [
              "",
              d.day,
              d.number,
              esc(kinds[d.kind]),
              money(d.total),
              money(d.tax),
              d.due || "N/A",
            ]),
          ) +
          "</article>",
      )
      .join("") +
    "</section>";
  icons();
}
const ctl = (kind, id = "") =>
  button(controlForms[kind], "new:" + kind + ":" + id, "plus");
function controlsView() {
  const owner = ownerOnly(),
    tabs = [
      "Stock",
      "Requests",
      "Branches",
      "Planning",
      "Access",
      ...(owner ? ["Closing", "Tax review", "Mail", "Staff", "Policies"] : []),
    ];
  if (!tabs.includes(tab)) tab = tabs[0];
  let actions = "",
    body = "",
    caption = "";
  const title = (s) => '<div class="bar"><b>' + s + "</b></div>";
  if (tab === "Stock") {
    caption =
      "Base quantities by item. Reservations expire at the end of the selected day.";
    if (S.write)
      actions = ctl("reserve") + ctl("wip_start") + (owner ? ctl("scrap") : "");
    body =
      title("Reserved stock") +
      table(
        ["No.", "Customer", "SKU", "Warehouse", "Qty", "Through", ""],
        S.holds.map((r) => [
          "",
          r.id,
          esc(S.p[r.party_id].name),
          esc(S.i[r.product_id].sku),
          esc(S.warehousesById[r.warehouse_id]),
          r.quantity / 1000,
          r.until,
          S.write ? ctl("release_stock", r.id) : "",
        ]),
      ) +
      title("Production jobs") +
      table(
        ["Job", "Output", "Qty", "WIP cost", "Status"],
        S.jobs.map((j) => [
          "",
          button(esc(j.name), "doc:" + j.start_id, "", "link"),
          esc(S.i[j.output_id].name),
          j.quantity / 1000,
          money(S.d[j.start_id].total),
          j.finish_id
            ? button("Completed", "doc:" + j.finish_id)
            : S.write
              ? ctl("wip_finish", j.id)
              : "Open",
        ]),
      ) +
      title("Valuation and selling rules") +
      table(
        ["SKU", "Variant", "Costing", "Packs", "Minimum", "MRP", "Offer", ""],
        S.items.map((p) => [
          "",
          button(esc(p.sku), "product:" + p.id, "", "link"),
          esc(p.variant),
          esc(p.costing),
          esc(Object.keys(p.units).join(", ")),
          money(p.minimum),
          money(p.mrp),
          p.buy ? p.buy + " + " + p.free : "N/A",
          owner ? ctl("product_policy", p.id) : "",
        ]),
      );
  } else if (tab === "Requests") {
    caption =
      "Purchase requests and leave decisions. Approved requests do not post to the ledger.";
    actions =
      (S.write || S.access.requests_only) && !(owner && S.preferences.two)
        ? ctl("request_goods")
        : "";
    body = table(
      [
        "Request",
        "By",
        "Department",
        "Item / employee",
        "Qty or dates",
        "Reason",
        "Status",
        "Review history",
        "",
      ],
      S.approvals.map((r) => [
        "",
        r.kind + " #" + r.id,
        esc(r.author__username),
        esc(r.details.department),
        esc(r.details.name),
        r.details.qty
          ? r.details.qty / 1000
          : r.details.start + " – " + r.details.end,
        esc(r.details.memo),
        badge(r.status),
        esc(r.decision),
        S.write &&
        ["Pending", "Reviewed"].includes(r.status) &&
        r.author__username !== S.username &&
        r.reviewer__username !== S.username &&
        (r.status === "Pending" && r.details.two
          ? !owner
          : owner || r.details.by_owner)
          ? ctl("decide", r.id)
          : "",
      ]),
    );
  } else if (tab === "Mail") {
    caption = S.mailEnabled
      ? "Review customer consent before enabling reminders. Accepted means the mail server accepted the message."
      : "Email delivery is disabled. Configure authenticated SMTP and the mail timer on the server to enable it.";
    body = table(
      ["Customer", "Contact", "Weekly reminders", ""],
      S.parties
        .filter((p) => p.kind === "customer")
        .map((p) => [
          "",
          esc(p.name),
          esc(p.contact),
          S.preferences.reminders?.[p.id] ? "Enabled" : "Off",
          S.mailEnabled || S.preferences.reminders?.[p.id]
            ? ctl("mail_reminders", p.id)
            : "",
        ]),
    );
    if (S.mailEnabled)
      body +=
        title("Latest mail jobs") +
        table(
          ["Job", "Customer", "Type", "Invoice", "Status"],
          S.mailJobs.map((j) => [
            "",
            j.id,
            esc(S.p[j.party_id].name),
            esc(j.kind),
            esc(j.invoice__number || "N/A"),
            esc(j.state),
          ]),
        );
  } else if (tab === "Tax review") {
    caption =
      "BS fiscal year worksheets · local calculations only. Confirm allowances and pool rates with your accountant.";
    body = worksheetPanel();
  } else if (tab === "Closing") {
    const policy = S.preferences.automatic_interest;
    caption = policy
      ? "Automatic interest · " +
        esc(policy.rate) +
        "% from " +
        esc(policy.start)
      : "Automatic interest is off. Preview accruals and valuation entries before posting.";
    actions =
      ctl("valuation") + ctl("interest_policy") + ctl("interest_receipt");
    body =
      bookMetrics([
        ["Accrued interest", glBalance("INTREC") || 0],
        ["Allowance", -(glBalance("ALLOW") || 0)],
        ["Unrealized FX", (glBalance("FXAR") || 0) + (glBalance("FXAP") || 0)],
      ]) +
      documents(
        S.docs.filter((d) => ["accrual", "interest_receipt"].includes(d.kind)),
      );
  } else if (tab === "Branches") {
    caption =
      "Combine branch companies with matching charts in NPR. Review intercompany eliminations separately.";
    body =
      '<div class="fields planning">' +
      input("start", "From", rangeFrom, "date") +
      input("end", "Through", rangeTo, "date") +
      S.companies
        .map(
          (c) =>
            '<label><input type="checkbox" data-branch="' +
            c.id +
            '" checked>' +
            esc(c.name) +
            "</label>",
        )
        .join("") +
      '<label class="full">Current period eliminations · optional, one per line<textarea name="eliminations" rows="3" placeholder="Debit code,Credit code,NPR,Reason"></textarea></label>' +
      button("Compare periods", "combine", "chart-column", "primary") +
      '</div><div id="branchHistory" class="bar"></div><div id="combined"></div>' +
      (owner ? branchRegister() : "");
  } else if (tab === "Planning") {
    caption =
      "Estimates for review. No automatic journal or collection notice.";
    body = planning();
  } else if (tab === "Access") {
    caption = "Active sessions and the ten most recent sign-in attempts.";
    actions = owner ? ctl("permissions") + ctl("portal") : "";
    body =
      table(
        ["Browser", "Address", "Last active", ""],
        S.devices.map((d) => [
          "",
          esc(d.agent),
          esc(d.ip),
          esc(new Date(d.seen).toLocaleString()),
          d.current ? badge("This device") : ctl("revoke", d.id),
        ]),
      ) +
      table(
        ["Sign-in", "Address", "Result"],
        S.attempts.map((d) => [
          "",
          esc(new Date(d.created).toLocaleString()),
          esc(d.ip),
          badge(d.success ? "Success" : "Failed", d.success ? "" : "amber"),
        ]),
      );
    if (owner)
      body +=
        title("Portal users") +
        table(
          ["Login", "Profile", "Leave"],
          S.links.map((p) => [
            "",
            esc(p.user__username),
            esc(
              p.employee_id
                ? S.staff.find((e) => e.id === p.employee_id)?.name
                : S.p[p.party_id]?.name,
            ),
            p.employee_id
              ? p.allowance + (p.monthly ? " · monthly accrual" : " · annual")
              : "",
          ]),
        ) +
        title("Company access") +
        table(
          ["Login", "Role", "Department", "Write restriction"],
          S.members.map((m) => [
            "",
            esc(m.user__username),
            m.role,
            esc(m.access.department),
            m.access.ledger_projects?.length
              ? "Department ledger · " +
                m.access.ledger_projects.length +
                " projects"
              : m.access.requests_only
                ? "Requests only"
                : (m.access.denied?.length || 0) + " restrictions",
          ]),
        );
  } else if (tab === "Staff") {
    caption = "Employee principal balances and gross payroll by calendar year.";
    actions =
      ctl("staff_advance") + ctl("department_budget") + ctl("fund_policy");
    const actual = {},
      balances = {};
    for (const d of S.docs)
      if (!d.reversed && d.data.employee) {
        const id = d.data.employee;
        if (d.kind === "staff_advance")
          balances[id] = (balances[id] || 0) + d.data.principal;
        if (d.kind === "payroll") {
          const dep = S.staff.find((e) => e.id === id)?.department,
            key = JSON.stringify([d.day.slice(0, 4), dep]);
          actual[key] = (actual[key] || 0) + d.total;
        }
      }
    body =
      table(
        ["Employee", "Department", "Outstanding", ""],
        S.staff.map((e) => [
          "",
          esc(e.name),
          esc(e.department),
          money(balances[e.id] || 0),
          ctl("eligibility", e.id),
        ]),
      ) +
      title("Contribution policies by payment date") +
      table(
        ["Fund", "From", "Employee", "Employer", "Base cap", "Reference"],
        (S.preferences.fund_policies || [])
          .slice()
          .reverse()
          .map((r) => [
            "",
            r.fund,
            r.effective,
            r.mode === "Fixed" ? r.employee / 100 + "%" : "Manual",
            r.mode === "Fixed" ? r.employer / 100 + "%" : "Manual",
            r.cap ? money(r.cap) : "None",
            esc(r.reference),
          ]),
      ) +
      title("Department payroll budgets") +
      table(
        ["Year", "Department", "Budget", "Gross pay", "Remaining"],
        Object.entries(S.preferences.budgets || {}).flatMap(([y, rows]) =>
          Object.entries(rows).map(([dep, n]) => {
            const v = actual[JSON.stringify([y, dep])] || 0;
            return ["", esc(y), esc(dep), money(n), money(v), money(n - v)];
          }),
        ),
      ) +
      documents(S.docs.filter((d) => d.kind === "staff_advance"));
  } else {
    caption = "Configure the next journal number and dated tax rules.";
    actions = ctl("series") + ctl("tax_policy") + ctl("preferences");
    body =
      table(
        ["Journal type", "Prefix", "Next number"],
        S.series.map((s) => ["", esc(s.name), esc(s.prefix), s.next_number]),
      ) +
      table(
        ["Rule", "Method", "Effective", "Upper bound → rate"],
        S.policies.map((p) => [
          "",
          esc(p.name),
          esc(p.rules.category),
          p.effective,
          p.rules.bands
            .map(
              ([n, r]) => (n === null ? "∞" : fmt(n)) + " → " + r / 100 + "%",
            )
            .join(" · "),
        ]),
      );
  }
  if (tab === "Policies" && S.batches.length)
    body +=
      title("Voucher history imports") +
      table(
        ["Batch", "Digest", "Vouchers", ""],
        S.batches.map((b) => [
          "",
          b.id,
          esc(b.digest),
          b.count,
          ctl("history_undo", b.id),
        ]),
      );
  return (
    heading(
      "Control desk",
      "Stock, approvals and company policies",
      '<a class="button" href="/api/v1/companies/' +
        S.company.id +
        '/vouchers/?format=xlsx">Excel register</a>' +
        button("Compact", "compact", "list"),
    ) +
    '<article class="sheet"><div class="tools"><div class="tabs">' +
    tabs
      .map((t) => button(t, "tab:" + t, "", t === tab ? "selected" : ""))
      .join("") +
    "</div>" +
    button("CSV", "csv", "download", "bare") +
    '</div><div class="bar financeIntro"><span>' +
    caption +
    '</span><div class="actions">' +
    actions +
    "</div></div>" +
    body +
    "</article>"
  );
}

function planning() {
  const currencies = [
    ...new Set(
      S.open.map((d) => d.data.currency).filter((x) => x && x !== "NPR"),
    ),
  ];
  return (
    '<div class="fields planning">' +
    input("interest", "Overdue interest % p.a.", 0, "number") +
    input("provision", "Overdue provision %", 0, "number", "max=100") +
    input("commission", "Net sales commission %", 0, "number", "max=100") +
    currencies
      .map((c) =>
        input(
          "fx" + c,
          "NPR per " + esc(c),
          "",
          "text",
          'inputmode="decimal"',
          true,
        ),
      )
      .join("") +
    button("Calculate", "estimates", "calculator", "primary") +
    '</div><div id="estimates"></div>'
  );
}
function estimates() {
  const get = (k) => Number($(".planning [name=" + k + "]")?.value || 0);
  const interest = get("interest"),
    provision = get("provision"),
    commission = get("commission");
  if (![interest, provision, commission].every((v) => v >= 0 && v <= 100))
    return toast("Use percentages from 0 to 100.");
  const rows = S.open.map((d) => {
    const days = d.due
        ? Math.max(0, (date(S.today) - date(d.due)) / 86400000)
        : 0,
      sale = d.kind === "sale",
      rate = get("fx" + d.data.currency);
    const delta =
      rate > 0 && d.data.rate
        ? Math.round(d.balance * ((rate * 1e6) / d.data.rate - 1)) *
          (sale ? 1 : -1)
        : null;
    return [
      "doc:" + d.id,
      d.number,
      esc(partyName(d)),
      money(d.balance),
      days,
      money(Math.round((d.balance * days * interest) / 36500)),
      money(sale && days ? Math.round((d.balance * provision) / 100) : 0),
      delta === null ? "N/A" : money(delta),
    ];
  });
  const totals = new Map();
  for (const d of S.docs)
    if (
      !d.reversed &&
      ["sale", "pos", "credit"].includes(d.kind) &&
      d.day >= S.fy
    ) {
      const author =
        d.kind === "credit" ? S.d[d.data.against]?.author : d.author;
      totals.set(
        author,
        (totals.get(author) || 0) +
          (d.total - d.tax - (d.data.rounding || 0)) *
            (d.kind === "credit" ? -1 : 1),
      );
    }
  $("#estimates").innerHTML =
    '<div class="bar">Open bills today · simple interest on ACT/365 · FX gain positive</div>' +
    table(
      [
        "Voucher",
        "Party",
        "Open NPR",
        "Late days",
        "Interest",
        "Bad debt reserve",
        "FX change",
      ],
      rows,
    ) +
    '<div class="bar">Commission by original bill author · fiscal year to date</div>' +
    table(
      ["By", "Net sales", "Commission"],
      [...totals].map(([u, n]) => [
        "",
        esc(u),
        money(n),
        money(Math.round((n * commission) / 100)),
      ]),
    );
}
async function loadBranchHistory() {
  const box = $("#branchHistory");
  if (!box) return;
  const data = await api({ action: "branch_history" });
  if (!box.isConnected || !data.rows.length) return;
  box.innerHTML =
    select(
      "savedBranch",
      "Saved worksheets",
      data.rows.map((r) => [
        r.id,
        r.title + " · " + r.start + " to " + r.end + " · #" + r.id,
      ]),
    ) + button("Open saved", "openWorksheet", "folder-open");
  icons();
}

async function openWorksheet() {
  const id = $("[name=savedBranch]").value;
  if (!id) return toast("Select a saved worksheet.");
  const box = $("#combined");
  const saved = await api({ action: "branch_history", id });
  if (!box.isConnected) return;
  $(".planning [name=start]").value = saved.start;
  $(".planning [name=end]").value = saved.end;
  $(".planning [name=eliminations]").value = saved.eliminations;
  for (const input of $$("[data-branch]"))
    input.checked = saved.branches.includes(Number(input.dataset.branch));
  renderComparison(box, saved.start, saved.end, saved.report, esc(saved.title));
}

function saveWorksheet() {
  const box = $("#combined");
  if (!box?.snapshot) return;
  const { branches, eliminations, start, end, token } = box.snapshot;
  show(
    "Save branch worksheet",
    '<form data-type="retain_worksheet">' +
      hidden("token", token) +
      hidden("branches", JSON.stringify(branches)) +
      hidden("start", start) +
      hidden("end", end) +
      '<textarea hidden name="eliminations">' +
      esc(eliminations) +
      "</textarea><p>" +
      esc(start) +
      " to " +
      esc(end) +
      " · " +
      branches.length +
      " selected</p>" +
      input("title", "Reference", "", "text", "maxlength=100") +
      '<div class="error" role="alert"></div><footer><button class="primary">Save</button></footer></form>',
  );
}

async function compareBranches() {
  const start = $(".planning [name=start]").value,
    end = $(".planning [name=end]").value;
  const container = $("#combined");
  const params = {
    action: "combined",
    eliminations: $(".planning [name=eliminations]").value,
    start,
    end,
    branches: $$("[data-branch]:checked").map((x) => Number(x.dataset.branch)),
  };
  const data = await api(params);
  if (!container.isConnected) return;
  renderComparison(container, start, end, data, null, params);
}
function renderComparison(container, start, end, data, title, params) {
  container.snapshot = params ? { ...params, token: data.token } : null;
  const total = (kind, k) =>
    sum(
      data.rows.filter((r) => r.kind === kind),
      (r) => r[k],
    );
  const income = -total("Income", "current"),
    prior = -total("Income", "prior"),
    expense = total("Expense", "current");
  const cogs = data.rows.find((r) => r.code === "5000")?.current || 0;
  const liquid = data.rows.filter((r) => r.book),
    cash = sum(liquid, (r) => r.closing),
    change = sum(liquid, (r) => r.current);
  const days = 1 + (date(end) - date(start)) / 86400000;
  const metric = (name, value) => ["", name, value];
  container.innerHTML =
    '<div class="bar">' +
    (title
      ? "Saved · " + title + " · "
      : S.write && params.branches.includes(S.company.id)
        ? button("Save worksheet", "saveWorksheet", "save")
        : "") +
    esc(data.branches.join(" + ")) +
    " · " +
    esc(start) +
    " – " +
    esc(end) +
    " · previous period starts " +
    esc(data.previous) +
    "</div>" +
    table(
      ["Operating results", "NPR"],
      [
        metric("Income", money(income)),
        metric(
          "Cash runway at period net outflow",
          change < 0
            ? Math.max(0, (cash * days) / -change).toFixed(1) + " days"
            : "No net outflow",
        ),
        metric("Net result", money(income - expense)),
        metric(
          "Income growth",
          prior > 0 ? ((income / prior - 1) * 100).toFixed(2) + "%" : "N/A",
        ),
        metric(
          "Break-even income · only COGS variable",
          income > cogs
            ? money(Math.round(((expense - cogs) * income) / (income - cogs)))
            : "N/A",
        ),
        metric("Closing assets", money(total("Asset", "closing"))),
        metric("Closing liabilities", money(-total("Liability", "closing"))),
        metric(
          "Equity including open results",
          money(total("Asset", "closing") + total("Liability", "closing")),
        ),
      ],
    ) +
    '<div class="bar">Signed ledger amounts · credits negative · period columns exclude year-end transfers</div>' +
    table(
      [
        "Code",
        "Account",
        "Class",
        "Prior · internal transfers eliminated",
        "Elimination",
        "Period",
        "Closing",
      ],
      data.rows.map((r) => [
        "",
        esc(r.code),
        esc(r.name),
        esc(r.kind),
        money(r.prior),
        money(r.eliminated || 0),
        money(r.current),
        money(r.closing),
      ]),
    ) +
    (data.eliminations.length
      ? table(
          ["Debit", "Credit", "Amount", "Reason"],
          data.eliminations.map((e) => [
            "",
            esc(e.debit),
            esc(e.credit),
            money(e.amount),
            esc(e.memo),
          ]),
        )
      : "");
  icons();
}
function documentTools(d) {
  let out = d.kind === "accrual" ? adjustmentDetail(d.data) : "";
  if (d.data.held_qty)
    out +=
      "<p>Reservation #" +
      d.data.reservation +
      " · " +
      d.data.held_qty / 1000 +
      " base units filled</p>";
  if (["sale", "purchase", "pos"].includes(d.kind) && d.party && !d.reversed) {
    const email = S.p[d.party].contact;
    if (S.mailEnabled && d.kind === "sale" && d.data.lines?.length)
      out += ctl("mail_invoice", d.id);
    if (/^[^\s@?&#]+@[^\s@?&#]+\.[^\s@?&#]+$/.test(email)) {
      const subject =
        (d.kind === "sale" && d.balance && d.due < S.today
          ? "Payment reminder · "
          : "") +
        d.number +
        " · " +
        d.data.issuer[0];
      const body = [
        d.data.issuer[0],
        d.number + " · " + d.day,
        ...(d.data.lines || []).map(
          (l) => l.name + " · NPR " + fmt(l.net + l.tax),
        ),
        "VAT NPR " + fmt(d.tax),
        "Total NPR " + fmt(d.total),
        ...(d.kind === "pos"
          ? []
          : ["Balance NPR " + fmt(d.balance), "Due " + d.due]),
      ].join("\n");
      out +=
        '<a href="mailto:' +
        encodeURIComponent(email) +
        "?subject=" +
        encodeURIComponent(subject) +
        "&amp;body=" +
        encodeURIComponent(body) +
        '">Draft email</a> ';
    }
  }
  if (d.data.note)
    out += button(
      "Goods note · " + S.d[d.data.note].number,
      "doc:" + d.data.note,
    );
  if (d.data.order_lines)
    out +=
      "<p>Order #" +
      d.data.dispatch_order +
      " · " +
      esc(d.data.warehouse) +
      " · Invoice pending at movement date</p>" +
      table(
        ["SKU", "Item", "Batch / serial", "Quantity"],
        d.data.order_lines.map((l) => [
          "",
          esc(S.i[l.product].sku),
          esc(l.name),
          esc(l.lot),
          billedUnits(l),
        ]),
      );
  if (d.data.replaces)
    out +=
      "<p>Refinanced " +
      esc(S.d[d.data.replaces].number) +
      " · principal transferred without cash</p>";
  if (d.data.recast)
    out +=
      "<p>Revised schedule · " +
      d.data.recast.months +
      " months at " +
      d.data.recast.annual_rate / 100 +
      "%</p>";
  if (d.data.reason) out += "<p>" + esc(d.data.reason) + "</p>";
  if (d.data.policy_name)
    out += "<p>Tax rule · " + esc(d.data.policy_name) + "</p>";
  if (d.data.series) out += "<p>" + esc(d.data.series) + "</p>";
  if (d.data.landed)
    out += "<p>Additional inventory cost · NPR " + fmt(d.data.landed) + "</p>";
  if (
    d.data.lines &&
    !d.reversed &&
    ["sale", "pos", "purchase"].includes(d.kind) &&
    d.moves.length
  )
    out += button(
      d.kind === "purchase" ? "Goods receipt note" : "Delivery challan",
      "dispatch:" + d.id,
      "truck",
    );
  if (
    S.write &&
    d.kind === "journal" &&
    !d.data.schedule &&
    !d.data.branch &&
    !d.data.migration &&
    !d.data.source_id
  ) {
    out += button("Duplicate journal", "duplicate:" + d.id, "copy");
    if (!d.reversed)
      out += button("Save template", "saveTemplate:" + d.id, "bookmark");
  }
  if (
    canReview() &&
    !["quote", "payroll", "staff_advance"].includes(d.kind) &&
    !["payroll", "staff_advance"].includes(S.d[d.original]?.kind)
  )
    out += button("Review", "reviewDoc:" + d.id, "clipboard-check");
  return out;
}
function journalRows(entries) {
  if (
    entries.length < 2 ||
    entries.length > 100 ||
    entries.some(
      ([k, d, c]) =>
        !accounts().some(([code]) => k === code) ||
        [d, c].some((v) => v && !/^\d+(\.\d{1,2})?$/.test(v)),
    )
  )
    return toast(
      "Use 2–100 rows of ledger code, debit and credit, with plain NPR numbers.",
    );
  $("#lines").replaceChildren();
  for (const [account, debit, credit] of entries) {
    addLine();
    const l = $("#lines").lastElementChild;
    for (const [k, v] of Object.entries({ account, debit, credit }))
      l.querySelector("[name=" + k + "]").value = v || "";
  }
  calculate();
  checkpoints.capture();
}
function controlAction(key, arg) {
  if (key === "fiscalReview") {
    loadWorksheet(arg).catch((e) => toast(e.message));
    return true;
  }
  switch (key) {
    case "pinLedger":
      pinned = pinned.includes(account)
        ? pinned.filter((k) => k !== account)
        : [account, ...pinned].slice(0, 10);
      render();
      break;
    case "compact":
      document.body.classList.toggle("compact");
      checkpoints.savePlace();
      break;
    case "estimates":
      estimates();
      break;
    case "openWorksheet":
      openWorksheet().catch((e) => toast(e.message));
      break;
    case "branch_transfer":
    case "branch_repay":
    case "branch_reverse":
      branchForm(key, arg).catch((e) => toast(e.message));
      break;
    case "saveWorksheet":
      saveWorksheet();
      break;
    case "combine":
      compareBranches().catch((e) => toast(e.message));
      break;
    case "chequePrint": {
      const c = S.cheques.find((c) => c.id == arg),
        d = S.d[c.bill_id];
      show(
        "Cheque advice · " + esc(c.number),
        "<h2>" +
          esc(S.company.name) +
          "</h2><p>" +
          esc(S.a[c.bank_id].name) +
          " · " +
          c.due +
          "</p><p>" +
          esc(partyName(d)) +
          " · " +
          d.number +
          "</p><h2>NPR " +
          fmt(c.amount) +
          "</h2><p>" +
          esc(c.status) +
          "</p><footer>" +
          button("Print", "print", "printer") +
          "</footer>",
      );
      break;
    }
    case "dispatch": {
      const d = S.d[arg];
      show(
        (d.kind === "purchase" ? "Goods receipt note" : "Delivery challan") +
          " · " +
          d.number,
        "<h2>" +
          esc(d.data.issuer[0]) +
          "</h2><p>" +
          esc(partyName(d)) +
          " · " +
          d.day +
          " · " +
          esc(d.data.warehouse) +
          "</p>" +
          table(
            ["Item", "Batch / serial", "Base units"],
            d.data.lines
              .filter((l) => d.moves.some((m) => m.product === l.product))
              .map((l) => [
                "",
                esc(l.name),
                esc(l.lot),
                l.qty / 1000 + " " + esc(l.unit),
              ]),
          ) +
          "<p>Released by ____________________ &nbsp; Received by ____________________</p><footer>" +
          button("Print", "print", "printer") +
          "</footer>",
        true,
      );
      break;
    }
    case "pasteJournal": {
      const text = prompt(
        "Paste rows from a spreadsheet without headers. Use columns for ledger code, debit and credit.",
      );
      if (text)
        journalRows(
          text
            .split(/\r?\n/)
            .filter((l) => l.trim())
            .map((l) => l.split(/[\t,]/).map((s) => s.trim())),
        );
      break;
    }
    case "duplicate": {
      const d = S.d[arg];
      checkpoints.open("journal");
      modal.querySelector("[name=memo]").value = d.memo;
      for (const k of ["project", "second_project", "second_percent"])
        if (d.data[k])
          modal.querySelector("[name=" + k + "]").value = d.data[k];
      journalRows(
        d.entries.map((e) => [
          S.a[e.account].code,
          e.amount > 0 ? (e.amount / 100).toFixed(2) : "",
          e.amount < 0 ? (-e.amount / 100).toFixed(2) : "",
        ]),
      );
      break;
    }
    default:
      return false;
  }
  return true;
}
document.addEventListener("keydown", (e) => {
  if (
    !S.company ||
    !S.write ||
    modal.open ||
    !e.altKey ||
    e.ctrlKey ||
    e.metaKey
  )
    return;
  const kind = { j: "journal", s: "sale", p: "purchase", r: "receipt" }[
    e.key.toLowerCase()
  ];
  if (kind && !(kind === "purchase" && S.require_po)) {
    e.preventDefault();
    checkpoints.open(kind);
  }
});

const adjustmentMethods = {
  late: "Accrue overdue customer interest",
  provision: "Set doubtful debts allowance",
  fx_sale: "Revalue receivables",
  fx_purchase: "Revalue payables",
};
function closingRates(form) {
  return Object.fromEntries(
    [...form.querySelectorAll("[data-spot]")].map((el) => [
      el.dataset.spot,
      el.value,
    ]),
  );
}
function adjustmentDetail(p) {
  return (
    "<p>" +
    esc(adjustmentMethods[p.method]) +
    " · " +
    esc(p.day) +
    (p.method === "late" ? " from " + esc(p.start) : "") +
    (p.rate ? " · " + p.rate / 100 + "%" : "") +
    "</p>" +
    bookMetrics([
      ["Previous", p.previous],
      ["Target", p.target],
      ["Change", p.change],
    ]) +
    (p.change
      ? "<p>Debit " +
        esc(p.debit) +
        " · Credit " +
        esc(p.credit) +
        " · NPR " +
        fmt(Math.abs(p.change)) +
        "</p>"
      : "<p>Already at target.</p>") +
    table(
      ["Voucher", "Closing balance", "Due / rate", "Amount"],
      p.rows.map((r) => [
        "",
        esc(r.number),
        money(r.balance),
        r.currency ? esc(r.currency) + " × " + r.spot / 1e6 : r.due,
        money(r.value),
      ]),
    )
  );
}
function adjustmentForm() {
  const codes = [
    ...new Set(
      S.docs
        .filter((d) => ["purchase", "sale"].includes(d.kind))
        .map((d) => d.data.currency)
        .filter((c) => c && c !== "NPR"),
    ),
  ];
  const last = S.docs.find(
    (d) => !d.reversed && d.kind === "accrual" && d.data.method === "late",
  );
  financeDialog(
    "valuation",
    select(
      "method",
      "Adjustment",
      Object.entries(adjustmentMethods),
      "late",
      "",
    ) +
      todayField("day", "Through date") +
      input(
        "start",
        "First interest day",
        last ? shift(last.day, 1) : S.fy,
        "date",
      ) +
      input("rate", "Annual interest %", 0, "number", "max=100") +
      codes
        .map((c) =>
          input(
            "fx" + c,
            "Closing NPR per " + esc(c),
            "",
            "text",
            'data-spot="' + esc(c) + '" inputmode="decimal"',
            true,
          ),
        )
        .join("") +
      input("memo", "Reason", "", "text", "maxlength=250") +
      hidden("token", "") +
      '<p id="adjustNote" class="full"></p>' +
      button("Preview adjustment", "previewAdjustment", "calculator") +
      '<div class="full" id="adjustPreview"></div>',
    "Post adjustment",
    true,
  );
  const f = modal.querySelector("form"),
    submit = f.querySelector("button.primary"),
    error = f.querySelector(".error");
  let version = 0;
  const reset = () => {
    version++;
    submit.disabled = true;
    f.elements.token.value = "";
    $("#adjustPreview").replaceChildren();
    error.textContent = "";
    const method = f.elements.method.value,
      fx = method.startsWith("fx_");
    for (const input of [
      f.elements.start,
      f.elements.rate,
      ...f.querySelectorAll("[data-spot]"),
    ]) {
      const hide =
        input.name === "start"
          ? method !== "late"
          : input.name === "rate"
            ? fx
            : !fx;
      input.disabled = hide;
      input.closest("label").hidden = hide;
    }
    f.elements.rate.closest("label").firstChild.textContent =
      method === "late" ? "Annual interest %" : "Allowance %";
    $("#adjustNote").textContent =
      method === "late"
        ? "ACT/365 from the first chargeable day through the selected date. Partial settlements reduce the next day's balance."
        : fx
          ? "Enter closing rates for each open currency. Rerun after settlement to release the valuation balance."
          : "Percentage of overdue receivables. Enter zero to release the allowance.";
  };
  reset();
  f.addEventListener("input", reset);
  f.querySelector("[data-go=previewAdjustment]").onclick = async (e) => {
    e.stopPropagation();
    const rev = ++version;
    try {
      const plan = await api({
        ...Object.fromEntries(new FormData(f)),
        action: "valuation_preview",
        rates: closingRates(f),
      });
      if (!f.isConnected || version !== rev) return;
      $("#adjustPreview").innerHTML = adjustmentDetail(plan);
      f.elements.token.value = plan.token;
      submit.disabled = !plan.change;
    } catch (err) {
      if (version === rev) error.textContent = err.message;
    }
  };
}

function requestDesk() {
  const d = S.requestDesk;
  $("#app").innerHTML =
    '<section class="portal">' +
    heading(
      "Purchase requests",
      esc(d.name) + " · " + esc(d.department),
      (d.ledger ? button("Department ledger", "deskView:ledger") : "") +
        ctl("request_goods") +
        button("Sign out", "logout"),
    ) +
    S.companies
      .filter((c) => c.id !== d.cid)
      .map((c) => button(esc(c.name), "switch:" + c.id))
      .join("") +
    '<article class="sheet">' +
    table(
      ["No.", "Item", "Quantity", "Reason", "Status", "Decision"],
      d.requests.map((r) => [
        "",
        r.id,
        esc(r.details.name),
        r.details.qty / 1000,
        esc(r.details.memo),
        badge(r.status),
        esc(r.decision),
      ]),
    ) +
    "</article></section>";
  icons();
}

function branchRegister() {
  const rows = S.docs.filter((d) => d.kind === "journal" && d.data.branch);
  const repaid = new Set(
    rows.filter((d) => !d.reversed).map((d) => d.data.branch.root),
  );
  return (
    '<div class="bar"><h3>Interbranch bank advances</h3>' +
    button("New advance", "branch_transfer", "arrow-right-left") +
    "</div>" +
    table(
      ["Date", "Voucher", "Branch", "Reference", "Flow", "NPR", "Status"],
      rows.map((d) => {
        const b = d.data.branch,
          paid = !b.root && repaid.has(b.pair);
        const peer = S.companies.find((x) => x.id === b.peer);
        return [
          "",
          d.day,
          button(esc(d.number), "doc:" + d.id, "", "link"),
          esc(peer?.name || "Restricted"),
          esc(b.reference),
          (b.root ? "Repayment" : "Advance") +
            ((b.code === "BRREC") !== !!b.root ? " sent" : " received"),
          money(d.total),
          d.reversed
            ? badge("Reversed", "muted")
            : paid
              ? badge("Repaid")
              : !peer
                ? ""
                : (b.root
                    ? ""
                    : button("Repay in full", "branch_repay:" + d.id)) +
                  button("Reverse pair", "branch_reverse:" + d.id),
        ];
      }),
    )
  );
}
async function branchForm(action, id) {
  const doc = S.d[id],
    ref = doc?.data.branch,
    reverse = action === "branch_reverse";
  const { banks } = await api({ action: "branch_banks" });
  if (page !== "controls" || tab !== "Branches") return;
  const remote = banks.filter(
    (r) => r.company_id !== S.company.id && (!ref || r.company_id === ref.peer),
  );
  const local = banks.filter((r) => r.company_id === S.company.id);
  if (!remote.length || !local.length)
    return toast(
      "Owner access and a bank ledger are required in both branches.",
    );
  if (
    !reverse &&
    (local[0].company__review_journals ||
      remote.every((r) => r.company__review_journals))
  )
    return toast("Paired posting is unavailable under journal review.");
  const choices = remote.filter((r) => !r.company__review_journals);
  const peer = ref?.peer || choices[0]?.company_id;
  const options = (rows) => rows.map((r) => [r.code, r.code + " · " + r.name]);
  const outgoing = !doc || ref.code === "BRPAY";
  const peerBank = (cid) =>
    select(
      "peer_bank",
      outgoing ? "Receiving bank" : "Paying bank",
      options(choices.filter((r) => r.company_id == cid)),
    );
  const terms = ref
    ? hidden("original", doc.id) +
      hidden("peer", peer) +
      '<p class="full">' +
      esc(remote[0].company__name) +
      " · " +
      esc(ref.reference) +
      " · NPR " +
      fmt(doc.total) +
      "</p>"
    : select(
        "peer",
        "Receiving company",
        [...new Map(choices.map((r) => [r.company_id, r.company__name]))],
        peer,
        "",
      ) + input("amount", "Advance (NPR)", "", "number");
  financialForm(
    reverse
      ? "Reverse both journals"
      : ref
        ? "Repay entire advance"
        : "Transfer bank funds",
    action,
    terms +
      (reverse
        ? ""
        : select(
            "bank",
            outgoing ? "Paying bank" : "Receiving bank",
            options(local),
          ) +
          '<div id="peerBank">' +
          peerBank(peer) +
          "</div>") +
      todayField() +
      input("reference", "New bank reference", "", "text", "maxlength=60") +
      input("memo", "Reason", "", "text", "maxlength=150") +
      '<p class="full">Posts to both companies. Record the bank movement separately with your bank.</p>',
    reverse ? "Reverse both" : "Post both journals",
  );
  if (!ref)
    modal.querySelector("[name=peer]").onchange = (e) =>
      ($("#peerBank").innerHTML = peerBank(e.target.value));
}
