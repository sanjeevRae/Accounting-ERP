"use strict";

function comparisonTable(headers, rows) {
  const name = new Map(S.accounts.map((a) => [a.code, a.name]));
  return (
    "<p>All figures in NPR. Credits are negative.</p>" +
    table(
      ["Ledger", ...headers],
      rows.map(([code, ...ns]) => [
        "",
        esc(code + " · " + (name.get(code) || "")),
        ...ns.map((n) => (n === null ? "N/A" : money(n))),
      ]),
    )
  );
}
async function openingReport(digest) {
  const report = await api({ action: "opening_report", digest });
  const message = report.reversed
    ? report.reversed + " voucher(s) reversed"
    : !report.available
      ? "This earlier import has no source totals on file."
      : report.matches
        ? "All posted opening balances match the reviewed export."
        : "Opening totals differ. Check the original export and ledger.";
  show(
    "Opening comparison · " + esc(digest.slice(0, 12)),
    '<section class="migration"><p class="notice">' +
      esc(message) +
      "</p>" +
      comparisonTable(
        ["Source", "Imported", "Difference", "Current"],
        report.rows.map(([k, expected, actual, current]) => [
          k,
          report.available ? expected : null,
          actual,
          report.available ? actual - expected : null,
          current,
        ]),
      ) +
      "<p>Current balances include later activity. Opening reversals preserve original entries and master records.</p>" +
      (report.eligible
        ? '<label>Reason for reversal<input id="undoReason" maxlength=200></label><footer><button id="undoOpening">Reverse financial opening</button></footer>'
        : "<p>Reversal is available only for the latest untouched opening in unlocked books.</p>") +
      '<div class="error" role="alert"></div></section>',
    true,
  );
  const undo = $("#undoOpening");
  if (!undo) return;
  const key = crypto.randomUUID();
  undo.onclick = async () => {
    const memo = $("#undoReason").value.trim();
    if (!memo) return toast("Enter the reason for reversal.");
    if (
      !confirm(
        "Reverse the entire opening for " +
          S.company.name +
          "? This creates reversing vouchers. Accounts, contacts, items and warehouses will remain.",
      )
    )
      return;
    undo.disabled = true;
    try {
      await api({ action: "opening_undo", memo, digest, key });
      await refresh();
      await openingReport(digest);
    } catch (e) {
      toast(e.message);
      undo.disabled = false;
    }
  };
}

async function readImportFile(file) {
  if (!file || file.size > 1500000) throw Error("Choose a file up to 1.5 MB.");
  const bytes = new Uint8Array(await file.arrayBuffer()),
    format = file.name.split(".").pop().toLowerCase();
  if (["xml", "xlsx"].includes(format)) {
    let binary = "";
    for (let i = 0; i < bytes.length; i += 16384)
      binary += String.fromCharCode(...bytes.subarray(i, i + 16384));
    return { format, encoded: btoa(binary) };
  }
  return { text: new TextDecoder("utf-8", { fatal: true }).decode(bytes) };
}
const historyColumns =
  "id,day,kind,total,vat,party,due,cash,warehouse,pricing,memo,sku,qty,price,discount,account,debit,credit,against,amount,lot,manufactured,expiry,tds,destination,purpose,offset,life,residual,advance,currency,fx_rate,actual";
