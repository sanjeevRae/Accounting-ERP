"use strict";
function permissionFields(form) {
  const mode = form.elements.requests_only.value;
  $("#projectScope").hidden = mode !== "department";
  $("#postingRights").hidden = mode !== "no";
  form.elements.department.required = mode === "department";
}
document.addEventListener("change", (e) => {
  if (
    e.target.form?.dataset.type === "permissions" &&
    e.target.name === "requests_only"
  )
    permissionFields(e.target.form);
});

let bookPage;
function ledgerDesk() {
  const d = S.ledgerDesk;
  const limited = !!d.department;
  $("#app").innerHTML =
    '<section class="ledgerPage">' +
    heading(
      limited ? "Department ledger" : "Quick ledger",
      esc(d.name) + (limited ? " · " + esc(d.department) : "") + " · NPR",
      (limited
        ? button("Purchase requests", "deskView:requests", "shopping-cart")
        : button("Full workspace", "deskView:full", "layout-dashboard")) +
        button("Sign out", "logout"),
    ) +
    S.companies
      .filter((c) => c.id !== d.cid)
      .map((c) => button(esc(c.name), "switch:" + c.id))
      .join("") +
    (limited
      ? '<div class="scopeNote">Included projects · ' +
        d.projects.map(esc).join(" · ") +
        "</div>"
      : "") +
    '<article class="sheet"><div class="bar">' +
    input("quickStart", "From", S.fy, "date") +
    input("quickEnd", "Through", S.today, "date") +
    button("Accounts", "quickRun", "refresh-cw", "primary") +
    (limited
      ? ""
      : input(
          "quickQuery",
          "Voucher, contact, type or memo",
          "",
          "search",
          "maxlength=100",
          true,
        ) + button("Find vouchers", "quickFind", "search")) +
    button("Page CSV", "quickCSV", "download") +
    '</div><div id="quickBody" aria-live="polite"></div></article></section>';
  icons();
  runLedger();
}
function runLedger(register = false) {
  const a = $("[name=quickStart]"),
    b = $("[name=quickEnd]");
  if (!a.reportValidity() || !b.reportValidity()) return;
  loadLedger({
    start: a.value,
    end: b.value,
    account: "",
    pages: [null],
    register,
    query: register ? $("[name=quickQuery]").value : "",
  });
}
async function loadLedger(next) {
  const box = $("#quickBody");
  if (!box) return;
  const d = S.ledgerDesk;
  bookPage = null;
  box.textContent = "Loading ledger…";
  try {
    const { start, end, through, account, pages, register, query } = next;
    const data = await api({
      action: "ledger_page",
      register,
      query,
      cid: d.cid,
      start,
      end,
      through,
      account,
      after: pages.at(-1) || undefined,
    });
    if (!box.isConnected) return;
    bookPage = {
      ...next,
      through: data.through,
      more: data.more,
      rows: data.rows,
    };
    const title = register
      ? "Vouchers · " + esc(query || "All")
      : account
        ? esc(account + " · " + next.name)
        : "Accounts with postings";
    box.innerHTML =
      '<div class="bar">' +
      (account ? button("Accounts", "quickBack", "arrow-left") : "") +
      "<b>" +
      title +
      "</b> · " +
      esc(start) +
      " to " +
      esc(end) +
      " · Page " +
      pages.length +
      (pages.length > 1
        ? button("Previous", "quickPrev", "chevron-left")
        : "") +
      (data.more ? button("Next", "quickNext", "chevron-right") : "") +
      "</div>" +
      (register
        ? table(
            [
              "Date",
              "Voucher",
              "Type",
              "Contact",
              "Memo",
              "VAT",
              "Total",
              "Status",
            ],
            data.rows.map((r) => [
              "",
              esc(r.day),
              esc(r.number),
              esc(kinds[r.kind] || r.kind),
              esc(r.party__name),
              '<div class="paperText">' + esc(r.memo) + "</div>",
              money(r.tax),
              money(r.total),
              r.reversed
                ? badge("Reversed", "amber")
                : r.reversal_of__number
                  ? "Reverses " + esc(r.reversal_of__number)
                  : "",
            ]),
          )
        : account
          ? table(
              ["Date", "Voucher", "Type", "Debit", "Credit"],
              data.rows.map(([day, no, k, v]) => [
                "",
                esc(day),
                esc(no),
                esc(kinds[k] || k),
                money(Math.max(v, 0)),
                money(Math.max(-v, 0)),
              ]),
            )
          : table(
              [
                "Code",
                "Ledger",
                "Class",
                "Opening",
                "Debit",
                "Credit",
                "Closing",
              ],
              data.rows.map((r, i) => [
                "quickAccount:" + i,
                esc(r.account__code),
                esc(r.account__name),
                esc(r.account__kind),
                signedMoney(r.opening),
                money(r.debit),
                money(-r.credit),
                signedMoney(r.balance),
              ]),
            ));
    icons();
  } catch (e) {
    box.textContent = e.message;
  }
}
function ledgerCommand(key, arg) {
  if (key === "deskView" && ["requests", "full", "ledger"].includes(arg)) {
    location.assign("/?view=" + arg);
    return true;
  }
  if (!S.ledgerDesk) return false;
  if (key === "quickRun" || key === "quickFind") {
    runLedger(key === "quickFind");
    return true;
  }
  if (!bookPage) return false;
  const p = bookPage;
  switch (key) {
    case "quickCSV":
      download($("#quickBody"));
      break;
    case "quickNext":
      if (p.more) loadLedger({ ...p, pages: [...p.pages, p.more] });
      break;
    case "quickPrev":
      if (p.pages.length > 1) loadLedger({ ...p, pages: p.pages.slice(0, -1) });
      break;
    case "quickBack":
      loadLedger({ ...p, account: "", pages: p.accounts });
      break;
    case "quickAccount": {
      const r = p.rows[+arg];
      loadLedger({
        ...p,
        account: r.account__code,
        name: r.account__name,
        accounts: p.pages,
        pages: [null],
      });
      break;
    }
    default:
      return false;
  }
  return true;
}
