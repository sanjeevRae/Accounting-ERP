"use strict";

function termPrincipal() {
  return -sum(S.accounts, (a) =>
    a.code.startsWith("LN") ? glBalance(a.code) : 0,
  );
}

function termsAt(docs) {
  const map = new Map();
  for (const d of docs) {
    if (d.reversed && docs === S.docs) continue;
    if (d.kind === "loan" && d.data.replaces)
      map.set(d.data.replaces, { closed: true });
    if (d.kind === "loan_payment" && d.data.recast && !map.has(d.data.loan))
      map.set(d.data.loan, { ...d.data.recast, offset: d.data.installment });
  }
  return map;
}
function loanRegister() {
  const revisions = termsAt(S.docs);
  const paid = new Map();
  for (const d of S.docs) {
    if (d.kind !== "loan_payment" || d.reversed) continue;
    const row = paid.get(d.data.loan) || { count: 0, interest: 0 };
    row.count++;
    if (d.data.payoff) row.closed = true;
    row.interest += d.data.interest;
    paid.set(d.data.loan, row);
  }
  return (
    bookMetrics([
      ["Term principal", termPrincipal()],
      ["Other loans · 2300", -glBalance("2300")],
    ]) +
    table(
      [
        "Lender / Reference",
        "Received",
        "Annual rate",
        "Principal",
        "Paid installments",
        "Interest paid",
        "Principal left",
        "Next payment",
        "",
      ],
      S.docs
        .filter((d) => d.kind === "loan" && !d.reversed)
        .map((d) => {
          const x = d.data,
            p = paid.get(d.id) || { count: 0, interest: 0 };
          const agreement = revisions.get(d.id) || x;
          const next =
            !p.closed &&
            !agreement.closed &&
            agreement.dues[p.count - (agreement.offset || 0)];
          return [
            "loanPlan:" + d.id,
            esc(x.lender) +
              "<small>" +
              esc(x.reference) +
              " · " +
              x.ledger +
              "</small>",
            d.day,
            (agreement.annual_rate ?? x.annual_rate) / 100 + "%",
            money(d.total),
            agreement.closed
              ? "Refinanced"
              : p.closed
                ? "Paid off"
                : p.count +
                  " / " +
                  (agreement.months + (agreement.offset || 0)),
            money(p.interest),
            money(-glBalance(x.ledger)),
            next
              ? badge(next[0], next[0] < S.today ? "red" : "blue") +
                " " +
                money(next[1])
              : badge("Paid"),
            button("Schedule", "loanPlan:" + d.id, "", "link"),
          ];
        }),
    ) +
    '<div class="bar">The general Borrow and Repay actions use the separate pooled account 2300. ' +
    button("View pooled loans", "ledger:2300", "", "link") +
    "</div>"
  );
}

function loanTable(plan) {
  return (
    bookMetrics([
      ["Principal", plan.principal],
      ["Total interest", plan.interest],
      ["Total repayable", plan.principal + plan.interest],
    ]) +
    table(
      [
        "#",
        "Due",
        "Principal",
        "Interest",
        "Payment",
        "After payment",
        "Recorded",
      ],
      plan.rows.map((r) => [
        r.doc ? "doc:" + r.doc : "",
        r.number,
        r.due,
        money(r.principal),
        money(r.interest),
        money(r.payment),
        money(r.remaining),
        r.paid
          ? r.voucher + " · " + r.paid
          : r.due < S.today
            ? badge("Overdue", "red")
            : "N/A",
      ]),
    )
  );
}

function loanForm(replace) {
  financeDialog(
    "loan",
    input("lender", "Lender", "", "text", "maxlength=80") +
      input(
        "reference",
        "Unique agreement reference",
        "",
        "text",
        "maxlength=60",
      ) +
      todayField("day", replace ? "Transfer date" : "Date received") +
      (replace
        ? hidden("replace", replace.id) +
          input(
            "amount",
            "Principal transferred · no cash entry",
            (-glBalance(replace.data.ledger) / 100).toFixed(2),
            "number",
            "readonly",
          )
        : cashField() + amountField("amount", "Principal received (NPR)")) +
      input(
        "annual_rate",
        "Nominal annual interest (%)",
        "",
        "number",
        "max=100",
      ) +
      input(
        "months",
        "Monthly installments",
        "",
        "text",
        'inputmode="numeric" pattern="[0-9]{1,3}"',
      ) +
      input("first_due", "First due date", "", "date") +
      select(
        "method",
        "Repayment method",
        [
          ["emi", "Fixed payment (EMI)"],
          ["equal_principal", "Equal principal"],
        ],
        "emi",
        "",
      ) +
      memoField(false) +
      `<div class="full"><p>Interest is charged monthly on the opening principal. Each period counts as a full month, including the first. Check the schedule against the signed agreement before recording funds received.</p>
      <button type="button" id="previewLoan">Preview schedule</button><div id="loanPreview"></div></div>`,
    replace ? "Refinance principal" : "Post loan received",
    true,
  );
  const f = modal.querySelector("form"),
    submit = f.querySelector("button.primary"),
    preview = $("#loanPreview"),
    err = f.querySelector(".error");
  if (replace) f.dataset.source = replace.id;
  submit.disabled = true;
  let revision = 0;
  f.addEventListener("input", () => {
    revision++;
    submit.disabled = true;
    preview.replaceChildren();
    err.textContent = "";
  });
  $("#previewLoan").onclick = async () => {
    if (!f.reportValidity()) return;
    const current = ++revision;
    try {
      const plan = await api({
        ...Object.fromEntries(new FormData(f)),
        action: "loan_schedule",
      });
      if (current !== revision || !f.isConnected) return;
      preview.innerHTML = loanTable(plan);
      err.textContent = "";
      submit.disabled = false;
    } catch (e) {
      if (current === revision) err.textContent = e.message;
    }
  };
}