async function importCenter() {
  const { jobs } = await api({ action: "import_queue" });
  const upload = ownerOnly()
    ? `<details open><summary>Import voucher history</summary>
 <p>Use chronological NPR transactions after your opening date. Match customers by exact name and items by SKU. Use one unique ID per voucher. Up to 5,000 lines per file.</p>
 <div class="fields"><label>Source${choose("historySource", Object.fromEntries(["Spreadsheet", "Tally 7.2", "Tally ERP 9", "TallyPrime", "BUSY", "Marg ERP 9", "Swastik", "Tigg", "Other"].map((x) => [x, x])), "Spreadsheet")}</label>
 <label>History · CSV, TSV, XLSX or Tally XML<input type="file" id="historyUpload" accept=".csv,.tsv,.xlsx,.xml"></label>
 <label>Source closing trial balance · optional CSV or TSV<input type="file" id="closingUpload" accept=".csv,.tsv"></label></div>
 <p>Use code, debit and credit for all nonzero closing balances, including income and expenses. A difference blocks posting. Close all registers and pause other posting until migration is finished.</p>
 <a download="voucher-history.csv" href="data:text/csv;charset=utf-8,${encodeURIComponent(historyColumns + "\n")}">Download history template</a> · <a download="closing.csv" href="data:text/csv;charset=utf-8,code%2Cdebit%2Ccredit%0A">Download closing template</a>
 <details><summary>Supported voucher types</summary><p>Sale, purchase, POS, payment, receipt, journal, advance, apply, credit, debit, expense, writeoff, funds, tax_payment, asset, depreciation, disposal and transfer. For Tally XML use simple item sales, purchases, journals, contra, receipts and payments. Confirm references, quantities, payment terms and taxes in the preview.</p></details>
 <footer><button id="queueHistory" class="primary">Check history</button></footer></details>`
    : "";
  show(
    "Migration center",
    `<section class="migration">
 <div class="actions">${button("Opening balances & records", "migrate", "upload")}${button("Small CSV import", "quickHistory")}${button("Refresh", "historyImport")}</div>
 <p>Start with a backup and a private test company. Choose either opening balances or earlier voucher history for the same period to avoid double counting.</p>
 ${upload}<div class="error" role="alert"></div>
 <h3>Checkpoints and imports</h3><p>Unfinished files expire after seven days of inactivity. Completed batches remain in the books.</p>
 ${table(
   ["Job", "Source", "Type", "State", "Batches", ""],
   jobs.map((j) => [
     "",
     j.id,
     esc(j.source),
     esc(j.mode),
     badge(j.state),
     j.done + " / " + j.total,
     '<button data-job="' +
       j.id +
       '">' +
       (j.mode === "draft" ? "Resume" : "Review") +
       "</button>",
   ]),
 )}
 </section>`,
    true,
  );
  const root = modal.querySelector(".migration");
  for (const btn of root.querySelectorAll("[data-job]"))
    btn.onclick = () =>
      importProgress(btn.dataset.job).catch((e) => toast(e.message));
  const submit = $("#queueHistory");
  if (!submit) return;
  let key = crypto.randomUUID();
  root.onchange = () => {
    key = crypto.randomUUID();
  };
  submit.onclick = async () => {
    const source = $("#historySource").value,
      history = $("#historyUpload").files[0],
      closing = $("#closingUpload").files[0];
    const error = root.querySelector(".error");
    submit.disabled = true;
    error.textContent = "";
    try {
      const data = await readImportFile(history);
      const text = closing ? (await readImportFile(closing)).text : "";
      if (closing && !text)
        throw Error("Choose a non-empty closing CSV or TSV.");
      if (!root.isConnected) return;
      const run = await api({
        action: "import_save",
        mode: "history",
        source,
        key,
        ...data,
        closing: text,
      });
      if (root.isConnected) await importProgress(run.id);
    } catch (e) {
      error.textContent = e.message;
      submit.disabled = false;
    }
  };
}
function exportComparison(job) {
  const lines = [
    ["Account", "Before NPR", "Projected NPR", "Source NPR", "Difference NPR"],
    ...job.report.accounts.map(([code, old, projected, source]) => [
      code,
      ...[
        old,
        projected,
        source,
        source === null ? null : projected - source,
      ].map((n) => (n === null ? "" : (n / 100).toFixed(2))),
    ]),
  ];
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([lines.map((r) => r.join(",")).join("\r\n")], {
      type: "text/csv",
    }),
  );
  a.download = "comparison-" + job.id + ".csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
