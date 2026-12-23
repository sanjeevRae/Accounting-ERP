"use strict";
// A draft keeps the same request key across a browser crash, retry or lost response.
const checkpoints = (() => {
  const drafts = new Map(),
    pending = new Map();
  const labels = {
    ...kinds,
    ...extraTitles,
    schedule: financeTitles.schedule,
    party: "Contact",
    product: "Item",
    employee: "Employee",
    budget: "Budget",
    account: "Account",
  };
  const exclude = new Set([
    "evidence",
    "begin_mfa",
    "confirm_mfa",
    "review",
    "policy",
    "stage",
    "match",
    "unmatch",
    "reversal",
    "writeoff",
    "depreciation",
  ]);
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
    partyFilter,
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
      )
        localStorage.setItem(prefix + id, data.split(",")[1]);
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
      el.textContent = "Drafts" + (drafts.size ? " (" + drafts.size + ")" : "");
  }
  function forget(id) {
    clearTimeout(pending.get(id));
    pending.delete(id);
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
      exclude.has(f.dataset.type) ||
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
  function list() {
    const sorted = [...drafts.values()].sort((a, b) => b.revision - a.revision);
    show(
      "Unfinished work",
      `<p>Drafts have no accounting impact. Review the current figures before posting.</p>${sorted.map((d) => `<div class="draftrow"><div><b>${esc(labels[d.kind])}</b><small>${esc(d.fields.memo || d.fields.name || S.p[d.fields.party]?.name || "")} · ${new Date(d.revision).toLocaleString()}</small></div>${button("Resume", "resume:" + d.key, "", "primary")}${button("Discard", "discard:" + d.key, "", "bare")}</div>`).join("") || "<p>All caught up.</p>"}`,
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
      restoreFields(f, d.fields);
      financeFields();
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
          restoreFields($("#lines").lastElementChild, row);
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
      !exclude.has(d.kind) &&
      (!d.id || /^\d+$/.test(d.id)) &&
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
  window.addEventListener("online", () => drafts.forEach(sync));
  window.addEventListener("pagehide", () => {
    for (const id of pending.keys()) {
      const d = drafts.get(id);
      if (d) sync(d);
    }
  });
  return { boot, handle, forget, open, savePlace, count, capture, sending };
})();
