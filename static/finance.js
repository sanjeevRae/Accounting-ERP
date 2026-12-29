"use strict";
function openingCsv() {
  const offset = glBalance("3300");
  show(
    "Load opening journal",
    `<p>Paste balance sheet lines with the header below. Use plain NPR amounts. Record inventory and open invoices separately. Review the journal on the next screen.</p>
 <p>Account 3300 needs ${!offset ? "no entry" : (offset > 0 ? "a credit" : "a debit") + " of NPR " + fmt(Math.abs(offset))}.</p>
 <label>Posting date<input type="date" id="openingDay" value="${S.today}" max="${S.today}"></label>
 <label>CSV or spreadsheet rows<textarea id="openingText" rows="8" placeholder="code,debit,credit&#10;1010,25000,&#10;3000,,25000"></textarea></label>
 <div class="error" role="alert"></div><footer>${button("Cancel", "close")}${button("Review journal", "loadOpening", "arrow-right", "primary")}</footer>`,
    true,
  );
}
function loadOpening() {
  const day = $("#openingDay").value,
    error = modal.querySelector(".error");
  const records = $("#openingText")
    .value.trim()
    .split(/\r?\n/)
    .map((s) => s.split(/[,\t]/).map((x) => x.trim()));
  if (!day || day > S.today || (S.company.lock && day <= S.company.lock)) {
    error.textContent = "Select an open posting date.";
    return;
  }
  if (
    records.shift().join(",") !== "code,debit,credit" ||
    records.length < 2 ||
    records.length > 100
  ) {
    error.textContent = "Use the header code,debit,credit and 2–100 rows.";
    return;
  }
  const seen = new Set(),
    paisa = (v) => BigInt(Math.round(Number(v) * 100));
  let net = 0n,
    offset = BigInt(glBalance("3300"));
  for (const [i, row] of records.entries()) {
    const [code, dr, cr] = row;
    const a = S.accounts.find((a) => a.code === code);
    if (
      !a ||
      seen.has(code) ||
      controls.includes(code) ||
      code.startsWith("LN") ||
      !["Asset", "Liability", "Equity"].includes(a.kind)
    ) {
      error.textContent =
        "Line " +
        (i + 2) +
        " needs a unique, non-control balance sheet account.";
      return;
    }
    if (
      row.length !== 3 ||
      ![dr, cr].every((v) => !v || /^\d{1,12}(\.\d{1,2})?$/.test(v)) ||
      Boolean(paisa(dr)) === Boolean(paisa(cr))
    ) {
      error.textContent = "Check debit and credit on line " + (i + 2) + ".";
      return;
    }
    seen.add(code);
    const value = paisa(dr) - paisa(cr);
    net += value;
    if (code === "3300") offset += value;
  }
  if (net || offset) {
    error.textContent = net
      ? "Debits and credits must match."
      : "Include the balancing amount for account 3300.";
    return;
  }
  checkpoints.open("journal");
  $("#lines").replaceChildren();
  for (const [code, dr, cr] of records) {
    addLine();
    const row = $("#lines").lastElementChild;
    row.querySelector("[name=account]").value = code;
    row.querySelector("[name=debit]").value = dr;
    row.querySelector("[name=credit]").value = cr;
  }
  modal.querySelector("[name=day]").value = day;
  modal.querySelector("[name=memo]").value = "Opening balances · " + day;
  calculate();
  checkpoints.capture();
}

