"use strict";

async function migrationWizard(saved = null) {
  const cid = S.company.id,
    owner = ownerOnly();
  const request = (action, fields = {}) => api({ action, cid, ...fields });
  const schema = await request("import_schema");
  const labels = {
    accounts: [
      "Additional accounts",
      "New codes only. Use Asset, Liability, Equity, Income or Expense. For cash or bank assets, enter cash or bank under book.",
    ],
    contacts: [
      "Customers & suppliers",
      "Use customer or supplier under kind. PAN must be nine digits if supplied. A blank credit limit means unlimited.",
    ],
    items: [
      "Items & services",
      "Use yes or no for stock. For taxable use yes, no (exempt) or zero (zero-rated). Price is the selling price. Optional tracking for stock is none, batch or serial.",
    ],
    warehouses: [
      "Warehouses",
      "Main already exists. Add other locations here.",
    ],
    bills: [
      "Unpaid invoices & bills",
      "Use the exact contact name, original reference, due date (YYYY-MM-DD) and unpaid NPR amount. Customer invoices debit 1100. Supplier bills credit 2000.",
    ],
    advances: [
      "Unapplied advances",
      "Enter positive unused amounts. Customer deposits credit 2400 and supplier prepayments debit 1400.",
    ],
    stock: [
      "Stock by location",
      "Enter quantity and total carrying value per SKU and warehouse. Split tracked items by lot, with one unit per serial. Optional manufactured and expiry dates use YYYY-MM-DD. Include the full value in 1200.",
    ],
    assets: [
      "Fixed assets",
      "Enter acquisition date (YYYY-MM-DD), original cost, past depreciation, residual value and remaining months. Include 1500 and 1510 in the trial balance.",
    ],
    balances: [
      "Opening trial balance",
      "Use Khata account codes, one nonzero balance per code. Include all balance sheet and control totals. Omit 3300. Close income and expenses in the source first.",
    ],
  };
  const sources = [
    "Spreadsheet",
    "Tally 7.2",
    "Tally ERP 9",
    "TallyPrime",
    "BUSY",
    "Marg ERP 9",
    "Swastik",
    "Tigg",
    "Other",
  ];
  const group = (key) => `<details data-sheet="${key}">
    <summary>${labels[key][0]}<small></small></summary>
    <p>${labels[key][1]}</p>
    <input type="file" accept=".csv,.tsv,.txt,.xlsx${key === "contacts" ? ",.xml" : ""}" aria-label="${labels[key][0]}">
    <button type="button" class="link" data-template>Download template</button>
    <button type="button" class="link" data-clear>Clear</button>
    <div data-map></div>
    ${key === "balances" ? '<button type="button" data-step="ledgers">Match ledgers</button><div id="ledgerMapping"></div>' : ""}
  </details>`;
  show(
    owner ? "Import data" : "Review import",
    `<section class="migration">
    <div id="fileStep">
    <h3>1 · Select exports for ${esc(S.company.name)}</h3>
    <p>Use one values-only XLSX, UTF-8 CSV or TSV per section. For Tally contacts you can also select ledger master XML. Use AD dates and NPR. Choose your source before selecting files to suggest matching headings.</p>
    <div class="fields"><label>Source${choose("importSource", Object.fromEntries(sources.map((s) => [s, s])), sources[0])}</label>
    <label>Cutover date<input type="date" id="importDay" value="${S.today}" max="${S.today}"></label></div>
    <h3>New records</h3>${Object.keys(labels).slice(0, 4).map(group).join("")}
    <h3>Financial opening</h3>
    <p>Use a company without vouchers or locks. Supply a complete trial balance with any supporting files. Register history stays in the source system.</p>
    ${Object.keys(labels).slice(4).map(group).join("")}
    <details><summary>Look up Khata account codes</summary>${table(
      ["Code", "Account", "Class"],
      S.accounts.map((a) => ["", esc(a.code), esc(a.name), esc(a.kind)]),
    )}</details>
    <p>Up to 5,000 data rows and 1.5 MB combined. Save an encrypted checkpoint to resume your files and mappings for seven days. Unsaved selections are cleared on close.</p>
    <footer>${button("Migration center", "historyImport")}<button type="button" data-step="save">Save checkpoint</button><button type="button" data-step="preview" class="primary">Preview import</button></footer>
    </div>
    <div id="reviewStep" hidden></div>
    <div class="error" role="alert"></div>
    </section>`,
    true,
  );
  const root = modal.querySelector(".migration"),
    error = root.querySelector(".error");
  modal.addEventListener("close", () => root.remove(), { once: true });
  const first = $("#fileStep"),
    review = $("#reviewStep");
  const sheets = {};
  let preview, payload, key, submission;
  function fail(e) {
    error.textContent = e.message;
    error.scrollIntoView({ block: "nearest" });
  }
  function map(box, sheet) {
    const required = schema[sheet][0].split(" ");
    const { headers, sample, mapping, warning } = sheets[sheet];
    const fields = schema[sheet].join(" ").trim().split(" ");
    const area = box.querySelector("[data-map]");
    area.innerHTML = `${warning ? '<div class="notice">' + esc(warning) + "</div>" : ""}<div class="fields">${fields
      .map(
        (k) =>
          `<label>${esc(k)}${required.includes(k) ? " *" : ""}<select data-field="${k}">
       <option value="">Choose column</option>${headers.map((h) => `<option value="${esc(h)}" ${mapping[k] === h ? "selected" : ""}>${esc(h)}</option>`).join("")}
       </select><small></small></label>`,
      )
      .join("")}</div><div data-unused></div>`;
    const update = () => {
      if (sheet === "balances") $("#ledgerMapping").replaceChildren();
      const selected = [];
      for (const el of area.querySelectorAll("select")) {
        if (el.value) selected.push(el.value);
        el.nextElementSibling.textContent =
          sample[headers.indexOf(el.value)] || "";
      }
      const skip = headers.filter((h) => !selected.includes(h));
      area.querySelector("[data-unused]").innerHTML = skip.length
        ? `<label><span><input type="checkbox"> Ignore these columns · ${skip.map(esc).join(", ")}</span></label>`
        : "";
    };
    area.onchange = (e) => {
      if (e.target.matches("select")) update();
    };
    update();
  }
  for (const box of root.querySelectorAll("[data-sheet]")) {
    const sheet = box.dataset.sheet,
      input = box.querySelector("input");
    const status = box.querySelector("summary small");
    const reset = () => {
      if (sheet === "balances") $("#ledgerMapping").replaceChildren();
      status.textContent = "";
      delete sheets[sheet];
      box.querySelector("[data-map]").replaceChildren();
    };
    box.querySelector("[data-clear]").onclick = () => {
      input.value = "";
      reset();
    };
    box.querySelector("[data-template]").onclick = () => {
      const a = document.createElement("a");
      const csv = schema[sheet].join(" ").trim().split(" ").join(",") + "\r\n";
      a.download = sheet + ".csv";
      a.href = URL.createObjectURL(
        new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8" }),
      );
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    };
    input.onchange = async () => {
      reset();
      error.textContent = "";
      const file = input.files[0];
      if (!file) return;
      status.textContent = "Reading…";
      try {
        if (file.size > 1500000) throw Error("Use a file up to 1.5 MB.");
        const bytes = new Uint8Array(await file.arrayBuffer());
        const format = file.name.split(".").pop().toLowerCase();
        let source;
        if (["xml", "xlsx"].includes(format)) {
          let binary = "";
          for (let i = 0; i < bytes.length; i += 16384)
            binary += String.fromCharCode(...bytes.subarray(i, i + 16384));
          source = { format, encoded: btoa(binary) };
        } else {
          source = {
            text: new TextDecoder("utf-8", { fatal: true }).decode(bytes),
          };
        }
        const result = await request("import_columns", {
          sheet,
          source: $("#importSource").value,
          ...source,
        });
        if (input.files[0] !== file) return;
        sheets[sheet] = { text: source.text, ...result };
        map(box, sheet);
        status.textContent = file.name;
      } catch (e) {
        if (input.files[0] !== file) return;
        status.textContent = "Check file";
        fail(e);
      }
    };
  }
  if (saved) {
    // Avoid accepting a preview of a partial checkpoint while ledger requests are pending.
    first.hidden = true;
    const loading = document.createElement("p");
    loading.setAttribute("role", "status");
    loading.textContent = "Restoring files and ledger mappings…";
    first.before(loading);
    try {
      $("#importDay").value = saved.day;
      $("#importSource").value = saved.source;
      for (const [sheet, f] of Object.entries(saved.files)) {
        if (!Object.hasOwn(labels, sheet)) continue;
        const box = root.querySelector('[data-sheet="' + sheet + '"]');
        const info = await request("import_columns", {
          sheet,
          text: f.text,
          source: saved.source,
        });
        if (!root.isConnected) return;
        sheets[sheet] = { ...info, ...f };
        map(box, sheet);
        const skip = box.querySelector("input[type=checkbox]");
        if (skip) skip.checked = !!f.ignore?.length;
        box.querySelector("summary small").textContent = "Recovered";
        if (sheet === "balances" && f.ledgers) await matchLedgers(f);
        if (!root.isConnected) return;
      }
      first.hidden = false;
    } catch (e) {
      fail(e);
      return;
    } finally {
      loading.remove();
    }
  }
  function collect(checkpoint = false) {
    const files = {};
    for (const box of root.querySelectorAll("[data-sheet]")) {
      const sheet = box.dataset.sheet;
      if (!box.querySelector("input").files.length && !sheets[sheet]) continue;
      if (!sheets[sheet]) throw Error("Check the file for " + labels[sheet][0]);
      const { headers, text, warning } = sheets[sheet];
      const mapping = Object.fromEntries(
        [...box.querySelectorAll("select")]
          .filter((el) => el.value)
          .map((el) => [el.dataset.field, el.value]),
      );
      const ignore = headers.filter((h) => !Object.values(mapping).includes(h));
      if (
        !checkpoint &&
        ignore.length &&
        !box.querySelector("input[type=checkbox]")?.checked
      )
        throw Error("Review unused columns in " + labels[sheet][0]);
      files[sheet] = {
        text,
        mapping,
        ignore:
          checkpoint && !box.querySelector("input[type=checkbox]")?.checked
            ? []
            : ignore,
        warning: warning || "",
      };
      if (sheet === "balances") {
        const ledgers = $$("[data-ledger]").filter(
          (el) => el.value && el.value !== el.dataset.ledger,
        );
        if (ledgers.length)
          files[sheet].ledgers = Object.fromEntries(
            ledgers.map((el) => [el.dataset.ledger, el.value]),
          );
      }
    }
    if (!Object.keys(files).length) throw Error("Select a data file first.");
    return {
      files,
      day: $("#importDay").value,
      source: $("#importSource").value,
    };
  }
  function summary(result) {
    const { counts, balances, vouchers, total, digest, samples } = result;
    return `<h3>2 · Check ${esc(S.company.name)} · ${esc(result.day)}</h3>
      <div class="notice">${esc(result.source)} · ${sum(Object.values(counts))} source rows · ${vouchers} vouchers · ${digest.slice(0, 12)}<br>No changes have been saved.</div>
      ${Object.values(payload.files)
        .filter((f) => f.warning)
        .map((f) => "<p>" + esc(f.warning) + "</p>")
        .join("")}
      ${Object.entries(samples)
        .map(
          ([
            name,
            rows,
          ]) => `<details><summary>${labels[name][0]} · ${counts[name]}</summary><p>First ${rows.length} rows</p>
        ${table(
          Object.keys(rows[0]).map(esc),
          rows.map((row) => ["", ...Object.values(row).map(esc)]),
        )}</details>`,
        )
        .join("")}
      ${
        vouchers
          ? `<h3>Opening trial balance · NPR</h3>
        ${table(["Code", "Account", "Debit", "Credit"], [...balances.map(([code, name, value]) => ["", esc(code), esc(name), ...drcr(value)]), ["", "", "Total", money(total), money(total)]])}
        <p>Control totals match. Opening offset is zero. Check your original reports, references and backup before posting.</p>`
          : ""
      }
      ${owner && result.review ? '<label>Approval code from the reviewing accountant<input id="approval" autocomplete="off"></label><p>Ask the accountant to preview and approve identical files, source, dates and mappings.</p>' : ""}
      <footer><button type="button" data-step="back">Back to files</button>
      ${owner || result.review ? `<button type="button" class="primary" data-step="post">${owner ? "Confirm import" : "Approve import"}</button>` : ""}</footer>`;
  }
  root.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-step]");
    if (!b || b.disabled) return;
    error.textContent = "";
    b.disabled = true;
    try {
      if (b.dataset.step === "back") {
        review.hidden = true;
        first.hidden = false;
      } else if (b.dataset.step === "save") {
        const snapshot = collect(true);
        const result = await request("import_save", {
          payload: snapshot,
          source: snapshot.source,
          mode: "draft",
          key: crypto.randomUUID(),
        });
        toast("Checkpoint #" + result.id + " saved in Migration center");
      } else if (b.dataset.step === "ledgers") {
        const { files } = collect();
        if (!files.balances)
          throw Error("Select an opening trial balance first.");
        await matchLedgers(files.balances);
      } else if (b.dataset.step === "preview") {
        payload = collect();
        preview = await request("import_preview", payload);
        key = crypto.randomUUID();
        submission = null;
        review.innerHTML = summary(preview);
        first.hidden = true;
        review.hidden = false;
      } else if (!owner) {
        const { ticket } = await request("import_approve", {
          ...payload,
          reviewed: preview.digest,
        });
        review.innerHTML = `<h3>Approved · ${preview.digest.slice(0, 12)}</h3><p>Give the owner this code for the reviewed files. It expires in 30 minutes.</p><textarea readonly rows="4">${esc(ticket)}</textarea>`;
      } else {
        submission = {
          ...payload,
          key,
          ticket: preview.ticket,
          approval: $("#approval")?.value.trim() || "",
        };
        const { migration: r } = await request("import_commit", submission);
        review.innerHTML = `<h3>Import complete</h3><div class="notice">${esc(r.source)} · ${esc(r.day)} · ${sum(Object.values(r.counts))} rows · ${r.vouchers} vouchers<br>Receipt ${esc(r.digest.slice(0, 12))}</div><footer>${r.vouchers ? button("Compare balances", "openingReport:" + r.digest) : ""}${button("Done", "close", "", "primary")}</footer>`;
        await refresh();
      }
      if (root.isConnected && b.dataset.step !== "ledgers") modal.scrollTop = 0;
    } catch (e) {
      fail(e);
    } finally {
      b.disabled = false;
    }
  });
  async function matchLedgers(file) {
    const { ledgers, suggestions } = await request("import_ledgers", {
      files: { balances: file },
    });
    const targets = S.accounts.filter(
      (a) =>
        ["Asset", "Liability", "Equity"].includes(a.kind) && a.code !== "3300",
    );
    if (!root.isConnected) return;
    const unique = [...new Set(ledgers)];
    $("#ledgerMapping").innerHTML =
      `<p>Enter the Khata code beside each source ledger. Multiple same-side balances can share a code. Check suggested matches against your chart.</p>
          <datalist id="accountCodes">${targets.map((a) => `<option value="${esc(a.code)}">${esc(a.name)}</option>`).join("")}</datalist>
          <div class="fields">${unique.map((k) => `<label>${esc(k)}<input data-ledger="${esc(k)}" list="accountCodes" value="${esc((Object.hasOwn(file.ledgers || {}, k) ? file.ledgers[k] : suggestions[k]) || "")}" placeholder="Khata code"></label>`).join("")}</div>`;
  }
}

