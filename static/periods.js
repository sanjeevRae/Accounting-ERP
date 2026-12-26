"use strict";
const periodOptions = {
  materiality: "0",
  size: "10",
  seed: "",
  commission: "0",
};
let periodData;
const periodTabs = ["Checklist", "Audit sample", "Balances", "Tax", "Trading"];
const periodParams = () => ({
  start: rangeFrom,
  end: rangeTo,
  ...periodOptions,
  scope: S.scope,
});
function periodView() {
  if (!periodTabs.includes(tab)) tab = periodTabs[0];
  return (
    heading(
      S.role === "Auditor" ? "Audit period" : "Period review",
      esc(S.company.name) + " · NPR",
      button("Last month", "lastMonth", "calendar") +
        button("FY", "fy") +
        button("Workbook", "periodWorkbook", "download"),
    ) +
    '<article class="sheet"><div class="bar reviewFilters">' +
    input("startReview", "From", rangeFrom, "date") +
    input("endReview", "Through", rangeTo, "date") +
    input(
      "materiality",
      "Materiality (NPR)",
      periodOptions.materiality,
      "number",
    ) +
    input(
      "sampleSize",
      "Sample size",
      periodOptions.size,
      "number",
      'max="100"',
    ) +
    input(
      "sampleSeed",
      "Sample reference",
      periodOptions.seed,
      "text",
      "maxlength=48",
      true,
    ) +
    button("Run checks", "runPeriod", "list-checks", "primary") +
    '</div><div class="tools"><div class="tabs">' +
    periodTabs
      .map((k) => button(k, "tab:" + k, "", k === tab ? "selected" : ""))
      .join("") +
    "</div>" +
    button("CSV", "csv", "download", "bare") +
    '</div><div id="periodBody" aria-live="polite" class="pad">Checking balances…</div></article>'
  );
}
const periodStat = (label, value) =>
  "<article><small>" +
  label +
  "</small><strong>" +
  value +
  "</strong></article>";