function reconciliationReport(rows) {
  const valid = S.docs.filter(
    (d) => d.day <= rangeTo && !(S.d[d.reversed]?.day <= rangeTo),
  );
  const applied = new Map();
  for (const d of valid)
    for (const a of d.allocations)
      applied.set(a.invoice, (applied.get(a.invoice) || 0) + a.amount);
  const open = (kind, party) =>
    sum(
      valid.filter(
        (d) => d.kind === kind && (!party || S.p[d.party]?.kind === party),
      ),
      (d) => d.total - (applied.get(d.id) || 0),
    );
  const targets = [
    ["1100", open("sale")],
    ["2000", -open("purchase")],
    ["1400", open("advance", "supplier")],
    ["2400", -open("advance", "customer")],
    [
      "1200",
      sum(
        S.docs.filter((d) => d.day <= rangeTo),
        (d) => sum(d.moves, (m) => m.value),
      ),
    ],
    ["3300", 0],
  ];
  const bank = rows.filter((e) => S.a[e.account].book === "bank");
  const uncleared = bank.filter((e) => !e.cleared || e.cleared > rangeTo);
  const total = sum(bank, (e) => e.amount),
    pending = sum(uncleared, (e) => e.amount);
  return (
    table(
      ["Account", "Ledger (Dr +)", "Expected (Dr +)", "Difference", "Status"],
      targets.map(([code, value]) => {
        const actual = sum(
          rows.filter((e) => e.code === code),
          (e) => e.amount,
        );
        return [
          "ledger:" + code,
          accountName(code),
          money(actual),
          money(value),
          money(actual - value),
          actual === value ? badge("Balanced") : badge("Review", "red"),
        ];
      }),
    ) +
    `<div class="bar"><b>Bank reconciliation</b> Book ${fmt(total)} · Uncleared ${fmt(pending)} · Cleared ${fmt(total - pending)}</div>` +
    table(
      ["Outstanding since", "Voucher", "Description", "Amount"],
      uncleared.map((e) => [
        "doc:" + e.doc.id,
        e.doc.day,
        e.doc.number,
        esc(partyName(e.doc)),
        money(e.amount),
      ]),
    )
  );
}
function payRows() {
  return $$("#salaryList tr[data-employee]")
    .filter((r) => r.querySelector("input").checked)
    .map((r) => ({
      employee: r.dataset.employee,
      pay_version: S.staff.find((e) => e.id == r.dataset.employee).revisions
        .length,
      amount: r.querySelector(".gross").value,
      tds: r.querySelector(".tds").value,
    }));
}
function salaryTotal() {
  const selected = payRows();
  const total = sum(selected, (r) => {
    const gross = Math.round(r.amount * 100);
    return (
      gross -
      Math.round(r.tds * 100) -
      sum(["SSF", "PF", "CIT"], (fund) =>
        Number(
          (contributionBasis(
            fund,
            $("form [name=day]").value,
            BigInt(Number.isSafeInteger(gross) ? gross : 0),
          ) *
            BigInt(
              Math.round(
                (Number($("[name=" + fund + "_employee]").value) || 0) * 100,
              ),
            ) +
            5000n) /
            10000n,
        ),
      )
    );
  });
  $("#payTotal").textContent =
    selected.length + " selected · Net payment NPR " + fmt(total);
}
function salaryList() {
  const paid = new Set(
    S.docs
      .filter(
        (d) =>
          d.kind === "payroll" &&
          !d.reversed &&
          (d.data.calendar || "AD") === $("[name=calendar]").value &&
          d.data.period === $("[name=period]").value,
      )
      .map((d) => d.data.employee),
  );
  const rows = S.staff.filter((e) => !paid.has(e.id));
  $("#salaryList").innerHTML = rows.length
    ? `<div class="scroll"><table><thead><tr><th>Include</th><th>Unpaid employees</th><th>Gross (NPR)</th><th>TDS (NPR)</th></tr></thead><tbody>${rows.map((e) => `<tr data-employee="${e.id}"><td><input type="checkbox" aria-label="Include ${esc(e.name)}"></td><td>${esc(e.name)} · ${esc(e.code)}</td><td><input class="gross" type="number" min="0.01" step="0.01" aria-label="Gross salary" value="${salaryAt(e, $("#salaryList").closest("form")) / 100}"></td><td><input class="tds" type="number" aria-label="Withholding" min="0" step="0.01" value="0"></td></tr>`).join("")}</tbody></table></div>`
    : "<p>No outstanding salaries for this month.</p>";
  salaryTotal();
}
document.addEventListener("input", (e) => {
  if (e.target.form?.dataset.type !== "pay_run") return;
  if (e.target.name === "period") salaryList();
  else salaryTotal();
});
const financeTitles = {
  save_template: "Save journal template",
  archive_template: "Archive journal template",
  loan: "Receive term loan",
  loan_payment: "Record loan installment",
  writeoff: "Write off outstanding balance",
  pay_run: "Run monthly payroll",
  funds: "Funds transfer",
  tax_payment: "Record tax settlement",
  journal_policy: "Review policy",
  attendance: "Record attendance",
  ledger_group: "Change ledger group",
  journal_review: "Review journal",
  schedule: "New monthly schedule",
  installment: "Post installment",
  stop_schedule: "Stop schedule",
  credit_limit: "Customer credit limit",
};
Object.assign(kinds, {
  loan: "Term loan",
  loan_payment: "Loan installment",
  writeoff: "Balance write-off",
  funds: "Funds transfer",
  year_end: "Fiscal close",
  tax_payment: "Tax settlement",
});
Object.assign(glyphs, {
  loan: "landmark",
  loan_payment: "calendar-check",
  writeoff: "file-minus",
  funds: "arrow-left-right",
  year_end: "lock",
  tax_payment: "receipt",
});
const glBalance = (code) => S.balances.get(code) || 0;
const accountName = (code) =>
  esc(S.accounts.find((a) => a.code === code)?.name);
const customerLimit = (p) =>
  p.credit_limit == null ? "Unlimited" : money(p.credit_limit);