async function showLoan(id) {
  const loan = S.d[id],
    x = loan.data;
  const plan = await api({ action: "loan_schedule", loan: id });
  const due = plan.rows.find((r) => !r.doc);
  show(
    "Loan schedule · " + esc(x.reference),
    `<p>${esc(x.lender)} · ${plan.annual_rate / 100}% per year · ${x.method === "emi" ? "Fixed payment" : "Equal principal"} · NPR</p>
    <div class="actions">${button("Original voucher", "doc:" + id)}${button("Ledger", "ledger:" + x.ledger)}${button("CSV", "loanCSV", "download")}
    ${S.write && due ? '<button type="button" id="payoffLoan">Pay off loan</button><button type="button" id="prepay">Partial prepayment</button><button type="button" id="refinance">Refinance</button>' : ""}
    ${S.write && due && due.due <= S.today ? '<button type="button" id="payLoan" class="primary">Record installment ' + due.number + "</button>" : ""}</div>
    <p>${due ? "Next due " + due.due + " · NPR " + fmt(due.payment) : "Fully repaid"}</p>
    <div id="loanRows">${loanTable(plan)}</div>`,
    true,
  );
  if ($("#refinance")) $("#refinance").onclick = () => loanForm(loan);
  if ($("#prepay"))
    $("#prepay").onclick = () => {
      const outstanding = due.principal + due.remaining;
      financeDialog(
        "loan_payment",
        hidden("loan", id) +
          hidden("installment", due.number) +
          hidden("partial", "yes") +
          hidden("balance", (outstanding / 100).toFixed(2)) +
          '<p class="full">Current balance NPR ' +
          fmt(outstanding) +
          ". Enter the actual payment and agreed terms for the remaining principal. This replaces all unpaid installments.</p>" +
          todayField() +
          cashField() +
          amountField("principal", "Principal paid") +
          amountField("interest", "Interest paid") +
          select("account", "Interest expense", accounts("Expense"), "5900") +
          input(
            "new_rate",
            "Revised annual %",
            plan.annual_rate / 100,
            "number",
            "max=100",
          ) +
          input(
            "new_months",
            "Months remaining",
            plan.rows.filter((r) => !r.doc).length,
            "number",
            "max=360",
          ) +
          input("next_due", "First revised due date", "", "date") +
          memoField(false),
        "Post and reschedule",
      );
    };
  const payoff = $("#payoffLoan");
  if (payoff)
    payoff.onclick = () => {
      const principal = due.principal + due.remaining;
      financeDialog(
        "loan_payment",
        hidden("loan", id) +
          hidden("installment", due.number) +
          hidden("payoff", "yes") +
          hidden("principal", (principal / 100).toFixed(2)) +
          '<p class="full">Settle all outstanding principal of NPR ' +
          fmt(principal) +
          ". Enter interest from the lender’s closing statement. Future installments will be removed from the forecast.</p>" +
          todayField() +
          cashField() +
          input("interest", "Final interest (NPR)", "", "number") +
          select(
            "account",
            "Interest expense account",
            accounts("Expense"),
            "5900",
          ) +
          input("memo", "Description", "Full payoff · " + x.reference),
        "Post full payoff",
      );
    };
  const pay = $("#payLoan");
  if (pay)
    pay.onclick = () =>
      financeDialog(
        "loan_payment",
        hidden("loan", id) +
          hidden("installment", due.number) +
          hidden("expected_due", due.due) +
          hidden("expected_payment", due.payment) +
          `<p class="full">${esc(x.lender)} · ${esc(x.reference)} · Installment ${due.number} due ${due.due}<br>Principal ${fmt(due.principal)} + interest ${fmt(due.interest)} = NPR ${fmt(due.payment)}. Record only an actual payment.</p>` +
          todayField() +
          cashField() +
          select(
            "account",
            "Interest expense account",
            accounts("Expense"),
            "5900",
          ) +
          input(
            "memo",
            "Description",
            "Installment " + due.number + " · " + x.reference,
          ),
        "Record payment",
      );
}