async function importProgress(id) {
  show(
    "Migration #" + Number(id),
    '<section class="migration" id="jobDetail" aria-live="polite">Loading…</section>',
    true,
  );
  const root = $("#jobDetail");
  let timer;
  const active = () => root.isConnected && modal.open;
  async function draw() {
    if (!active()) return;
    const job = await api({ action: "import_status", id });
    if (!active()) return;
    const { state, report: r, done, total, mode } = job;
    const own = job.owner === S.username;
    const option = (label, op, style = "") =>
      '<button type="button" class="' +
      style +
      '" data-job-action="' +
      op +
      '">' +
      label +
      "</button>";
    const actions = [button("All imports", "historyImport")];
    const auto = ["running", "checking"].includes(state);
    let body =
      "<h3>" +
      esc(job.source) +
      " · " +
      esc(job.owner) +
      '</h3><div class="notice">' +
      esc(state) +
      " · " +
      esc(job.digest.slice(0, 12)) +
      "</div>";
    if (mode === "draft") {
      body +=
        "<p>Your files and column selections are saved. Recheck all mappings before posting.</p>";
      actions.push(option("Resume opening", "restore", "primary"));
    } else {
      body +=
        '<progress max="' +
        total +
        '" value="' +
        done +
        '"></progress><p>' +
        done +
        " of " +
        total +
        " batches posted.</p>";
      if (auto)
        body +=
          "<p>Processing in the background. You can close this window. If progress stops, check that the imports worker is running.</p>";
      if (state === "running") actions.push(option("Pause", "pause"));
      if (own && auto && (state === "running" || total === 1))
        actions.push(option("Process next step", "step"));
      if (r.vouchers) {
        body +=
          "<p>" +
          r.vouchers.length +
          " vouchers · " +
          (r.compared
            ? r.matches
              ? "All source closing balances match."
              : "Source differences found. Posting is blocked."
            : "No independent closing trial balance supplied. Verify every projected balance manually.") +
          "</p>";
        body += comparisonTable(
          ["Before", "Projected", "Source", "Difference"],
          r.accounts.map(([k, a, b, s]) => [
            k,
            a,
            b,
            s,
            s === null ? null : b - s,
          ]),
        );
        body += option("Download comparison", "export");
        body +=
          '<details><summary>Review voucher references</summary><div id="reviewVouchers"></div></details>';
        if (["review", "paused", "mismatch"].includes(state))
          body +=
            '<details><summary>Inspect converted lines and ledger mappings</summary><div id="mappedHistory"></div></details>';
        if (r.review)
          body +=
            "<p>" +
            (job.approved
              ? "Reviewed by a separate accountant."
              : "Independent accountant approval required.") +
            "</p>";
        if (
          own &&
          ["review", "paused", "failed"].includes(state) &&
          r.matches &&
          (!r.review || job.approved)
        )
          actions.push(
            option(
              done ? "Resume posting" : "Post reviewed history",
              "start",
              "primary",
            ),
          );
        if (!own && state === "review" && r.review)
          actions.push(option("Approve history", "sign", "primary"));
      }
      if (own && !done && ["review", "failed", "mismatch"].includes(state))
        actions.push(option("Recheck", "retry"));
    }
    if (own && !["running", "complete"].includes(state))
      actions.push(option("Discard files", "discard"));
    root.innerHTML =
      body +
      '<div role="alert" class="error">' +
      esc(job.error) +
      "</div><footer>" +
      actions.join("") +
      "</footer>";
    const page = $("#reviewVouchers");
    if (page) {
      const renderPage = (start) => {
        page.innerHTML =
          table(
            ["Original", "Khata", "Day", "Gross", "VAT"],
            r.vouchers
              .slice(start, start + 50)
              .map(([ref, num, day, amount, vat]) => [
                "",
                esc(ref),
                esc(num),
                day,
                money(amount),
                money(vat),
              ]),
          ) +
          (start > 0 ? "<button data-earlier>Previous</button>" : "") +
          (start + 50 < r.vouchers.length
            ? "<button data-later>Next</button>"
            : "");
        const prev = page.querySelector("[data-earlier]"),
          next = page.querySelector("[data-later]");
        if (prev) prev.onclick = () => renderPage(start - 50);
        if (next) next.onclick = () => renderPage(start + 50);
      };
      renderPage(0);
    }
    const mapped = $("#mappedHistory");
    if (mapped) {
      const panel = mapped.closest("details");
      async function batch(n) {
        try {
          const { rows } = await api({ action: "import_lines", id, batch: n });
          if (!mapped.isConnected) return;
          const keys = Object.keys(rows[0]).filter((k) =>
            rows.some((r) => r[k]),
          );
          mapped.innerHTML =
            "<p>Batch " +
            (n + 1) +
            " of " +
            total +
            "</p>" +
            table(
              keys.map(esc),
              rows.map((r) => ["", ...keys.map((k) => esc(r[k]))]),
            ) +
            (n > 0 ? "<button data-previous>Previous batch</button>" : "") +
            (n + 1 < total ? "<button data-next>Next batch</button>" : "");
          const prev = mapped.querySelector("[data-previous]"),
            next = mapped.querySelector("[data-next]");
          if (prev) prev.onclick = () => batch(n - 1);
          if (next) next.onclick = () => batch(n + 1);
        } catch (e) {
          mapped.textContent = e.message;
        }
      }
      panel.ontoggle = () => {
        if (panel.open && !mapped.childElementCount) batch(0);
      };
    }
    if (state === "complete") await refresh();
    for (const b of root.querySelectorAll("[data-job-action]"))
      b.onclick = async () => {
        const op = b.dataset.jobAction;
        if (op === "export") return exportComparison(job);
        if (
          op === "discard" &&
          !confirm(
            "Discard saved files? This does not reverse posted vouchers.",
          )
        )
          return;
        if (
          op === "start" &&
          !confirm(
            "Post reviewed history to " +
              S.company.name +
              "? Completed batches will stay posted if interrupted.",
          )
        )
          return;
        clearTimeout(timer);
        b.disabled = true;
        try {
          const result = await api({
            action: "import_" + op,
            id,
            revision: r.revision,
          });
          if (!active()) return;
          if (op === "restore") return await migrationWizard(result.payload);
          if (op === "discard") return await importCenter();
          await draw();
        } catch (e) {
          root.querySelector(".error").textContent = e.message;
          b.disabled = false;
        }
      };
    if (auto && active())
      timer = setTimeout(() => draw().catch((e) => toast(e.message)), 3000);
  }
  await draw();
}