function financeView() {
  const tabs = [
    "Treasury",
    "Loans",
    "Journals",
    "Schedules",
    "Credit limits",
    "Opening balances",
    "Closing",
  ];
  if (!tabs.includes(tab)) tab = tabs[0];
  const owner = ownerOnly();
  const due = S.schedules.filter(
    (s) => !s.stopped && s.due && s.due <= S.today,
  );
  const pending = S.reviews.filter((j) => j.status === "Pending");
  const tile = (title, value, desc, dest, i) =>
    `<button type="button" data-go="${dest}" class="financeTile"><span>${icon(i)}${title}</span><strong>${value}</strong><small>${desc}</small></button>`;
  const cards = `<section class="financeTiles">
  ${tile("Available funds", fmt(sum(S.entries, (e) => (S.a[e.account].book ? e.amount : 0))), "Cash and bank · NPR", "banking", "wallet")}
  ${tile("Loan balance", fmt(-glBalance("2300") + termPrincipal()), "Principal · NPR", "tab:Loans", "landmark")}
  ${tile("Due schedules", due.length, "Awaiting posting", "tab:Schedules", "calendar-days")}
  ${tile("Book lock", S.company.lock ? pretty(S.company.lock) : "Open", S.company.lock ? "Locked through this date" : "No periods locked", "tab:Closing", "lock")}
  </section>`;
  let body = "",
    actions = "",
    intro = "";
  if (tab === "Treasury") {
    intro =
      "Record cash deposits, withdrawals, capital, loan activity and local tax payments.";
    actions =
      actionBtn("Tax settlement", "tax_payment") +
      create("funds", "Transfer funds");
    const liquid = S.entries.filter((e) => S.a[e.account].book);
    body =
      '<div class="treasury">' +
      table(
        ["Date", "Voucher", "Description", "Account", "Net change (NPR)"],
        liquid
          .slice(0, 40)
          .map((e) => [
            "doc:" + e.doc.id,
            pretty(e.doc.day),
            e.doc.number,
            esc(partyName(e.doc)),
            accountName(e.code),
            money(e.amount),
          ]),
      ) +
      '</div><div class="bar">Latest 40 cash and bank entries · ' +
      button("Full register", "banking", "", "link") +
      "</div>";
  } else if (tab === "Loans") {
    intro =
      "Fixed-rate monthly loans · Open a loan to review installments or record payment.";
    actions = create("loan", "Receive term loan");
    body = loanRegister();
  } else if (tab === "Journals") {
    intro = S.reviewJournals
      ? "A second user must approve each manual journal."
      : "Manual journals post immediately. Owners can require independent review.";
    actions =
      (owner ? button("Review policy", "new:journal_policy", "settings") : "") +
      create("journal", "New journal");
    body = S.write
      ? table(
          [
            "Date",
            "Prepared by",
            "Description",
            "Amount",
            "Decision",
            "Reviewer",
            "",
          ],
          S.reviews.map((j) => [
            "",
            j.day,
            esc(j.author__username),
            esc(j.payload.memo),
            money(j.total),
            badge(
              j.status,
              j.status === "Pending"
                ? "amber"
                : j.status === "Rejected"
                  ? "red"
                  : "",
            ),
            esc(
              [j.first_approver__username, j.reviewer__username]
                .filter(Boolean)
                .join(" / ") || (j.two_stage ? "Two required" : "N/A"),
            ),
            j.voucher_id
              ? button("Voucher", "doc:" + j.voucher_id, "", "link")
              : writeBtn(
                  j.status === "Pending" &&
                    j.author__username !== S.username &&
                    j.first_approver__username !== S.username &&
                    !S.access.denied?.includes("journal_review")
                    ? "Review"
                    : "View",
                  "journal_review:" + j.id,
                ),
          ]),
        )
      : "";
    body +=
      `<div class="bar"><b>Posted journals</b></div>` +
      documents(S.docs.filter((d) => d.kind === "journal"));
  } else if (tab === "Schedules") {
    intro =
      "Spread prepaid costs or deferred revenue over months. Owners can post manually or enable the daily job.";
    actions = owner ? create("schedule", "New schedule") : "";
    body = table(
      [
        "Description",
        "Debit → Credit",
        "Posted",
        "Unposted",
        "Next date",
        "Next amount",
        "",
      ],
      S.schedules.map((s) => [
        "",
        esc(s.memo) +
          (s.automatic && !s.stopped && s.due ? badge("Auto", "blue") : ""),
        s.debit + " → " + s.credit,
        s.posted + " / " + s.months,
        money(s.remaining),
        s.stopped
          ? badge("Stopped", "muted")
          : !s.due
            ? badge("Complete")
            : badge(s.due, s.due <= S.today ? "amber" : "blue"),
        !s.stopped && s.due ? money(s.amount) : "N/A",
        owner && !s.stopped && s.due
          ? (s.due <= S.today ? writeBtn("Post", "installment:" + s.id) : "") +
            writeBtn("Stop", "stop_schedule:" + s.id)
          : "",
      ]),
    );
    body +=
      `<div class="bar"><b>Installment history</b></div>` +
      documents(S.docs.filter((d) => d.data.schedule));
  } else if (tab === "Credit limits") {
    intro =
      "Limits apply to new credit invoices including VAT. A zero limit stops credit sales.";
    actions = create("party", "Add customer");
    body = table(
      ["Customer", "Outstanding", "Credit limit", "Available", "Statement", ""],
      S.parties
        .filter((p) => p.kind === "customer")
        .map((p) => {
          const balance = openBalance(p);
          return [
            "",
            esc(p.name),
            money(balance),
            customerLimit(p),
            p.credit_limit == null ? "N/A" : money(p.credit_limit - balance),
            button("Statement", "statementFor:" + p.id, "", "link"),
            owner ? writeBtn("Edit limit", "credit_limit:" + p.id) : "",
          ];
        }),
    );
    if (owner) {
      const overrides = S.docs.filter(
        (d) => d.kind === "sale" && d.data.credit_override,
      );
      if (overrides.length)
        body +=
          '<div class="bar"><b>One-time credit exceptions</b></div>' +
          table(
            [
              "Date",
              "Invoice",
              "Customer",
              "Owner",
              "Limit",
              "Above limit",
              "Reason",
              "Status",
            ],
            overrides.map((d) => [
              "doc:" + d.id,
              d.day,
              d.number,
              esc(partyName(d)),
              esc(d.author),
              money(d.data.credit_override.limit),
              money(d.data.credit_override.excess),
              esc(d.data.credit_override.reason),
              status(d),
            ]),
          );
    }
  } else if (tab === "Opening balances") {
    intro =
      "Import an opening trial balance and its supporting files together, or enter individual balances manually.";
    actions = owner
      ? button("Invoice or bill", "new:opening") +
        button("Stock", "new:count:opening") +
        button("Load opening journal", "openingCsv", "upload")
      : "";
    if (S.write && !S.demo)
      actions += button(
        owner ? "Import data" : "Review import",
        "migrate",
        "file-input",
        "primary",
      );
    if (S.write && !S.demo)
      actions += button("Migration center", "historyImport", "folder-open");
    const codes = [
      "1000",
      "1010",
      "1100",
      "1200",
      "2000",
      "3000",
      "3100",
      "3300",
    ];
    body =
      (S.imports?.length
        ? '<div class="bar">Recent imports · latest 20</div>' +
          table(
            ["Source", "Cutover", "Rows", "Vouchers", "Review", "Receipt"],
            S.imports.map((r) => [
              "",
              esc(r.source),
              esc(r.day),
              sum(Object.values(r.counts)),
              r.vouchers,
              esc(r.reviewer || "Owner"),
              r.vouchers
                ? button(
                    esc(r.digest.slice(0, 12)) + " · Compare",
                    "openingReport:" + r.digest,
                    "",
                    "link",
                  )
                : esc(r.digest.slice(0, 12)),
            ]),
          )
        : "") +
      `<div class="bar">Current ledger balances · NPR · ${glBalance("3300") ? badge("Offset needs review", "amber") : badge("Offset cleared")}</div>` +
      table(
        ["Code", "Account", "Debit", "Credit"],
        codes.map((code) => [
          "ledger:" + code,
          code,
          accountName(code),
          ...drcr(glBalance(code)),
        ]),
      ) +
      '<div class="bar">Opening entries and offsets</div>' +
      documents(
        S.docs.filter(
          (d) =>
            d.data.opening ||
            d.entries.some((e) => S.a[e.account].code === "3300") ||
            d.memo.startsWith("Opening balances"),
        ),
      );
  } else {
    intro =
      "Resolve open items and verify reports. A fiscal close transfers unclosed earnings to equity and locks the period permanently.";
    actions =
      button("Snapshots", "closings", "history") +
      (owner
        ? button("Lock period", "new:lock") +
          button("Review fiscal close", "fiscal", "lock", "primary")
        : "");
    const checks = [
      ["Opening balance offset", fmt(glBalance("3300")), "ledger:3300"],
      [
        "Unmatched bank lines",
        S.statements.filter((l) => !l.entry_id && !l.match_group).length,
        "opsTab:Bank matches",
      ],
      [
        "Open registers",
        S.shifts.filter((s) => !s.ended).length,
        "opsTab:Registers",
      ],
      [
        "Pending journals",
        S.write ? pending.length : "Restricted",
        "tab:Journals",
      ],
      ["Due installments", due.length, "tab:Schedules"],
      ["Input VAT", fmt(glBalance("1300")), "ledger:1300"],
      ["Output VAT", fmt(-glBalance("2100")), "ledger:2100"],
      ["TDS payable", fmt(-glBalance("2200")), "ledger:2200"],
      ["Retained earnings", fmt(-glBalance("3100")), "ledger:3100"],
    ];
    body = table(
      ["Review area", "Today · count or NPR", ""],
      checks.map(([label, value, dest]) => [
        dest,
        label,
        value,
        icon("chevron-right"),
      ]),
    );
    body += documents(S.docs.filter((d) => d.kind === "year_end"));
  }
  return (
    heading(
      "Finance desk",
      esc(S.company.name) + " · " + pretty(S.today),
      button("Reports", "reports", "chart-column") +
        button("Refresh", "refreshFinance", "refresh-cw"),
    ) +
    cards +
    `<article class="sheet"><div class="tools"><div class="tabs">${tabs.map((t) => button(t + (t === "Journals" && pending.length ? " (" + pending.length + ")" : ""), "tab:" + t, "", tab === t ? "selected" : "")).join("")}</div>${button("CSV", "csv", "download", "bare")}</div><div class="bar financeIntro"><span>${intro}</span><div class="actions">${actions}</div></div>${body}</article>`
  );
}