const sectionTitle = (t) => '<h3 class="periodTitle">' + t + "</h3>";
function checklist(r) {
  return (
    '<div class="billStats">' +
    periodStat("Reviewable vouchers", r.population) +
    periodStat("Verified", r.counts.Verified || 0) +
    periodStat("Debits", fmt(r.debit)) +
    periodStat("Credits", fmt(r.credit)) +
    "</div>" +
    '<div class="periodGrid"><div>' +
    sectionTitle("Reconciliation · difference") +
    table(
      ["Check", "NPR"],
      r.checks.map(([name, n]) => [
        "",
        esc(name),
        n ? badge(fmt(n), "red") : badge("Balanced"),
      ]),
    ) +
    "</div><div>" +
    sectionTitle("Outstanding tasks") +
    table(
      ["Through " + esc(r.end), "Count"],
      r.blockers.map(([name, n], i) => [
        [
          "financeTab:Journals",
          "financeTab:Schedules",
          "opsTab:Bank matches",
          "opsTab:Registers",
          "openReview",
          "openPapers",
        ][i],
        esc(name),
        badge(n, n ? "amber" : ""),
      ]),
    ) +
    "</div></div>" +
    (r.watch.length
      ? sectionTitle("Balances to check") +
        table(
          ["Ledger", "Balance", "Reason"],
          r.watch.map(([code, name, n, why]) => [
            "ledger:" + code,
            esc(code + " · " + name),
            money(n),
            esc(why),
          ]),
        )
      : "") +
    (Object.keys(r.lows).length
      ? sectionTitle("Lowest negative day-end cash") +
        table(
          ["Account", "Date", "NPR"],
          Object.entries(r.lows).map(([k, [v, d]]) => [
            "ledger:" + k,
            accountName(k),
            esc(d),
            money(v),
          ]),
        )
      : "")
  );
}
function periodCases(r) {
  const link = (pk, state, flags) => {
    const d = S.d[pk];
    return d
      ? [
          "reviewDoc:" + d.id,
          d.day,
          esc(d.number),
          esc(kinds[d.kind]),
          money(d.total),
          esc(flags.join(", ")),
          reviewBadge(state),
        ]
      : ["", "Refresh books", "", "", "", "", ""];
  };
  return (
    (r.counts.unverified_material
      ? badge(
          r.counts.unverified_material +
            " material vouchers awaiting verification",
          "amber",
        )
      : "") +
    sectionTitle(
      "Selected vouchers · " + r.sample.length + " of " + r.population,
    ) +
    table(
      ["Date", "Voucher", "Type", "NPR", "Indicators", "Status"],
      r.sample.map((t) => link(...t)),
    ) +
    sectionTitle("Review indicators") +
    "<p>Matches are leads. Check supporting documents before acting.</p>" +
    (Object.entries(r.examples)
      .map(
        ([label, ids]) =>
          '<details class="risk"><summary>' +
          esc(label) +
          " · " +
          r.counts["flag_" + label] +
          "</summary>" +
          (ids.length < r.counts["flag_" + label]
            ? "<p>First 100 shown. Narrow the dates for more.</p>"
            : "") +
          table(
            ["Date", "Voucher", "Type", "NPR"],
            ids.map((pk) => link(pk, "", []).slice(0, 5)),
          ) +
          "</details>",
      )
      .join("") || "<p>No indicators.</p>")
  );
}
function periodHistory(r, files) {
  const latest = files[0];
  const prepared = latest?.current && latest.stage === "Prepare";
  const allow = !S.access.denied?.includes("period_decision");
  return (
    sectionTitle("Independent sign-off") +
    '<div class="actions">' +
    (allow && S.write
      ? button("Prepare period", "periodStage:Prepare", "file-check")
      : "") +
    (allow && S.role === "Auditor" && prepared
      ? button("Use prepared sample", "restorePeriod:" + latest.id, "list") +
        button("Return", "periodStage:Return") +
        button("Sign period", "periodStage:Sign", "signature", "primary")
      : "") +
    (ownerOnly() ? button("Lock books", "new:lock", "lock") : "") +
    "</div>" +
    (files.length
      ? table(
          ["Decision", "User", "Date", "Reference", "Version"],
          files.map((f) => [
            "savedPeriod:" + f.id,
            esc(f.stage),
            esc(f.user),
            esc(f.created),
            esc(f.note),
            badge(f.current ? "Current" : "Earlier", f.current ? "" : "muted"),
          ]),
        )
      : "")
  );
}
async function loadPeriod() {
  const box = $("#periodBody");
  periodData = null;
  try {
    const data = await api({ ...periodParams(), action: "period_summary" });
    if (!box.isConnected) return;
    periodData = data;
    const r = data.report;
    box.innerHTML =
      tab === "Checklist"
        ? checklist(r) + periodHistory(r, data.files)
        : tab === "Audit sample"
          ? periodCases(r) + periodHistory(r, data.files)
          : tab === "Balances"
            ? balanceTools()
            : tab === "Tax"
              ? taxBridge(r)
              : tradingReport();
    icons();
  } catch (e) {
    box.textContent = e.message;
  }
}
function stagePeriod(stage) {
  if (!periodData) return;
  const r = periodData.report;
  const expected = [
    rangeFrom,
    rangeTo,
    periodOptions.materiality,
    periodOptions.size,
    periodOptions.seed,
  ];
  if (
    $$(".reviewFilters input")
      .slice(0, 5)
      .some((el, i) => el.value !== expected[i])
  )
    return toast("Run checks to apply your changes.");
  show(
    esc(stage) + " period",
    '<form data-type="period_decision">' +
      Object.entries({
        ...periodParams(),
        stage,
        revision: r.revision,
        latest: periodData.files[0]?.id || 0,
      })
        .map(([k, v]) => hidden(k, v))
        .join("") +
      "<p>" +
      esc(r.start) +
      " to " +
      esc(r.end) +
      " · " +
      r.sample.length +
      " sampled · NPR " +
      fmt(r.materiality) +
      "</p>" +
      input("note", "Conclusion or reference", "", "text", "maxlength=500") +
      '<div class="error" role="alert"></div><footer><button class="primary">' +
      esc(stage) +
      "</button></footer></form>",
  );
}
function balanceTools() {
  return (
    sectionTitle("Customer and supplier confirmations") +
    '<div class="bar reviewFilters">' +
    select(
      "checkParty",
      "Account",
      S.parties.map((p) => [p.id, p.name + " · " + p.kind]),
    ) +
    button("View statement", "balancePreview", "file-text", "primary") +
    "</div>"
  );
}
const signedMoney = (n) =>
  fmt(Math.abs(n)) + (n < 0 ? " Cr" : n > 0 ? " Dr" : "");