function historyImport() {
  const columns =
    "id day kind total vat party due cash warehouse pricing memo sku qty price discount account debit credit against amount lot manufactured expiry".split(
      " ",
    );
  const template = columns.join(",") + "\n";
  show(
    "Import voucher history",
    '<p>Use a chronological CSV after your opening balances. Match existing contact names, SKUs and ledger codes. Repeat the first eleven columns per voucher. Supply NPR totals including VAT and a VAT amount, even when zero.</p><p>Up to 100 vouchers and 500 lines. Supported kinds include sale, purchase, pos, receipt, payment and journal. Use the original invoice ID in against for settlements.</p><a download="history.csv" href="data:text/csv;charset=utf-8,' +
      encodeURIComponent(template) +
      '">Download template</a><p><input type="file" accept=".csv,.tsv" id="historyFile"></p><div id="historyReview"></div><div class="error" role="alert"></div>',
    true,
  );
  const file = $("#historyFile"),
    area = $("#historyReview"),
    err = modal.querySelector(".error");
  file.onchange = async () => {
    const current = file.files[0];
    area.replaceChildren();
    err.textContent = "";
    if (!current) return;
    try {
      if (current.size > 1500000) throw Error("Choose a file up to 1.5 MB.");
      const text = await current.text();
      const report = await api({ action: "history_preview", text });
      if (!area.isConnected || file.files[0] !== current) return;
      const owner = ownerOnly();
      area.innerHTML =
        table(
          ["Original", "Khata", "Date", "Total", "VAT"],
          report.vouchers.map(([ref, num, day, total, vat]) => [
            "",
            esc(ref),
            num,
            day,
            money(total),
            money(vat),
          ]),
        ) +
        table(
          ["Ledger code", "Net debit (credit negative)"],
          report.movements.map((r) => ["", esc(r.account__code), money(r.net)]),
        ) +
        (owner && report.review
          ? input("approval", "Accountant approval code")
          : "") +
        (owner || report.review
          ? '<footer><button type="button" class="primary" id="historyApply">' +
            (owner ? "Import reviewed vouchers" : "Generate approval code") +
            "</button></footer>"
          : "");
      const apply = $("#historyApply"),
        key = crypto.randomUUID();
      if (!apply) return;
      apply.onclick = async () => {
        file.disabled = apply.disabled = true;
        err.textContent = "";
        try {
          if (!owner) {
            const approved = await api({
              action: "history_approve",
              text,
              reviewed: report.digest,
            });
            area.innerHTML =
              "<p>Share this approval code with the owner. It expires in 30 minutes.</p><textarea readonly></textarea>";
            area.querySelector("textarea").value = approved.ticket;
            return;
          }
          await api({
            action: "history_commit",
            key,
            text,
            ticket: report.ticket,
            approval: area.querySelector("[name=approval]")?.value.trim() || "",
          });
          await refresh();
          if (area.isConnected) modal.close();
          toast("Imported " + report.vouchers.length + " vouchers");
        } catch (e) {
          err.textContent = e.message;
          file.disabled = apply.disabled = false;
        }
      };
    } catch (e) {
      err.textContent = e.message;
    }
  };
}