function financeDialog(kind, body, submit, wide = false) {
  show(
    financeTitles[kind] || controlForms[kind] || "Fiscal year close",
    `<form data-type="${kind}"><div class="fields">${body}</div><div class="error" role="alert"></div><footer>${button("Cancel", "close")}<button class="primary">${submit}</button></footer></form>`,
    wide,
  );
}
function financeForm(kind, id) {
  if (kind === "funds" && id === "drawer") return drawerForm();
  if (kind === "attendance") {
    const a = S.attendance.find((r) => r.id == id);
    return financeDialog(
      kind,
      select(
        "employee",
        "Employee",
        S.staff.map((e) => [e.id, e.name]),
        a?.employee_id,
      ) +
        input(
          "day",
          "Attendance date",
          a?.day || S.today,
          "date",
          'max="' + S.today + '"',
        ) +
        select(
          "status",
          "Status",
          ["Present", "Paid leave", "Unpaid leave", "Absent"].map((s) => [
            s,
            s,
          ]),
          a?.status || "Present",
          "",
        ) +
        input(
          "overtime",
          "Overtime (minutes)",
          a?.overtime || 0,
          "number",
          "max=1440",
        ) +
        "<p>Saving replaces the selected employee’s record for that day until payroll is posted.</p>",
      "Save attendance",
    );
  }
  if (kind === "loan") {
    if (id && (S.d[id]?.kind !== "loan" || S.d[id].reversed))
      throw new Error("The original loan is no longer available.");
    return loanForm(id ? S.d[id] : null);
  }
  if (kind === "writeoff") {
    const bill = S.d[id],
      customer = bill.kind === "sale";
    financeDialog(
      kind,
      hidden("invoice", id) +
        `<p class="full">${bill.number} · Open NPR ${fmt(bill.balance)}. This reduces the balance without changing VAT, stock or cash. Use a return note for returned items.</p>` +
        todayField() +
        input(
          "amount",
          "Amount (NPR)",
          bill.balance / 100,
          "number",
          "max=" + bill.balance / 100,
        ) +
        select(
          "account",
          customer ? "Expense account" : "Income account",
          accounts(customer ? "Expense" : "Income"),
        ) +
        memoField(false),
      "Post write-off",
    );
    return;
  }
  if (kind === "pay_run") {
    const fields =
      salaryMonthFields() +
      todayField() +
      cashField() +
      contributionFields(true) +
      '<p>Enter gross salary and manually verified withholding. Each selected employee receives a separate voucher.</p><div class="full" id="salaryList"></div><div class="full" id="payTotal"></div>';
    financeDialog(kind, fields, "Post selected payments", true);
    salaryList();
    return;
  }
  let body = "",
    submit = "Save";
  const note = (text) => `<p class="full">${text}</p>`;
  if (kind === "journal_policy") {
    body =
      select(
        "review",
        "Approve manual journals",
        yn,
        S.reviewJournals ? "yes" : "no",
        "",
      ) +
      input(
        "second_review",
        "Two reviewers from NPR (0 disables)",
        (S.preferences.second_review || 0) / 100,
        "number",
      ) +
      select(
        "resolve_before_close",
        "Resolve issues before closing",
        yn,
        S.preferences.resolve_before_close ? "yes" : "no",
        "",
      );
  } else if (kind === "journal_review") {
    const j = S.reviews.find((x) => x.id == id);
    const summary =
      note(
        esc(j.payload.memo) + " · " + j.day + " · " + esc(j.author__username),
      ) +
      (j.payload.second_project
        ? note(
            "Second project · " +
              esc(
                S.projects.find((p) => p.id === j.payload.second_project)?.name,
              ) +
              " · " +
              esc(j.payload.second_percent) +
              "%",
          )
        : "") +
      (j.payload.project
        ? note(
            "Project · " +
              esc(S.projects.find((p) => p.id === j.payload.project)?.name),
          )
        : "") +
      `<div class="full">${table(
        ["Account", "Debit", "Credit"],
        j.payload.lines.map((l) => [
          "",
          l.account + " · " + accountName(l.account),
          money(Math.round(l.debit * 100)),
          money(Math.round(l.credit * 100)),
        ]),
      )}</div>`;
    if (
      j.status !== "Pending" ||
      j.author__username === S.username ||
      j.first_approver__username === S.username ||
      S.access.denied?.includes("journal_review")
    )
      return show(
        "Journal #" + id,
        summary + note(esc(j.reason || j.status)),
        true,
      );
    body =
      hidden("id", id) +
      summary +
      select("decision", "Decision", [
        [
          "Approved",
          j.two_stage && !j.first_approver__username
            ? "First approval"
            : "Approve and post",
        ],
        ["Rejected", "Reject"],
      ]) +
      input("reason", "Reason if rejected", "", "text", "maxlength=250", true);
    submit = "Confirm decision";
  } else if (kind === "credit_limit") {
    const p = S.p[id];
    body =
      hidden("party", id) +
      hidden("revision", p.revision) +
      note(esc(p.name) + " · Outstanding NPR " + fmt(openBalance(p))) +
      input(
        "limit",
        "Limit in NPR (blank for unlimited)",
        p.credit_limit == null ? "" : p.credit_limit / 100,
        "number",
        "",
        true,
      );
  } else if (kind === "schedule") {
    body =
      note(
        "Enter the full amount across all months. For prepaid rent, debit Rent and credit your prepaid asset account. For deferred sales, debit your deferral liability and credit income. Record the original payment separately.",
      ) +
      select(
        "method",
        "Schedule type",
        [
          "General",
          "Prepaid expense",
          "Deferred income",
          "Accrued expense",
          "Accrued income",
        ].map((x) => [x, x]),
        "General",
        "",
      ) +
      select("automatic", "Post automatically when due", yn, "no", "") +
      input("start", "First posting date", S.today, "date") +
      input("months", "Monthly installments", 12, "number", "max=120") +
      select("debit", "Debit", accounts()) +
      select("credit", "Credit", accounts()) +
      amountField("total", "Total for entire schedule (NPR)") +
      input("memo", "Description", "", "text", "maxlength=250");
    submit = "Create schedule";
  } else if (["installment", "stop_schedule"].includes(kind)) {
    const s = S.schedules.find((s) => s.id == id);
    body =
      hidden("id", s.id) +
      hidden("due", s.due) +
      note(esc(s.memo) + " · " + s.due + " · NPR " + fmt(s.amount)) +
      note(
        "Debit " + accountName(s.debit) + " · Credit " + accountName(s.credit),
      );
    if (kind === "stop_schedule")
      body +=
        note(
          "Permanently stop future installments. Existing postings remain in the ledger.",
        ) + input("reason", "Reason");
    submit = financeTitles[kind];
  } else if (kind === "funds") {
    body =
      select(
        "purpose",
        "Transaction",
        [
          ["Deposit", "Deposit cash into bank"],
          ["Withdrawal", "Withdraw bank funds to cash"],
          ["Transfer", "Transfer between accounts"],
          ["Borrow", "Receive pooled loan (2300)"],
          ["Repay", "Repay pooled loan (2300)"],
          ["Capital", "Owner investment"],
          ["Drawings", "Owner withdrawal"],
        ],
        "Deposit",
        "",
      ) +
      todayField() +
      amountField("amount", "Amount / principal (NPR)") +
      cashField() +
      cashField("destination", "To account") +
      amountField("interest", "Additional loan interest (NPR)") +
      select(
        "account",
        "Interest expense account",
        accounts("Expense"),
        "5900",
      ) +
      memoField(false);
    submit = "Post transfer";
  } else if (kind === "tax_payment") {
    body =
      note(
        "Today · Input VAT " +
          fmt(glBalance("1300")) +
          " · Output VAT " +
          fmt(-glBalance("2100")) +
          " · TDS payable " +
          fmt(-glBalance("2200")) +
          ". This entry only records a settlement in your books.",
      ) +
      select(
        "purpose",
        "Tax",
        [
          ["VAT", "VAT"],
          ["TDS", "TDS payable"],
          ["TDS recovery", "TDS receivable recovered"],
        ],
        "VAT",
        "",
      ) +
      todayField() +
      cashField() +
      input("offset", "Input VAT applied (NPR)", 0, "number") +
      amountField("amount", "Payment excluding offset (NPR)") +
      memoField(false);
    submit = "Record settlement";
  }
  financeDialog(
    kind,
    body,
    submit,
    ["journal_review", "schedule", "funds"].includes(kind),
  );
  financeFields();
}
function financeFields() {
  const f = modal.querySelector("form");
  if (!f || !["funds", "tax_payment"].includes(f.dataset.type)) return;
  const purpose = f.elements.purpose.value;
  for (const name of ["interest", "account", "cash", "offset", "destination"]) {
    const field = f.elements[name];
    if (!field) continue;
    const hide =
      name === "destination"
        ? purpose !== "Transfer"
        : name === "cash"
          ? ["Deposit", "Withdrawal"].includes(purpose)
          : name === "offset"
            ? purpose !== "VAT"
            : purpose !== "Repay";
    field.disabled = hide;
    field.closest("label").classList.toggle("financeHidden", hide);
  }
}
document.addEventListener("change", (e) => {
  if (e.target.name === "purpose") financeFields();
});
async function previewFiscalClose() {
  try {
    const p = await api({ action: "closing_preview" });
    const body =
      hidden("token_id", p.token) +
      `<p class="full">Review all unclosed results through <b>${p.day}</b>. Net earnings NPR ${fmt(p.net)}. This permanently locks the books through that date, including any prior unclosed years.</p><div class="full">${table(
        ["Proposed transfer", "Debit", "Credit"],
        p.rows.map(([code, name, v]) => [
          "",
          code + " · " + esc(name),
          ...drcr(v),
        ]),
      )}</div>` +
      input("confirm", "Enter " + p.day + " to confirm");
    financeDialog("fiscal_close", body, "Post and lock permanently", true);
  } catch (err) {
    show("Fiscal year close", "<p>" + esc(err.message) + "</p>");
  }
}

