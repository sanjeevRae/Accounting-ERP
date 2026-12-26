"use strict";
const financialTabs = [
  "Statements",
  "Monthly",
  "Forecast",
  "Workpapers",
  "Related parties",
];
let financialState = {},
  financialData;
function parameters() {
  if (financialState.scope !== S.scope)
    financialState = {
      scope: S.scope,
      collect: "100",
      reserve: "0",
      open: false,
    };
  const p = financialState;
  if (!p.period || p.period !== rangeFrom + "/" + rangeTo) {
    p.period = rangeFrom + "/" + rangeTo;
    p.through = shift(rangeFrom, -1);
    p.prior = shift(
      p.through,
      -Math.round((date(rangeTo) - date(rangeFrom)) / 86400000),
    );
    p.before = "";
  }
  return p;
}
function financialView() {
  if (!financialTabs.includes(tab)) tab = financialTabs[0];
  const p = parameters();
  const forecast = tab === "Forecast",
    compare = tab === "Statements";
  return (
    heading(
      "Financial review",
      esc(S.company.name) + " · NPR",
      forecast
        ? ""
        : button("Last month", "lastMonth", "calendar") +
            button("FY", "fy") +
            button("Workbook", "periodWorkbook", "download"),
    ) +
    '<article class="sheet"><div class="tools"><div class="tabs">' +
    financialTabs
      .map((k) => button(k, "tab:" + k, "", tab === k ? "selected" : ""))
      .join("") +
    "</div>" +
    button("CSV", "csv", "download", "bare") +
    '</div><div id="financialFilters" class="bar reviewFilters">' +
    (forecast
      ? input(
          "collect",
          "Expected collection %",
          p.collect,
          "number",
          'max="100"',
        ) + input("reserve", "Cash reserve", p.reserve, "number")
      : input("currentStart", "From", rangeFrom, "date") +
        input("currentEnd", "Through", rangeTo, "date")) +
    (compare
      ? input("prior", "Compare from", p.prior, "date") +
        input("through", "Compare through", p.through, "date") +
        button("Prior year", "previousYear")
      : "") +
    button("Run", "financialRun", "play", "primary") +
    '</div><div class="pad" id="financialBody" aria-live="polite">Preparing report…</div></article>'
  );
}
function statementView(r) {
  const p = parameters();
  const layout = r.layouts.find((x) => x.id === p.layout);
  const cols = [
    "Ledger",
    esc(rangeFrom) + " to " + esc(rangeTo),
    esc(p.prior) + " to " + esc(p.through),
    "Change",
  ];
  const values = (a, b) => [money(a), money(b), money(a - b)];
  const section = (name, rows) => {
    const lines = rows.map((x) => [
      x.code ? "ledger:" + esc(x.code) : "",
      esc([x.group, x.code, x.name].filter(Boolean).join(" · ")),
      ...values(x.current, x.prior),
    ]);
    lines.push([
      "",
      "<strong>" + esc(name) + "</strong>",
      ...values(
        sum(rows, (x) => x.current),
        sum(rows, (x) => x.prior),
      ),
    ]);
    return table(cols, lines);
  };
  let body =
    '<div class="tools"><div class="tabs">' +
    button("Standard", "layout:0", "", !layout ? "selected" : "") +
    r.layouts
      .map((x) =>
        button(
          esc(x.name),
          "layout:" + x.id,
          "",
          layout === x ? "selected" : "",
        ),
      )
      .join("") +
    "</div>" +
    button("Design report", "designReport", "plus") +
    (layout ? button("Remove layout", "removeLayout", "trash-2") : "") +
    "</div>";
  if (layout) {
    const byCode = new Map(r.rows.map((x) => [x.code, x]));
    return (
      body +
      "<p>Natural balances by ledger. Income and expenses show activity. Other ledgers show closing balances.</p>" +
      layout.sections
        .map(([name, codes]) =>
          section(
            name,
            codes.map((k) => byCode.get(k)),
          ),
        )
        .join("")
    );
  }
  const group = (k) =>
    r.rows.filter((x) => x.kind === k && (x.current || x.prior));
  const total = (k, key) => sum(group(k), (x) => x[key]);
  const net = (k) => total("Income", k) - total("Expense", k);
  const gap = (k) =>
    total("Asset", k) - total("Liability", k) - total("Equity", k);
  const summary = (name, fn) =>
    table(cols, [
      [
        "",
        "<strong>" + name + "</strong>",
        ...values(fn("current"), fn("prior")),
      ],
    ]);
  return (
    body +
    sectionTitle("Profit and loss · period activity") +
    section("Income", group("Income")) +
    section("Expenses", group("Expense")) +
    summary("Net profit", net) +
    sectionTitle("Balance sheet · at each period end") +
    section("Assets", group("Asset")) +
    section("Liabilities", group("Liability")) +
    section("Equity", group("Equity")) +
    summary("Balance difference", gap)
  );
}
function forecastView(r) {
  return (
    sectionTitle("Cash and bank today · NPR " + fmt(r.opening)) +
    "<p>Open invoices, bills and scheduled term loan payments by due date. Week one includes overdue amounts. Other future cash movements are excluded.</p>" +
    table(
      [
        "Week ending",
        "Due in",
        "Expected in",
        "Bills",
        "Loans",
        "Closing cash",
        "Above reserve",
      ],
      r.rows.map(([d, a, b, c, l, v, h]) => [
        "",
        esc(d),
        money(a),
        money(b),
        money(c),
        money(l),
        money(v),
        h < 0 ? badge(fmt(h), "red") : money(h),
      ]),
    ) +
    "<p>After 13 weeks · Receivable " +
    fmt(r.later[0]) +
    " · Payable " +
    fmt(r.later[1]) +
    " · Loans " +
    fmt(r.later[2]) +
    "</p>"
  );
}
function workpaperView(r) {
  const p = parameters();
  return (
    '<div class="tools">' +
    button(
      p.open ? "Selected period" : "All open through end",
      "togglePapers",
      "list",
    ) +
    (p.open
      ? ""
      : (S.role === "Accountant"
          ? ""
          : button("Request evidence", "paper:Request") +
            button("Raise finding", "paper:Finding")) +
        button("Statement note", "paper:Note")) +
    "</div>" +
    sectionTitle(
      p.open
        ? "Open through " + esc(rangeTo)
        : esc(rangeFrom) + " to " + esc(rangeTo),
    ) +
    table(
      ["File", "Type", "Author", "Reference", "Note", "Action"],
      r.rows.flatMap((x) =>
        x.history.map((h, i) => [
          "",
          i
            ? ""
            : "#" +
              x.id +
              "<br>" +
              esc(x.end) +
              (x.due
                ? "<br>" +
                  badge(
                    "Due " + x.due,
                    x.due < S.today && x.state !== "Resolved" ? "red" : "",
                  )
                : ""),
          badge(h.kind),
          esc(h.user) + "<br>" + esc(h.date.slice(0, 10)),
          esc(h.code || h.contact) +
            (h.document
              ? button(esc(h.voucher), "doc:" + h.document, "", "link")
              : ""),
          '<div class="paperText">' + esc(h.note) + "</div>",
          i === x.history.length - 1
            ? x.actions
                .map((a) => button(a, "paperUpdate:" + a + "." + x.id))
                .join("")
            : "",
        ]),
      ),
    ) +
    (p.before ? button("First page", "papersBefore:") : "") +
    (r.more ? button("Older records", "papersBefore:" + r.more) : "")
  );
}
async function loadInsights() {
  const box = $("#financialBody");
  financialData = null;
  try {
    const r = await api({
      ...parameters(),
      action: "insights",
      report: tab,
      start: rangeFrom,
      end: rangeTo,
    });
    if (!box.isConnected) return;
    financialData = r;
    if (tab === "Statements") box.innerHTML = statementView(r);
    if (tab === "Monthly")
      box.innerHTML = table(
        ["Month (AD)", "Income", "Expenses", "Net profit"],
        r.rows.map(([d, a, b, n]) => [
          "",
          esc(d),
          money(a),
          money(b),
          money(n),
        ]),
      );
    if (tab === "Forecast") box.innerHTML = forecastView(r);
    if (tab === "Workpapers") box.innerHTML = workpaperView(r);
    if (tab === "Related parties")
      box.innerHTML =
        (S.role === "Auditor"
          ? ""
          : button("Declare relationship", "paper:Relationship", "plus")) +
        sectionTitle(
          "Receivables, payables and advances · declared for this period",
        ) +
        table(
          [
            "Contact",
            "Relationship",
            "Opening",
            "Debits",
            "Credits",
            "Closing",
          ],
          r.rows.map(([name, note, a, b, c, d]) => [
            "",
            esc(name),
            '<div class="paperText">' + esc(note) + "</div>",
            signedMoney(a),
            money(b),
            money(c),
            signedMoney(d),
          ]),
        );
    icons();
  } catch (e) {
    box.textContent = e.message;
  }
}
function financialForm(title, action, body, save = "Save") {
  show(
    title,
    '<form data-type="' +
      action +
      '"><div class="fields">' +
      body +
      '</div><div class="error" role="alert"></div><footer>' +
      button("Cancel", "close") +
      '<button class="primary">' +
      save +
      "</button></footer></form>",
    true,
  );
}
function paperForm(kind, root) {
  const item = root
    ? financialData.rows.find((x) => x.id === Number(root))
    : null;
  const start = item?.start || rangeFrom,
    end = item?.end || rangeTo;
  financialForm(
    esc(kind),
    "workpaper",
    hidden("kind", kind) +
      hidden("start", start) +
      hidden("end", end) +
      '<p class="full">' +
      esc(start) +
      " to " +
      esc(end) +
      (item ? " · #" + item.id : "") +
      "</p>" +
      (item ? hidden("root", root) + hidden("version", item.version) : "") +
      (["Request", "Finding"].includes(kind)
        ? input("due", "Due date", shift(S.today, 7), "date")
        : "") +
      (kind === "Relationship"
        ? select(
            "party",
            "Contact",
            S.parties.map((p) => [p.id, p.name]),
          )
        : "") +
      (kind === "Note"
        ? select(
            "code",
            "Ledger",
            S.accounts.map((a) => [a.code, a.code + " · " + a.name]),
          )
        : "") +
      input(
        "number",
        "Voucher number (optional)",
        "",
        "text",
        "maxlength=30",
        true,
      ) +
      '<label class="full">Note<textarea name="note" required maxlength="2000" rows="5"></textarea></label>',
    "Add to workpapers",
  );
}
function financialCommand(key, arg) {
  if (key === "openPapers") {
    page = "insights";
    tab = "Workpapers";
    parameters().open = true;
    financialState.before = "";
    render();
    return true;
  }
  if (page !== "insights" || !canReview()) return false;
  const p = parameters();
  switch (key) {
    case "previousYear": {
      const previous = (d) =>
        month(d, -12).slice(0, 8) +
        String(
          Math.min(+d.slice(-2), +shift(month(d, -11), -1).slice(-2)),
        ).padStart(2, "0");
      const a = $("[name=currentStart]"),
        b = $("[name=currentEnd]");
      if (a.reportValidity() && b.reportValidity()) {
        $("[name=prior]").value = previous(a.value);
        $("[name=through]").value = previous(b.value);
      }
      break;
    }
    case "financialRun": {
      const inputs = $$("#financialFilters input");
      if (inputs.some((x) => !x.reportValidity())) break;
      const v = Object.fromEntries(inputs.map((x) => [x.name, x.value]));
      if (tab === "Forecast") {
        p.collect = v.collect;
        p.reserve = v.reserve;
      } else {
        if (v.currentStart > v.currentEnd || v.currentEnd > S.today)
          return (toast("Check the reporting dates."), true);
        rangeFrom = v.currentStart;
        rangeTo = v.currentEnd;
        parameters();
        p.before = "";
        if (v.prior) {
          p.prior = v.prior;
          p.through = v.through;
        }
      }
      render();
      break;
    }
    case "layout":
      p.layout = Number(arg);
      render();
      break;
    case "designReport":
      financialForm(
        "Design report",
        "save_layout",
        input("name", "Private report name", "", "text", "maxlength=80") +
          '<label class="full">One section per line. Use one ledger type per section.<textarea name="sections" rows="4" maxlength="6000" required placeholder="Liquid assets = 1000, 1010&#10;Sales = 4000"></textarea></label><div class="full">' +
          table(
            ["Code", "Ledger", "Type"],
            S.accounts.map((x) => ["", esc(x.code), esc(x.name), esc(x.kind)]),
          ) +
          "</div>",
      );
      break;
    case "removeLayout":
      financialForm(
        "Remove private layout?",
        "delete_layout",
        hidden("layout", p.layout),
        "Remove",
      );
      break;
    case "paper":
      paperForm(arg);
      break;
    case "paperUpdate":
      paperForm(...arg.split("."));
      break;
    case "togglePapers":
      p.open = !p.open;
      p.before = "";
      render();
      break;
    case "papersBefore":
      p.before = arg;
      render();
      break;
    default:
      return false;
  }
  return true;
}
