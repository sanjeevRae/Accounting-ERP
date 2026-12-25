"use strict";

const canReview = () =>
  ["Owner", "Accountant", "Auditor"].includes(S.role) &&
  !S.access.requests_only;
const reviewModes = [
  "All",
  "Open",
  "Pending",
  "Verified",
  "Missing files",
  "Journals",
  "Reversals",
  "Uncleared",
];
let reviewOffset = 0,
  reviewMode = "All",
  reviewSearch = "";
function reviewView() {
  return (
    heading(
      "Review desk",
      "Posted vouchers · NPR",
      button("Period workbook", "workpapers", "download", "primary"),
    ) +
    '<article class="sheet"><div class="bar reviewFilters">' +
    input("reviewFrom", "From", rangeFrom, "date") +
    input("reviewTo", "Through", rangeTo, "date") +
    select(
      "reviewMode",
      "Show",
      reviewModes.map((k) => [k, k]),
      reviewMode,
      "",
    ) +
    input(
      "reviewSearch",
      "Search",
      reviewSearch,
      "search",
      'maxlength="100" placeholder="Voucher, party or user"',
      true,
    ) +
    button("Apply", "reviewFilter", "search") +
    '</div><div id="reviewRows" aria-live="polite"></div></article>'
  );
}
function reviewDates() {
  const start = $("[name=reviewFrom]").value,
    end = $("[name=reviewTo]").value;
  if (!start || !end || start > end) {
    toast("Check the date range.");
    return;
  }
  return { start, end };
}
const reviewBadge = (state) =>
  badge(
    state,
    { Pending: "muted", Flagged: "red", Changed: "amber", Replied: "blue" }[
      state
    ] || "",
  );