function cashFlowReport(rows) {
  const groups = new Map(
    [
      "Operating",
      "Investing",
      "Financing",
      "Imported balances",
      "Unclassified journals",
    ].map((name) => [name, [0, 0]]),
  );
  const moves = new Map(),
    review = [];
  let opening = 0,
    closing = 0;
  for (const e of rows) {
    if (!S.a[e.account].book) continue;
    closing += e.amount;
    if (e.doc.day < rangeFrom) opening += e.amount;
    else moves.set(e.doc, (moves.get(e.doc) || 0) + e.amount);
  }
  const add = (name, value) => {
    groups.get(name)[value > 0 ? 0 : 1] += value;
  };
  for (const [doc, amount] of moves) {
    if (!amount) continue;
    const original = S.d[doc.original] || doc;
    if (original.data.migration) add("Imported balances", amount);
    else if (original.kind === "journal") {
      add("Unclassified journals", amount);
      review.push([
        "doc:" + doc.id,
        doc.day,
        doc.number,
        esc(doc.memo),
        money(amount),
      ]);
    } else if (["asset", "disposal"].includes(original.kind))
      add("Investing", amount);
    else if (["funds", "loan", "loan_payment"].includes(original.kind)) {
      const interest = (original.data.interest || 0) * (doc.original ? 1 : -1);
      add("Financing", amount - interest);
      add("Operating", interest);
    } else add("Operating", amount);
  }
  const totals = [...groups.values()];
  const inflows = sum(totals, (v) => v[0]),
    outflows = sum(totals, (v) => v[1]);
  const net = inflows + outflows;
  return (
    bookMetrics([
      ["Opening balance", opening],
      ["Net movement", net],
      ["Closing balance", closing],
      ["Difference", closing - opening - net],
    ]) +
    table(
      ["Activity", "Inflows", "Outflows", "Net (NPR)"],
      [
        ...[...groups].map(([name, [a, b]]) => [
          "",
          name,
          money(a),
          money(b),
          money(a + b),
        ]),
        ["", "Total movement", money(inflows), money(outflows), money(net)],
      ],
    ) +
    '<p class="bar">Transfers between cash and bank accounts net to zero. Loan interest is operating. Review manual journals separately.</p>' +
    (review.length
      ? table(["Date", "Voucher", "Journal to review", "Cash effect"], review)
      : "")
  );
}