async function balancePreview(id) {
  const p = S.p[id || $("[name=checkParty]").value];
  if (!p) return toast("Choose a contact.");
  const r = await api({
    ...periodParams(),
    action: "confirmation_preview",
    party: p.id,
  });
  const request = r.checks.find(
    (x) =>
      !x.request_id &&
      x.balance === r.balance &&
      !r.checks.some((a) => a.request_id === x.id),
  );
  const history = table(
    ["Reference", "User", "Reply", "Difference"],
    r.checks.map((x) => [
      "",
      esc(x.note),
      esc(x.author__username),
      x.answer == null ? "Requested" : signedMoney(x.answer),
      x.answer == null ? "" : signedMoney(x.answer - x.balance),
    ]),
  );
  let running = r.opening;
  show(
    "Balance confirmation",
    "<h2>" +
      esc(S.company.name) +
      "</h2><p>" +
      esc(p.name) +
      " · PAN " +
      esc(p.pan) +
      " · " +
      rangeFrom +
      " to " +
      rangeTo +
      "</p>" +
      table(
        ["Date", "Voucher", "Movement", "Balance"],
        [
          ["", "", "Opening", "", signedMoney(r.opening)],
          ...r.rows.map(([day, no, v]) => [
            "",
            day,
            esc(no),
            signedMoney(v),
            signedMoney((running += v)),
          ]),
        ],
      ) +
      "<h3>Closing balance NPR " +
      signedMoney(r.balance) +
      "</h3><p>Includes advances. Please confirm or explain any difference.</p><p>Signature ____________________ &nbsp; Date ____________</p>" +
      '<div class="internal">' +
      button("Print request", "print", "printer") +
      (S.access.denied?.includes("confirm_balance")
        ? ""
        : '<form data-type="confirm_balance">' +
          hidden("party", p.id) +
          hidden("balance", r.balance) +
          hidden("start", rangeFrom) +
          hidden("end", rangeTo) +
          (request
            ? hidden("request", request.id) +
              select(
                "side",
                "Our ledger",
                [
                  ["Dr", "Debit"],
                  ["Cr", "Credit"],
                ],
                r.balance < 0 ? "Cr" : "Dr",
                "",
              ) +
              amountField("answer", "Confirmed balance (NPR)")
            : "") +
          input(
            "note",
            request ? "Response reference" : "Request reference",
            "",
            "text",
            "maxlength=350",
          ) +
          '<div class="error" role="alert"></div><footer><button class="primary">' +
          (request ? "Record reply" : "Log request") +
          "</button></footer></form>") +
      history +
      "</div>",
    true,
  );
}
function taxBridge(r) {
  const rows = S.docs.filter(
    (d) =>
      d.day >= rangeFrom &&
      d.day <= rangeTo &&
      d.data.tds &&
      !(S.d[d.reversed]?.day <= rangeTo),
  );
  const taxMoves = S.docs.filter(
    (d) => d.day >= rangeFrom && d.day <= rangeTo && d.tax,
  );
  const vat = (kind) =>
    sum(taxMoves, (d) => {
      const source = S.d[d.original] || d;
      const credit = ["credit", "debit"].includes(source.kind);
      const match =
        kind === "out"
          ? ["sale", "credit", "pos"]
          : ["purchase", "expense", "debit"];
      return match.includes(source.kind)
        ? d.tax * (credit ? -1 : 1) * (d.original ? -1 : 1)
        : 0;
    });
  return (
    (ownerOnly()
      ? '<div class="bar">' +
        button("Compare external figures", "compareClose", "files") +
        "</div>"
      : "") +
    sectionTitle("Tax ledgers · debit positive") +
    table(
      ["Account", "Opening", "Debits", "Credits", "Closing"],
      r.tax.map(([k, n, ...v]) => ["ledger:" + k, esc(n), ...v.map(money)]),
    ) +
    sectionTitle("Tax movements · debit positive") +
    table(
      ["Code", "Expected", "Ledger", "Difference"],
      Object.entries(r.tax_activity).map(([code, v]) => {
        const a = r.tax.find((t) => t[0] === code);
        const net = a ? a[3] - a[4] : 0;
        return ["ledger:" + code, code, money(v), money(net), money(net - v)];
      }),
    ) +
    (r.tax_adjustment
      ? "<p>Includes manual TDS payable adjustments of NPR " +
        fmt(r.tax_adjustment) +
        ".</p>"
      : "") +
    sectionTitle("VAT on vouchers · before settlement") +
    table(
      ["Output", "Input", "Net"],
      [
        [
          "",
          money(vat("out")),
          money(vat("in")),
          money(vat("out") - vat("in")),
        ],
      ],
    ) +
    sectionTitle("Withholding records") +
    table(
      ["Date", "Voucher", "Party", "TDS", ""],
      rows.map((d) => [
        "",
        d.day,
        esc(d.number),
        esc(S.p[d.party]?.name || kinds[d.kind]),
        money(d.data.tds),
        button("Statement", "withholdingSlip:" + d.id, "printer", "link"),
      ]),
    )
  );
}
function withholdingSlip(d) {
  show(
    "Withholding statement · कर कट्टी विवरण",
    "<h2>" +
      esc(d.data.issuer[0]) +
      "</h2><p>PAN " +
      esc(d.data.issuer[1]) +
      "</p>" +
      table(
        ["Voucher", "AD", "BS", "Party", "PAN"],
        [
          [
            "",
            esc(d.number),
            d.day,
            d.bs,
            esc(d.data.party?.[0] || d.memo),
            esc(d.data.party?.[1]),
          ],
        ],
      ) +
      table(
        ["Gross NPR", "Tax base", "Rate", "TDS NPR"],
        [
          [
            "",
            money(d.total),
            d.data.tds_base ? money(d.data.tds_base) : "N/A",
            d.data.tds_rate ? d.data.tds_rate / 100 + "%" : "Manual",
            money(d.data.tds),
          ],
        ],
      ) +
      "<p>Internal record · Signature ____________________</p><footer>" +
      button("Print", "print", "printer") +
      "</footer>",
    true,
  );
}
function tradingReport() {
  const suppliers = new Map(),
    staff = new Map();
  for (const d of S.docs) {
    if (d.day < rangeFrom || d.day > rangeTo) continue;
    const source = S.d[d.original] || d;
    if (
      source.data.opening ||
      !["sale", "pos", "credit", "debit", "purchase"].includes(source.kind)
    )
      continue;
    const supplier = ["purchase", "debit"].includes(source.kind);
    const map = supplier ? suppliers : staff;
    const name = supplier
      ? S.p[source.party]?.name
      : (S.d[source.data.against] || source).author;
    const row = map.get(name) || [0, 0, 0];
    const sign =
      (d.original ? -1 : 1) *
      (["credit", "debit"].includes(source.kind) ? -1 : 1);
    row[0]++;
    row[1] += sign * (source.total - source.tax - (source.data.rounding || 0));
    row[2] += sign * source.tax;
    map.set(name, row);
  }
  const settled = new Map();
  for (const d of S.docs) {
    const t = d.data.commission;
    if (!t || d.reversed || t.start > rangeTo || t.end < rangeFrom) continue;
    if (!settled.has(t.username)) settled.set(t.username, []);
    settled.get(t.username).push(d);
  }
  const rate = Number(periodOptions.commission);
  const bps = BigInt(rate >= 0 && rate <= 100 ? Math.round(rate * 100) : 0);
  periodData.commissions = [...staff].map(([operator, [n, v]]) => ({
    operator,
    n,
    v,
    amount: Number((BigInt(Math.max(0, v)) * bps + 5000n) / 10000n),
    rate: periodOptions.commission,
    start: rangeFrom,
    end: rangeTo,
  }));
  return (
    sectionTitle("Supplier activity") +
    table(
      ["Supplier", "Vouchers", "Net purchases", "VAT"],
      [...suppliers].map(([k, [n, v, t]]) => [
        "",
        esc(k),
        n,
        money(v),
        money(t),
      ]),
    ) +
    sectionTitle("Sales by original operator") +
    '<div class="bar reviewFilters">' +
    input(
      "commission",
      "Estimate (%)",
      periodOptions.commission,
      "number",
      "max=100",
    ) +
    button("Calculate", "commissionCalc") +
    "</div>" +
    table(
      [
        "Operator",
        "Vouchers",
        "Net sales",
        "Commission estimate",
        "Settlement",
      ],
      periodData.commissions.map(({ operator, n, v, amount }, i) => {
        const paid = settled.get(operator) || [];
        return [
          "",
          esc(operator),
          n,
          money(v),
          money(amount),
          paid.length
            ? paid
                .map((d) => button(esc(d.number), "doc:" + d.id, "", "link"))
                .join("")
            : ownerOnly() && amount > 0
              ? S.company.lock >= rangeTo
                ? button("Settle", "settleCommission:" + i)
                : "Select a locked period"
              : "",
        ];
      }),
    ) +
    sectionTitle("Foreign invoices · NPR carrying values") +
    table(
      [
        "Currency",
        "Book",
        "Opening",
        "Billed",
        "Settled",
        "Closing",
        "Realized gain (loss)",
      ],
      periodData.report.currencies.map(([currency, k, ...values]) => [
        "",
        esc(currency),
        k === "sale" ? "Receivable" : "Payable",
        ...values.map(money),
      ]),
    )
  );
}

