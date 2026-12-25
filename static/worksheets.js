"use strict";

function worksheetPanel() {
  const rules = S.policies.filter((p) => p.rules.category === "Salary");
  return (
    '<div id="taxWorksheet" class="fields">' +
    input(
      "year",
      "BS fiscal year starting in Shrawan",
      S.fyLabel.slice(0, 4),
      "text",
      'inputmode="numeric" maxlength=4',
    ) +
    '<div class="full"><h3>Salary tax reconciliation</h3><p>Based on payroll posting dates. Enter total approved annual deductions for each employee, including any eligible contributions. Blank means zero.</p></div>' +
    (rules.length
      ? select(
          "policy",
          "Annual salary rule",
          rules.map((p) => [p.id, p.name + " · " + p.effective]),
        ) +
        '<label>Employee code, deduction in NPR<textarea name="deductions" rows=3 placeholder="E01,5000"></textarea></label><div class="full">' +
        button("Review payroll", "fiscalReview:salary") +
        "</div>"
      : '<p class="full">Create a salary rule in Policies to reconcile payroll.</p>') +
    '<div class="full"><h3>Tax depreciation pools</h3><p>Enter opening balances, annual rates and the eligible percentage of additions. Assign purchases and disposals using the original asset voucher number. Review any negative balances with your accountant.</p></div>' +
    '<label>Pool, opening NPR, rate %, eligible %<textarea name="pools" rows=3 placeholder="A,100000,10,100"></textarea></label>' +
    '<label>Asset voucher, pool<textarea name="assets" rows=3 placeholder="FA-00001,A"></textarea></label>' +
    '<div class="full">' +
    button("Calculate pools", "fiscalReview:pools") +
    '</div><div id="fiscalResult" role="status" class="full"></div></div>'
  );
}
async function loadWorksheet(method) {
  const panel = $("#taxWorksheet"),
    target = $("#fiscalResult");
  const revision = String(Number(panel.dataset.revision || 0) + 1);
  panel.dataset.revision = revision;
  panel.oninput = () => {
    target.replaceChildren();
    panel.dataset.revision = String(Number(panel.dataset.revision) + 1);
  };
  const values = Object.fromEntries(
    [...panel.querySelectorAll("[name]")].map((el) => [el.name, el.value]),
  );
  target.textContent = "Calculating…";
  const r = await api({ ...values, action: "fiscal_worksheet", method }).catch(
    (e) => {
      target.replaceChildren();
      throw e;
    },
  );
  if (!panel.isConnected || revision !== panel.dataset.revision) return;
  const heading =
    "<h3>" +
    (r.complete ? "Full year" : "Year to date") +
    " · " +
    esc(r.start) +
    " – " +
    esc(r.through) +
    "</h3>";
  if (method === "salary") {
    target.innerHTML =
      heading +
      "<p>Positive difference means more tax due under the selected bands. Contributions are shown for reference. Unassigned payroll gross NPR " +
      fmt(r.unassigned[0]) +
      " · withheld NPR " +
      fmt(r.unassigned[1]) +
      ".</p>" +
      table(
        [
          "Employee",
          "Gross",
          "Contributions",
          "Deductions",
          "Taxable",
          "Tax",
          "Withheld",
          "Difference",
        ],
        r.rows.map((v) => [
          "",
          esc(v.code) + " · " + esc(v.name),
          ...[
            v.gross,
            v.funds,
            v.deduction,
            v.taxable,
            v.tax,
            v.tds,
            v.difference,
          ].map((n) => money(n)),
        ]),
      ) +
      "<h3>All payroll by BS posting month</h3>" +
      table(
        ["Month", "Gross", "Withheld"],
        Object.entries(r.months).map(([month, [gross, tax]]) => [
          "",
          esc(month),
          money(gross),
          money(tax),
        ]),
      );
  } else {
    target.innerHTML =
      heading +
      table(
        [
          "Pool",
          "Opening",
          "Additions",
          "Disposals",
          "Eligible basis",
          "Rate",
          "Depreciation",
          "Closing",
        ],
        r.rows.map((p) => [
          "",
          esc(p.name),
          money(p.opening),
          money(p.additions),
          money(p.disposals),
          money(p.basis),
          p.rate / 100 + "%",
          money(p.depreciation),
          money(p.closing),
        ]),
      ) +
      (r.unassigned.length
        ? "<h3>Excluded · unassigned vouchers</h3>" +
          table(
            ["Original asset", "Transaction", "Amount"],
            r.unassigned.map((v) => [
              "",
              esc(v.asset),
              esc(v.number),
              money(v.value),
            ]),
          )
        : "<p>All current movements assigned.</p>");
  }
}