function forecastReport(rows) {
  let balance = sum(rows, (e) => (S.a[e.account].book ? e.amount : 0));
  const opening = balance;
  const weeks = Array.from({ length: 13 }, () => [0, 0, 0]);
  const applied = new Map(),
    paid = new Map(),
    later = [0, 0, 0],
    overdue = [0, 0, 0];
  const live = S.docs.filter(
    (d) => d.day <= rangeTo && !(S.d[d.reversed]?.day <= rangeTo),
  );
  for (const d of live) {
    if (d.kind === "loan_payment")
      paid.set(
        d.data.loan,
        d.data.payoff ? Infinity : (paid.get(d.data.loan) || 0) + 1,
      );
    for (const a of d.allocations)
      applied.set(a.invoice, (applied.get(a.invoice) || 0) + a.amount);
  }
  const revised = termsAt(live);
  const bucketFor = (due) => {
    const days = (date(due) - date(rangeTo)) / 86400000;
    return days <= 0
      ? overdue
      : days > 91
        ? later
        : weeks[Math.floor((days - 1) / 7)];
  };
  for (const d of live) {
    if (d.kind === "loan") {
      const terms = revised.get(d.id) || d.data;
      if (terms.closed) continue;
      for (const [due, value] of terms.dues.slice(
        (paid.get(d.id) || 0) - (terms.offset || 0),
      ))
        bucketFor(due)[2] += value;
    } else if (["sale", "purchase"].includes(d.kind)) {
      bucketFor(d.due)[d.kind === "sale" ? 0 : 1] +=
        d.total - (applied.get(d.id) || 0);
    }
  }
  let lowest = balance;
  const lines = weeks.map(([income, bills, loans], i) => {
    const out = bills + loans;
    balance += income - out;
    lowest = Math.min(lowest, balance);
    return [
      "",
      shift(rangeTo, i * 7 + 1) + " – " + shift(rangeTo, (i + 1) * 7),
      money(income),
      money(bills),
      money(loans),
      money(income - out),
      money(balance),
      balance < 0 ? badge("Shortfall", "red") : "",
    ];
  });
  return (
    bookMetrics([
      ["Starting funds", opening],
      ["After 13 weeks", balance],
      ["Lowest balance", lowest],
      ["Funding gap", Math.max(0, -lowest)],
    ]) +
    '<p class="bar">Assumes full settlement of future invoices, bills and scheduled term loan payments. Amounts already due appear separately. Other future costs, new sales and pooled loans are excluded.</p>' +
    table(
      [
        "Week (AD)",
        "Receipts",
        "Supplier bills",
        "Term loans",
        "Net change",
        "Closing funds",
        "Status",
      ],
      lines,
    ) +
    table(
      ["Outside projection", "Receivables", "Payables", "Term loans"],
      [
        ["", "Due through " + rangeTo, ...overdue.map((v) => money(v))],
        ["", "After week 13", ...later.map((v) => money(v))],
      ],
    )
  );
}