function drawerChoices() {
  return S.shifts
    .filter(
      (s) => !s.ended && (ownerOnly() || s.cashier__username === S.username),
    )
    .map((s) => [s.id, "#" + s.id + " · " + s.cashier__username]);
}
function periodCommand(key, arg) {
  switch (key) {
    case "compareClose":
      externalReview();
      break;
    case "runComparison":
      runComparison().catch((e) => {
        if ($("#comparison")) $("#comparison").textContent = e.message;
      });
      break;
    case "comparisonCSV":
      download($("#comparison"));
      break;
    case "drawerTransfer":
      checkpoints.open("funds", "drawer");
      break;
    case "runPeriod": {
      const inputs = $$(".reviewFilters input");
      if (inputs.slice(0, 5).some((i) => !i.reportValidity())) break;
      const [start, end, threshold, size, seed] = inputs.map((t) => t.value);
      if (start > end || end > S.today || !Number.isInteger(+size)) {
        toast("Check dates and sample size.");
        break;
      }
      rangeFrom = start;
      rangeTo = end;
      Object.assign(periodOptions, { materiality: threshold, size, seed });
      render();
      break;
    }
    case "settleCommission": {
      const r = periodData?.commissions?.[arg];
      if (
        !r ||
        r.rate !== $("[name=commission]").value ||
        r.start !== $("[name=startReview]").value ||
        r.end !== $("[name=endReview]").value
      ) {
        toast("Run the checks and recalculate first.");
        break;
      }
      financialForm(
        "Pay sales commission",
        "commission",
        ["start", "end", "operator", "rate"]
          .map((k) => hidden(k, r[k]))
          .join("") +
          '<p class="full">' +
          esc(r.operator) +
          " · " +
          esc(r.start) +
          " to " +
          esc(r.end) +
          " · " +
          esc(r.rate) +
          "% of NPR " +
          fmt(r.v) +
          ". Verify withholding and any amounts already paid through payroll.</p>" +
          todayField() +
          cashField() +
          select("account", "Expense ledger", accounts("Expense")) +
          input(
            "amount",
            "Gross commission (NPR)",
            (r.amount / 100).toFixed(2),
            "number",
            "readonly",
          ) +
          tdsField(),
        "Post expense",
      );
      break;
    }
    case "commissionCalc": {
      const el = $("[name=commission]");
      if (!el.reportValidity()) break;
      periodOptions.commission = el.value;
      $("#periodBody").innerHTML = tradingReport();
      checkpoints.savePlace();
      icons();
      break;
    }
    case "lastMonth":
      rangeFrom = month(S.today, -1);
      rangeTo = shift(month(S.today), -1);
      render();
      break;
    case "periodWorkbook":
      location.assign(
        "/api/v1/companies/" +
          S.company.id +
          "/workpapers/?" +
          new URLSearchParams({ start: rangeFrom, end: rangeTo }),
      );
      break;
    case "periodStage":
      stagePeriod(arg);
      break;
    case "savedPeriod":
      api({ ...periodParams(), id: arg, action: "period_history" })
        .then((r) =>
          show(
            "Saved review · " + r.start + " to " + r.end,
            checklist(r) + periodCases(r),
            true,
          ),
        )
        .catch((e) => toast(e.message));
      break;
    case "restorePeriod": {
      const r = periodData.files.find((f) => f.id == arg);
      Object.assign(periodOptions, {
        size: String(r.size),
        seed: r.seed,
        materiality: (r.materiality / 100).toFixed(2),
      });
      render();
      break;
    }
    case "openReview":
      reviewOffset = 0;
      reviewSearch = "";
      reviewMode = "Open";
      rangeFrom = S.docs.at(-1)?.day || S.fy;
      go("review");
      break;
    case "balancePreview":
      balancePreview(arg).catch((e) => toast(e.message));
      break;
    case "withholdingSlip":
      withholdingSlip(S.d[arg]);
      break;
    case "financeTab":
      page = "finance";
      tab = arg;
      modal.close();
      render();
      break;
    default:
      return false;
  }
  return true;
}
document.addEventListener("change", (e) => {
  if (
    e.target.name !== "username" ||
    e.target.form?.dataset.type !== "permissions"
  )
    return;
  const m = S.members.find((x) => x.user__username === e.target.value);
  if (!m) return;
  const rights = {
    journal: "Post journals",
    journal_review: "Approve journals",
    funds: "Transfer funds",
    clear: "Manual clearance",
    reversal: "Direct reversals",
    payment: "Payment vouchers",
    tax_payment: "Tax settlement",
    statement: "Import statement",
    voucher_review: "Review vouchers",
    period_decision: "Prepare periods",
    confirm_balance: "Record confirmations",
    open_shift: "Open register",
  };
  e.target.form.elements.requests_only.value = m.access.ledger_projects?.length
    ? "department"
    : m.access.requests_only
      ? "yes"
      : "no";
  e.target.form.elements.department.value = m.access.department || "";
  for (const box of $$("#projectScope input"))
    box.checked = m.access.ledger_projects?.includes(+box.value) || false;
  permissionFields(e.target.form);
  $("#postingRights").innerHTML =
    "<h3>Restrict actions</h3>" +
    Object.entries(rights)
      .map(
        ([k, v]) =>
          '<label class="restrictAction"><input type="checkbox" value="' +
          k +
          '" ' +
          (m.access.denied?.includes(k) ? "checked" : "") +
          ">" +
          v +
          "</label>",
      )
      .join("");
});