async function loadReview() {
  const box = $("#reviewRows");
  box.innerHTML = '<div class="bar">Loading vouchers…</div>';
  try {
    const r = await api({
      action: "review_desk",
      scope: S.scope,
      start: rangeFrom,
      end: rangeTo,
      offset: reviewOffset,
      mode: reviewMode,
      search: reviewSearch,
    });
    if (!box.isConnected) return;
    if (r.rows.some((x) => !S.d[x.id])) {
      box.innerHTML =
        '<div class="bar">' +
        button("Refresh books", "refreshReview", "refresh-cw") +
        "</div>";
      icons();
      return;
    }
    box.innerHTML =
      table(
        [
          "Date",
          "Voucher",
          "Party or type",
          "Posted by",
          "NPR",
          "Evidence",
          "Status",
        ],
        r.rows.map((x) => {
          const d = S.d[x.id];
          return [
            "reviewDoc:" + d.id,
            d.day,
            esc(d.number),
            esc(S.p[d.party]?.name || kinds[d.kind]),
            esc(d.author),
            money(d.total),
            x.last_file ? icon("paperclip") : "None",
            reviewBadge(x.state),
          ];
        }),
      ) +
      '<div class="bar">' +
      (reviewOffset
        ? button("Previous", "reviewPage:" + r.previous, "chevron-left")
        : "") +
      (r.rows.length
        ? reviewOffset + 1 + " to " + (reviewOffset + r.rows.length)
        : "") +
      (r.more
        ? button(
            "Next",
            "reviewPage:" + (reviewOffset + r.rows.length),
            "chevron-right",
          )
        : "") +
      "</div>";
    icons();
  } catch (e) {
    if (box.isConnected) box.textContent = e.message;
  }
}
function historyRows(r, id) {
  return (
    r.notes
      .map(
        (n) =>
          '<div class="reviewLine"><b>' +
          esc(n.decision) +
          " · " +
          esc(n.user) +
          "</b><small>" +
          esc(n.role) +
          " · " +
          esc(n.time) +
          "</small><div>" +
          esc(n.note) +
          "</div></div>",
      )
      .join("") +
    (r.more
      ? button(
          "Older entries",
          "olderReview:" + id + ":" + r.notes.at(-1).revision,
        )
      : "")
  );
}
async function reviewDoc(id, before) {
  const d = S.d[id];
  if (!before)
    show(
      "Review · " + esc(d.number),
      '<div id="reviewLoading">Loading…</div>',
      true,
    );
  const target = before ? $("#reviewHistory") : $("#reviewLoading");
  const r = await api({ action: "review_desk", scope: S.scope, id, before });
  if (!target.isConnected || !modal.open) return;
  if (before) {
    target.querySelector("button")?.remove();
    target.insertAdjacentHTML("beforeend", historyRows(r, id));
    return;
  }
  const choices = r.choices.map((k) => [
    k,
    k === "Verify"
      ? "Verify independently"
      : k === "Flag"
        ? "Raise issue"
        : "Reply",
  ]);
  show(
    "Review · " + esc(d.number),
    '<div class="spread">' +
      reviewBadge(r.state) +
      button("View voucher", "doc:" + id, "file-text") +
      "</div><p>" +
      d.day +
      " · " +
      esc(d.author) +
      " · " +
      esc(kinds[d.kind]) +
      " · NPR " +
      fmt(d.total) +
      (r.reversed_by ? " · Reversed" : "") +
      "</p>" +
      table(
        ["Account", "Debit", "Credit"],
        d.entries.map((e) => ["", esc(S.a[e.account].name), ...drcr(e.amount)]),
      ) +
      '<div class="bar">' +
      r.files
        .map(
          (f) =>
            '<a href="/evidence/' +
            f.id +
            '/" download>' +
            esc(f.name) +
            "</a>",
        )
        .join(" ") +
      (S.write
        ? button("Attach evidence", "new:evidence:" + id, "paperclip")
        : "") +
      "</div>" +
      '<form data-type="voucher_review">' +
      hidden("id", id) +
      hidden("version", r.version) +
      '<div class="fields">' +
      select(
        "decision",
        "Action",
        choices,
        choices.length === 1 ? choices[0][0] : "",
      ) +
      '<label>Comment<input name="note" maxlength="1000" placeholder="Required for issues and replies"></label></div><div class="error" role="alert"></div><footer><button class="primary">Save review</button></footer></form><div id="reviewHistory">' +
      historyRows(r, id) +
      "</div>",
    true,
  );
}
function journalTemplates() {
  show(
    "Journal templates",
    S.journalTemplates.length
      ? table(
          ["Name", "Source", "Total NPR", ""],
          S.journalTemplates.map((t) => {
            const d = S.d[t.source_id];
            return [
              "",
              esc(t.name),
              button(esc(d.number), "doc:" + d.id, "", "link"),
              money(d.total),
              (d.reversed
                ? badge("Reversed", "amber")
                : button("Use", "duplicate:" + d.id, "copy", "primary")) +
                (ownerOnly() || S.username === t.author__username
                  ? button("Archive", "archiveTemplate:" + t.id, "", "link")
                  : ""),
            ];
          }),
        )
      : "<p>Open a posted journal and select Save template.</p>" +
          button("New journal", "new:journal", "plus"),
    true,
  );
}
function reviewAction(key, arg, id) {
  switch (key) {
    case "reviewFilter": {
      const dates = reviewDates();
      if (!dates) break;
      rangeFrom = dates.start;
      rangeTo = dates.end;
      reviewSearch = $("[name=reviewSearch]").value;
      reviewMode = $("[name=reviewMode]").value;
      reviewOffset = 0;
      render();
      break;
    }
    case "reviewPage":
      reviewOffset = Number(arg);
      render();
      break;
    case "refreshReview":
      refresh().catch((e) => toast(e.message));
      break;
    case "workpapers": {
      const dates = reviewDates();
      if (dates)
        location.assign(
          "/api/v1/companies/" +
            S.company.id +
            "/workpapers/?" +
            new URLSearchParams(dates),
        );
      break;
    }
    case "olderReview":
    case "reviewDoc":
      reviewDoc(arg, id).catch((e) => {
        if ($("#reviewLoading")) $("#reviewLoading").textContent = e.message;
        else toast(e.message);
      });
      break;
    case "journalTemplates":
      journalTemplates();
      break;
    case "saveTemplate":
      financeDialog(
        "save_template",
        hidden("id", arg) +
          input("name", "Template name", "", "text", "maxlength=80"),
        "Save",
      );
      break;
    case "archiveTemplate":
      financeDialog(
        "archive_template",
        hidden("id", arg) +
          "<p>" +
          esc(S.journalTemplates.find((t) => t.id == arg).name) +
          "</p>",
        "Archive",
      );
      break;
    case "addTender":
      addTender();
      break;
    case "removeTender":
      $("#tender" + arg).remove();
      calculate();
      checkpoints.capture();
      break;
    default:
      return false;
  }
  return true;
}
document.addEventListener("keydown", (e) => {
  if (e.target.name === "reviewSearch" && e.key === "Enter") {
    e.preventDefault();
    go("reviewFilter");
  }
});