function partyStatement(rows) {
  const parties = S.parties;
  if (!parties.length)
    return '<div class="bar">Add a customer or supplier first.</div>';
  if (!S.p[partyFilter]) partyFilter = String(parties[0].id);
  const p = S.p[partyFilter],
    buyer = p.kind === "customer";
  const codes = buyer ? ["1100", "2400"] : ["2000", "1400"];
  const list = rows
    .filter((e) => e.doc.party === p.id && codes.includes(e.code))
    .reverse();
  let balance = sum(
    list.filter((e) => e.doc.day < rangeFrom),
    (e) => e.amount,
  );
  const net = () => money(buyer ? balance : -balance);
  return (
    `<div class="bar">${choose("partyFilter", Object.fromEntries(parties.map((p) => [p.id, p.name])), partyFilter)} ${esc(p.kind)} · ${esc(p.pan)} · Advances included</div>` +
    table(
      [
        "Date",
        "Voucher",
        "Account",
        "Debit",
        "Credit",
        buyer ? "Net due from customer" : "Net due to supplier",
      ],
      [
        ["", rangeFrom, "Opening", "", "", "", net()],
        ...list
          .filter((e) => e.doc.day >= rangeFrom)
          .map((e) => {
            balance += e.amount;
            return [
              "doc:" + e.doc.id,
              e.doc.day,
              e.doc.number,
              esc(S.a[e.account].name),
              ...drcr(e.amount),
              net(),
            ];
          }),
        ["", rangeTo, "Closing", "", "", "", net()],
      ],
    )
  );
}
function agingBands(docs, applied) {
  const groups = new Map();
  for (const d of docs) {
    if (!["sale", "purchase"].includes(d.kind)) continue;
    const balance = d.total - (applied.get(d.id) || 0);
    if (!balance) continue;
    const days = (date(rangeTo) - date(d.due)) / 86400000;
    const bands = groups.get(d.party) || [0, 0, 0, 0, 0, 0];
    bands[
      days <= 0 ? 0 : days <= 30 ? 1 : days <= 60 ? 2 : days <= 90 ? 3 : 4
    ] += balance;
    bands[5] += balance;
    groups.set(d.party, bands);
  }
  return ["customer", "supplier"]
    .map((type) => {
      const list = [...groups].filter(([id]) => S.p[id].kind === type);
      return table(
        [
          type === "customer" ? "Receivables" : "Payables",
          "Current",
          "1–30 days",
          "31–60",
          "61–90",
          "90+",
          "Total",
        ],
        [
          ...list.map(([id, bands]) => [
            "statementFor:" + id,
            esc(S.p[id].name),
            ...bands.map((v) => money(v)),
          ]),
          [
            "",
            "Total",
            ...Array.from({ length: 6 }, (_, i) =>
              money(sum(list, (r) => r[1][i])),
            ),
          ],
        ],
      );
    })
    .join("");
}
function movementReport(rows) {
  const groups = new Map();
  for (const e of rows) {
    const v = groups.get(e.code) || [0, 0, 0];
    v[e.doc.day < rangeFrom ? 0 : e.amount > 0 ? 1 : 2] += e.amount;
    groups.set(e.code, v);
  }
  const totals = [0, 0, 0, 0];
  const list = S.accounts
    .filter((a) => groups.has(a.code))
    .map((a) => {
      const [open, dr, cr] = groups.get(a.code);
      const amounts = [open, dr, -cr, open + dr + cr];
      amounts.forEach((v, i) => (totals[i] += v));
      return [
        "ledger:" + a.code,
        a.code,
        esc(a.name),
        ...amounts.map((v) => money(v)),
      ];
    });
  return table(
    ["Code", "Account", "Opening (Dr +)", "Debit", "Credit", "Closing (Dr +)"],
    [...list, ["", "", "Total", ...totals.map((v) => money(v))]],
  );
}
function monthlyReport(rows) {
  const months = new Map();
  for (const e of rows) {
    if (e.doc.kind === "year_end" || !["Expense", "Income"].includes(e.kind))
      continue;
    const key = e.doc.day.slice(0, 7),
      v = months.get(key) || [0, 0, 0];
    if (e.kind === "Income") v[0] -= e.amount;
    else v[e.code === "5000" ? 1 : 2] += e.amount;
    months.set(key, v);
  }
  const result = (label, [income, cost, expense]) => [
    "",
    label,
    ...[income, cost, income - cost, expense, income - cost - expense].map(
      (v) => money(v),
    ),
  ];
  return table(
    [
      "Month (AD)",
      "Income",
      "COGS",
      "After COGS",
      "Other expenses",
      "Net result",
    ],
    [
      ...[...months].reverse().map(([k, v]) => result(k, v)),
      result(
        "Period total",
        [0, 1, 2].map((i) => sum([...months.values()], (r) => r[i])),
      ),
    ],
  );
}