function drawerForm() {
  financeDialog(
    "funds",
    hidden("purpose", "Transfer") +
      input("day", "Transfer date", S.today, "text", "readonly") +
      select("drawer", "Register", drawerChoices()) +
      cashField("cash", "From") +
      cashField("destination", "To") +
      amountField("amount") +
      memoField(false),
    "Transfer",
  );
}

function externalReview() {
  show(
    "Compare external figures",
    "<p>" +
      esc(S.company.name) +
      " · " +
      esc(rangeFrom) +
      " to " +
      esc(rangeTo) +
      '</p><p>Use independently prepared NPR figures. Enter zero for unused controls.</p><div class="fields"><label>Closing balances in CSV<input id="trialFile" type="file" accept=".csv"><a href="/static/trial.csv" download>Trial balance template</a></label><label>VAT, TDS and salaries in CSV<input id="controlsFile" type="file" accept=".csv"><a href="/static/controls.csv" download>Controls template</a></label></div><div class="bar">' +
      button("Compare", "runComparison", "list-checks", "primary") +
      '</div><div id="comparison" aria-live="polite"></div>',
    true,
  );
}
async function runComparison() {
  const box = $("#comparison");
  const files = [$("#trialFile").files[0], $("#controlsFile").files[0]];
  if (files.some((f) => !f || f.size > 1500000))
    throw Error("Choose both CSV files up to 1.5 MB each.");
  box.textContent = "Comparing…";
  const [trial, controls] = await Promise.all(files.map((f) => f.text()));
  const result = await api({
    action: "compare_close",
    start: rangeFrom,
    end: rangeTo,
    trial,
    controls,
  });
  if (!box.isConnected) return;
  box.innerHTML =
    '<div class="bar">' +
    (result.differences
      ? badge(result.differences + " differences", "red")
      : badge("All figures match")) +
    button("CSV", "comparisonCSV", "download") +
    "</div>" +
    table(
      ["Type", "Reference", "External", "Khata", "Difference"],
      result.rows.map(([t, k, a, b, v]) => [
        "",
        esc(t),
        esc(k),
        money(a),
        money(b),
        v ? badge(fmt(v), "red") : money(v),
      ]),
    );
  icons();
}
