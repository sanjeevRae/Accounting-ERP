"use strict";
// A draft keeps the same request key across a browser crash, retry or lost response.
const checkpoints = (() => {
  const queued = new Map();
  const drafts = new Map(),
    pending = new Map();
  const labels = {
    ...controlForms,
    ...kinds,
    ...extraTitles,
    schedule: financeTitles.schedule,
    party: "Contact",
    product: "Item",
    edit_product: "Edit item",
    employee: "Employee",
    budget: "Budget",
    account: "Account",
  };
  // Use the server's role-specific allowlist for both capture and recovery.
  let supported = new Set();
  const uuid = /^[\da-f]{8}-[\da-f]{4}-[\da-f]{4}-[\da-f]{4}-[\da-f]{12}$/;
  let prefix = "",
    key,
    ready = false,
    last = "",
    notice = "",
    restoring = false;
  const locationState = () => ({
    page,
    tab,
    period,
    rangeFrom,
    rangeTo,
    account,
    bookItem,
    bookWarehouse,
    voucherKind,
    periodOptions,
    reviewMode,
    reviewSearch,
    partyFilter,
    pinned,
    recentDocs,
    compact: document.body.classList.contains("compact"),
    filter: $("#filter")?.value || "",
  });
  let filterTimer;
  function savePlace() {
    if (!ready || restoring || !S.company) return;
    const place = locationState(),
      json = JSON.stringify(place);
    if (last === json) return;
    last = json;
    mirror("place", place);
    api({ action: "location", location: place, scope: S.scope }).catch(() => {
      last = "";
    });
  }
  function setPlace(p) {
    if (!p || !Object.hasOwn(pages, p.page)) return;
    page = p.page;
    if (reviewModes.includes(p.reviewMode)) reviewMode = p.reviewMode;
    if (typeof p.reviewSearch === "string")
      reviewSearch = p.reviewSearch.slice(0, 100);
    if (p.periodOptions)
      for (const key of Object.keys(periodOptions))
        if (typeof p.periodOptions[key] === "string")
          periodOptions[key] = p.periodOptions[key].slice(0, 48);
    if (Array.isArray(p.pinned))
      pinned = p.pinned
        .filter((k) => S.accounts.some((a) => a.code === k))
        .slice(0, 10);
    if (Array.isArray(p.recentDocs))
      recentDocs = p.recentDocs
        .filter((id) => Number.isInteger(id) && S.d[id])
        .slice(0, 5);
    document.body.classList.toggle("compact", p.compact === true);
    tab = typeof p.tab === "string" ? p.tab : "";
    if (["3", "6", "12"].includes(p.period)) period = p.period;
    if (S.accounts.some((a) => a.code === p.account)) account = p.account;
    if (S.p[p.partyFilter]) partyFilter = p.partyFilter;
    if (S.items.some((i) => i.id == p.bookItem)) bookItem = String(p.bookItem);
    if (S.warehouses.includes(p.bookWarehouse)) bookWarehouse = p.bookWarehouse;
    if (Object.hasOwn(kinds, p.voucherKind)) voucherKind = p.voucherKind;
    if (
      /^\d{4}-\d\d-\d\d$/.test(p.rangeFrom) &&
      /^\d{4}-\d\d-\d\d$/.test(p.rangeTo)
    ) {
      rangeFrom = p.rangeFrom;
      rangeTo = p.rangeTo;
    }
    render();
    if ($("#filter") && p.filter) {
      $("#filter").value = p.filter;
      $("#filter").dispatchEvent(new Event("input", { bubbles: true }));
    }
  }
  async function mirror(id, value) {
    if (!key) return;
    try {
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const bytes = new TextEncoder().encode(JSON.stringify(value));
      const encrypted = await crypto.subtle.encrypt(
        { name: "AES-GCM", iv },
        key,
        bytes,
      );
      if (
        id === "place"
          ? last !== JSON.stringify(value)
          : drafts.get(id) !== value
      )
        return;
      const blob = new Blob([iv, encrypted]);
      const data = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = reject;
        reader.readAsDataURL(blob);
      });
      if (
        id === "place"
          ? last === JSON.stringify(value)
          : drafts.get(id) === value
      ) {
        localStorage.setItem(prefix + id, data.split(",")[1]);
        return true;
      }
    } catch {
      key = null;
    }
  }
  async function local(id) {
    const value = localStorage.getItem(prefix + id);
    if (!value) return;
    const raw = Uint8Array.from(atob(value), (c) => c.charCodeAt(0));
    return JSON.parse(
      new TextDecoder().decode(
        await crypto.subtle.decrypt(
          { name: "AES-GCM", iv: raw.slice(0, 12) },
          key,
          raw.slice(12),
        ),
      ),
    );
  }
  function count() {
    const el = $("#drafts");
    if (el)
      el.textContent =
        "Drafts" +
        (drafts.size ? " (" + drafts.size + ")" : "") +
        (queued.size ? " · " + queued.size + " queued" : "");
  }
  function forget(id) {
    clearTimeout(pending.get(id));
    pending.delete(id);
    queued.delete(id);
    drafts.delete(id);
    try {
      localStorage.removeItem(prefix + id);
    } catch {}
    count();
  }
  function status(d, text) {
    if (drafts.get(d.key) !== d) return;
    const box = modal.querySelector("form");
    if (box?.dataset.key === d.key && box.querySelector(".saving"))
      box.querySelector(".saving").textContent = text;
  }
  async function sync(d) {
    if (drafts.get(d.key) === d) pending.delete(d.key);
    if (drafts.get(d.key) !== d) return;
    try {
      const res = await api({
        action: "checkpoint",
        scope: S.scope,
        key: d.key,
        draft: d,
      });
      if (res.done) {
        forget(d.key);
        return;
      }
      status(
        d,
        res.saved ? "Draft saved" : "Newer edits exist. Reload to check.",
      );
      return res.saved;
    } catch {
      status(
        d,
        key
          ? "Sync failed · keep this browser"
          : "Save failed · retry before leaving",
      );
    }
  }
  function capture() {
    const f = modal.querySelector("form");
    if (
      !ready ||
      restoring ||
      !modal.open ||
      !f ||
      !S.company ||
      !supported.has(f.dataset.type) ||
      !Object.hasOwn(labels, f.dataset.type)
    )
      return;
    f.dataset.key ||= crypto.randomUUID();
    const id = f.dataset.key;
    const fields = Object.fromEntries(
      [...f.querySelectorAll("[name]")]
        .filter(
          (el) =>
            !el.closest(".line") &&
            !["hidden", "file", "password"].includes(el.type),
        )
        .map((el) => [el.name, el.value]),
    );
    const d = {
      key: id,
      kind: f.dataset.type,
      id: f.dataset.source || "",
      fields,
      ...(f.dataset.type === "edit_product"
        ? { itemRevision: f.elements.revision.value }
        : {}),
      ...(f.dataset.type === "count"
        ? { expectedQty: f.elements.expected_qty.value }
        : {}),
      rows: rows(),
      place: locationState(),
      revision: Math.max(Date.now(), (drafts.get(id)?.revision || 0) + 1),
    };
    drafts.set(id, d);
    count();
    if (!f.querySelector(".saving"))
      f.querySelector("footer").insertAdjacentHTML(
        "afterbegin",
        '<small class="saving" role="status"></small>',
      );
    status(d, "Saving…");
    mirror(id, d);
    clearTimeout(pending.get(id));
    pending.set(
      id,
      setTimeout(() => sync(d), 260),
    );
  }
  // Only an explicit submit in this tab authorizes automatic replay.
  // Restarts recover the encrypted draft for manual review.
  async function queueSale(form, data) {
    const id = form.dataset.key,
      d = drafts.get(id);
    if (
      !d ||
      !(await mirror(id, d)) ||
      drafts.get(id) !== d ||
      !form.isConnected
    )
      throw Error("Cannot confirm device storage. Keep this bill open.");
    clearTimeout(pending.get(id));
    pending.delete(id);
    const shift = S.shifts.find(
      (s) => !s.ended && s.cashier__username === S.username,
    );
    queued.set(id, {
      ...data,
      key: id,
      action: "pos",
      cid: S.company.id,
      queued_scope: S.scope,
      queued_shift: shift?.id || 0,
    });
    modal.close();
    count();
    toast("Queued on this device · keep this tab open");
    if (navigator.onLine) flushSales();
  }
  let flushing = false;
  async function flushSales() {
    if (flushing || !queued.size) return;
    flushing = true;
    let posted = 0,
      error = "";
    try {
      for (const [id, payload] of [...queued]) {
        if (!queued.has(id)) continue;
        sending(id);
        try {
          await api(payload);
          sending(id, true);
          forget(id);
          posted++;
        } catch (e) {
          queued.delete(id);
          error = e.message;
          const d = drafts.get(id);
          if (d) sync(d);
        }
      }
      if (posted) await refresh();
    } catch (e) {
      error = e.message;
    } finally {
      flushing = false;
      count();
      if (modal.open && modal.querySelector(".draftrow")) list();
      toast(
        posted +
          " offline sale(s) posted" +
          (error ? " · Check Drafts and Billing · " + error : ""),
      );
    }
  }
  async function hold() {
    capture();
    const f = modal.querySelector("form");
    const d = drafts.get(f?.dataset.key);
    if (!d) return;
    clearTimeout(pending.get(d.key));
    if ((await sync(d)) && drafts.get(d.key) === d && f.isConnected) {
      modal.close();
      toast("Saved in Drafts");
    }
  }
  function list() {
    const sorted = [...drafts.values()].sort((a, b) => b.revision - a.revision);
    show(
      "Unfinished work",
      `<p>Drafts have no accounting impact. Review the current figures before posting.</p>${sorted.map((d) => `<div class="draftrow"><div><b>${esc(labels[d.kind])}</b><small>${esc(d.fields.memo || d.fields.name || S.p[d.fields.party]?.name || "")} · ${new Date(d.revision).toLocaleString()}</small></div>${queued.has(d.key) ? badge("Queued", "blue") : button("Resume", "resume:" + d.key, "", "primary") + button("Discard", "discard:" + d.key, "", "bare")}</div>`).join("") || "<p>All caught up.</p>"}`,
    );
  }
  function restoreFields(parent, values) {
    for (const el of parent.querySelectorAll("[name]")) {
      if (
        el.type === "hidden" ||
        el.type === "file" ||
        !Object.hasOwn(values, el.name)
      )
        continue;
      el.value = values[el.name];
    }
  }
  async function handle(action, id) {
    if (action === "drafts") return list();
    if (!drafts.has(id)) return;
    try {
      if (action === "discard") {
        if (!confirm("Permanently discard this unposted draft?")) return;
        await api({ action: "discard", scope: S.scope, key: id });
        forget(id);
        list();
        return;
      }
      const check = await api({
        action: "check_draft",
        scope: S.scope,
        key: id,
      });
      if (check.done) {
        forget(id);
        await refresh();
        list();
        return;
      }
      const d = drafts.get(id);
      restoring = true;
      setPlace(d.place);
      open(d.kind, d.id || undefined);
      const f = modal.querySelector("form");
      if (!f) return;
      f.dataset.key = d.key;
      if (d.kind === "pos")
        for (const k of Object.keys(d.fields))
          if (/^extraAccount\d+$/.test(k)) addTender(k.slice(12));
      restoreFields(f, d.fields);
      if (d.kind === "edit_product") f.elements.revision.value = d.itemRevision;
      if (d.kind === "produce") {
        outputTracking(f);
        restoreFields(f, d.fields);
      }
      if (d.kind === "count") {
        updateCount(f);
        restoreFields(f, d.fields);
        if (d.expectedQty != null)
          f.elements.expected_qty.value = d.expectedQty;
      }
      financeFields();
      if (f.elements.use_attendance) attendanceTotal(f);
      if (["receipt", "payment"].includes(d.kind)) {
        allocations();
        for (const row of $$(".line")) {
          const saved = d.rows.find(
            (r) => r.invoice === row.querySelector("[name=invoice]").value,
          );
          if (saved) restoreFields(row, saved);
        }
      } else if ($("#lines")) {
        $("#lines").replaceChildren();
        for (const row of d.rows) {
          addLine();
          const line = $("#lines").lastElementChild;
          restoreFields(line, row);
          trackingInputs(line);
          restoreFields(line, row);
        }
      }
      calculate();
      f.querySelector("footer").insertAdjacentHTML(
        "afterbegin",
        '<small class="saving">Recovered · review before posting</small>',
      );
    } catch (e) {
      show("Unable to recover draft", "<p>" + esc(e.message) + "</p>");
    } finally {
      restoring = false;
    }
  }
  function open(kind, id) {
    form(kind, id);
    const f = modal.querySelector("form");
    if (f && id) f.dataset.source = id;
  }
  function valid(d) {
    return (
      d &&
      uuid.test(d.key) &&
      Object.hasOwn(labels, d.kind) &&
      supported.has(d.kind) &&
      (!d.id ||
        /^\d+$/.test(d.id) ||
        (d.kind === "funds" && d.id === "drawer")) &&
      Array.isArray(d.rows) &&
      d.fields
    );
  }
  // The acknowledgement may be lost even when the transaction has committed.
  // Keep its opaque request ID separate from the editable draft.
  function sending(id, confirmed = false) {
    if (!prefix || (!confirmed && !drafts.has(id))) return;
    try {
      if (confirmed) localStorage.removeItem(prefix + "sent." + id);
      else localStorage.setItem(prefix + "sent." + id, "1");
    } catch {}
  }
  async function boot() {
    if (!S.company) return;
    ready = false;
    prefix = "khata.v1." + S.scope + ".";
    supported = new Set(S.draftKinds);
    drafts.clear();
    for (const d of S.drafts.filter(valid)) drafts.set(d.key, d);
    let place = S.workspace;
    try {
      for (const name of Object.keys(localStorage).filter((n) =>
        n.startsWith(prefix + "sent."),
      )) {
        const id = name.slice((prefix + "sent.").length);
        if (!uuid.test(id)) continue;
        const result = await api({
          action: "check_draft",
          scope: S.scope,
          key: id,
        });
        if (result.done) {
          forget(id);
          if (result.doc)
            notice =
              "Already posted · " +
              (S.d[result.doc]?.number || "see transactions");
        }
        sending(id, true);
      }
      const bytes = Uint8Array.from(
        atob(S.deviceKey.replaceAll("-", "+").replaceAll("_", "/")),
        (c) => c.charCodeAt(0),
      );
      key = await crypto.subtle.importKey("raw", bytes, "AES-GCM", false, [
        "encrypt",
        "decrypt",
      ]);
      place = (await local("place")) || place;
      for (const k of Object.keys(localStorage).filter(
        (k) => k.startsWith(prefix) && uuid.test(k.slice(prefix.length)),
      )) {
        const id = k.slice(prefix.length);
        const d = await local(id);
        if (!valid(d) || d.key !== id || drafts.get(id)?.revision >= d.revision)
          continue;
        const check = await api({
          action: "check_draft",
          scope: S.scope,
          key: id,
        });
        if (check.done) {
          forget(id);
          if (check.doc)
            notice =
              "Already posted · " +
              (S.d[check.doc]?.number || "see transactions");
          continue;
        }
        drafts.set(id, d);
        sync(d);
      }
    } catch {
      notice = "Device recovery unavailable. Check server save status.";
    }
    setPlace(place);
    ready = true;
    count();
    savePlace();
    if (drafts.size) list();
    if (notice) toast(notice);
  }
  document.addEventListener("input", (event) => {
    if (event.target.closest("dialog form")) capture();
    else if (event.target.id === "filter") {
      clearTimeout(filterTimer);
      filterTimer = setTimeout(savePlace, 400);
    }
  });
  document.addEventListener("click", (e) => {
    if (e.target.closest('[data-go="remove"],[data-go="add"]')) capture();
  });
  window.addEventListener("online", () => {
    drafts.forEach((d) => {
      if (!queued.has(d.key)) sync(d);
    });
    flushSales();
  });
  window.addEventListener("pagehide", () => {
    for (const id of pending.keys()) {
      const d = drafts.get(id);
      if (d) sync(d);
    }
  });
  return {
    queueSale,
    hold,
    boot,
    handle,
    forget,
    open,
    savePlace,
    count,
    capture,
    sending,
  };
})();