function approvedFund(fund, day) {
  return (S.preferences.fund_policies || []).reduce(
    (best, r) =>
      r.fund === fund &&
      r.effective <= day &&
      (!best || r.effective >= best.effective)
        ? r
        : best,
    null,
  );
}
function contributionBasis(fund, day, gross) {
  const r = approvedFund(fund, day);
  return r?.mode === "Fixed" && r.cap && gross > BigInt(r.cap)
    ? BigInt(r.cap)
    : gross;
}
function contributionFields(batch) {
  return (
    hidden("fund_revision", S.preferences.fund_policies?.length || 0) +
    '<details class="full"><summary>SSF, PF and CIT contributions</summary><p>Enter reviewed rates for the applicable funds. ' +
    (batch
      ? "Rates apply to each selected gross salary."
      : "Leave base blank to use gross salary.") +
    '</p><div class="fields">' +
    (batch
      ? ""
      : input(
          "contribution_base",
          "Contribution base (NPR)",
          "",
          "number",
          "",
          true,
        )) +
    ["SSF", "PF", "CIT"]
      .map(
        (k) =>
          input(
            k + "_employee",
            k + " · employee %",
            0,
            "number",
            "max=100",
            true,
          ) +
          input(
            k + "_employer",
            k + " · employer %",
            0,
            "number",
            "max=100",
            true,
          ),
      )
      .join("") +
    "</div>" +
    (S.preferences.fund_policies?.length ? '<div id="fundTerms"></div>' : "") +
    "</details>"
  );
}
function showFundTerms() {
  const box = $("#fundTerms");
  if (!box) return;
  const day = $("form [name=day]").value;
  box.textContent = ["SSF", "PF", "CIT"]
    .map((k) => {
      const r = approvedFund(k, day);
      return r?.mode === "Fixed"
        ? k +
            " · employee " +
            r.employee / 100 +
            "% · employer " +
            r.employer / 100 +
            "%" +
            (r.cap ? " · base capped at NPR " + fmt(r.cap) : "")
        : "";
    })
    .filter(Boolean)
    .join(" | ");
}
document.addEventListener("input", (e) => {
  if (e.target.name === "day") showFundTerms();
});
document.addEventListener(
  "toggle",
  (e) => {
    if (e.target.tagName === "DETAILS" && e.target.open) showFundTerms();
  },
  true,
);
function paySlip(d) {
  const a = d.data;
  return (
    "<h2>Payslip · " +
    esc(a.period) +
    " " +
    esc(a.calendar || "AD") +
    "</h2>" +
    table(
      ["Earnings and deductions", "NPR"],
      [
        ...(a.earnings
          ? [
              ["", "Basic", money(a.earnings.basic)],
              ["", "Overtime", money(a.earnings.overtime)],
              ["", "Bonus", money(a.earnings.bonus)],
              ["", "Allowances", money(a.earnings.allowances)],
              ["", "Unpaid time", money(-a.earnings.deduction)],
            ]
          : []),
        ["", "Gross salary", money(d.total)],
        ["", "Tax withheld", money(a.tds || 0)],
        ...Object.entries(a.contributions || {}).flatMap(([k, v]) => [
          [
            "",
            esc(k) + " employee (" + v.employee_rate / 100 + "%)",
            money(v.employee),
          ],
          [
            "",
            esc(k) + " employer (" + v.employer_rate / 100 + "%)",
            money(v.employer),
          ],
        ]),
        ["", "Take-home pay", money(a.net_pay ?? d.total - (a.tds || 0))],
      ],
    )
  );
}

function attendanceFields() {
  return (
    '<details class="full"><summary>Attendance and additional earnings</summary><div class="fields">' +
    select("use_attendance", "Use attendance calculation", yn, "no", "") +
    ["hour_rate", "day_rate", "bonus", "allowances"]
      .map((k, i) =>
        input(
          k,
          ["Overtime per hour", "Unpaid day deduction", "Bonus", "Allowances"][
            i
          ],
          0,
          "number",
          "",
          true,
        ),
      )
      .join("") +
    '</div><p id="attendanceReview">Only recorded days count. Check the month before posting.</p></details>'
  );
}
function attendanceTotal(f) {
  const el = f.elements,
    enabled = el.use_attendance.value === "yes";
  el.amount.readOnly = enabled;
  if (!enabled) return;
  const rows = S.attendance.filter(
    (r) =>
      r.employee_id == el.employee.value &&
      (el.calendar.value === "BS" ? r.bs_period : r.day.slice(0, 7)) ===
        el.period.value,
  );
  const overtime = sum(rows, (r) => r.overtime);
  const unpaid = rows.filter((r) =>
    ["Unpaid leave", "Absent"].includes(r.status),
  ).length;
  const cents = (k) => Math.round(Number(el[k].value) * 100);
  const salary = salaryAt(
    S.staff.find((e) => e.id == el.employee.value),
    f,
  );
  const gross =
    salary +
    Math.round((overtime * cents("hour_rate")) / 60) +
    cents("bonus") +
    cents("allowances") -
    unpaid * cents("day_rate");
  el.amount.value = (gross / 100).toFixed(2);
  $("#attendanceReview").textContent =
    rows.length +
    " recorded days · " +
    unpaid +
    " unpaid · " +
    overtime +
    " overtime minutes. Only recorded days count.";
}

function salaryAt(employee, f) {
  const { period, calendar } = f.elements;
  let salary = employee.salary;
  for (const row of employee.revisions.slice().reverse()) {
    if (row[calendar.value] <= period.value) break;
    salary = row.before;
  }
  return salary;
}
function revisePay(id) {
  const e = S.staff.find((x) => x.id == id);
  financialForm(
    "Revise salary · " + esc(e.name),
    "revise_pay",
    hidden("employee", id) +
      hidden("pay_version", e.revisions.length) +
      salaryMonthFields() +
      input("salary", "New monthly salary", e.salary / 100, "number") +
      input("reason", "Reason", "", "text", "maxlength=250") +
      '<div class="full">Changes apply from the first full month. Check gross pay before posting.' +
      table(
        ["Effective", "Previous", "New", "Reason"],
        e.revisions.map((r) => [
          "",
          esc(r.effective),
          money(r.before),
          money(r.after),
          esc(r.reason),
        ]),
      ) +
      "</div>",
    "Save revision",
  );
}
function salaryMonthFields() {
  return (
    select(
      "calendar",
      "Salary calendar",
      [
        ["AD", "AD"],
        ["BS", "BS"],
      ],
      "AD",
      "",
    ) + input("period", "Salary month", S.today.slice(0, 7), "month")
  );
}
document.addEventListener("change", (e) => {
  if (e.target.name !== "calendar") return;
  const el = e.target.form.elements;
  el.period.value = (el.calendar.value === "BS" ? S.bs : S.today).slice(0, 7);
  el.period.dispatchEvent(new Event("input", { bubbles: true }));
});
