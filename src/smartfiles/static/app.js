"use strict";

const byId = (id) => document.getElementById(id);
const labels = {
  plan: ["Organization plan", "Choose a folder and review where each file would go."],
  duplicates: ["Duplicates", "Inspect files with matching contents in the selected folder."],
  activity: ["Run history", "Review files moved, skipped, or left for inspection."],
};
const reasons = {
  destination_exists: "Destination already exists",
  planned_target_collision: "Multiple files share this destination",
  unsafe_destination_directory: "Destination directory is unsafe",
  stale_source: "Source changed after scan",
  inspect_both_paths: "Inspect both file paths manually",
  unsupported_move: "This filesystem cannot safely move the file",
};
const statusLabel = (value) => ({
  conflict: "Conflict", ready: "Ready", moved: "Moved", failed: "Failed",
  skipped: "Skipped", ambiguous: "Inspect",
}[value] ?? value);
const pageSize = 10;
let sessionToken;
let currentPlan;
let scannedCount;
let history = [];
let page = 0;
let busy = true;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function showNotice(message = "", error = false) {
  const notice = byId("notice");
  notice.textContent = message;
  notice.hidden = !message;
  notice.classList.toggle("error", error);
  notice.setAttribute("role", error ? "alert" : "status");
}

async function api(action, body) {
  const options = body ? {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Smartfiles-Token": sessionToken },
    body: JSON.stringify(body),
  } : {};
  const response = await fetch("/api/" + action, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error ?? "Smartfiles could not complete the request.");
  return data;
}

function showView(view) {
  for (const button of document.querySelectorAll("[data-view]")) {
    const active = button.dataset.view === view;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  for (const key of Object.keys(labels)) byId(key + "-view").hidden = key !== view;
  byId("title").textContent = labels[view][0];
  byId("breadcrumb").textContent = labels[view][0];
  byId("description").textContent = labels[view][1];
  byId("review").hidden = view !== "plan";
  byId("folder-form").hidden = view === "activity";
}

function setBusy(value, message) {
  busy = value;
  byId("scan").disabled = value || !sessionToken;
  byId("scan").lastChild.textContent = " " + (message ?? "Scan folder");
  byId("root").disabled = value;
  byId("review").disabled = value || byId("root").value !== currentPlan?.root || !currentPlan?.operations.some((row) => row.status_at_plan === "ready");
  byId("export-plan").disabled = value || !currentPlan;
}

function fileRow(operation) {
  const row = element("tr");
  const source = element("td");
  const file = element("div", "file");
  const icon = element("span", "file-icon");
  icon.setAttribute("aria-hidden", "true");
  file.append(icon, element("span", "", operation.source_rel));
  file.title = operation.source_rel;
  source.append(file);
  const category = element("td");
  category.append(element("span", "category-chip " + operation.category.toLowerCase(), operation.category));
  const target = element("td");
  const path = element("span", "path", operation.target_rel);
  path.title = operation.target_rel;
  target.append(path);
  const status = element("td");
  const chip = element("span", "status-chip " + operation.status_at_plan, statusLabel(operation.status_at_plan));
  chip.title = reasons[operation.reason] ?? operation.reason;
  status.append(chip);
  row.append(source, category, target, status);
  return row;
}

function renderTable() {
  const query = byId("search").value.trim().toLowerCase();
  const category = byId("category").value;
  const status = byId("status").value;
  const rows = (currentPlan?.operations ?? []).filter((item) =>
    (!query || (item.source_rel + " " + item.target_rel).toLowerCase().includes(query)) &&
    (!category || category === item.category) && (!status || status === item.status_at_plan));
  page = Math.max(0, Math.min(page, Math.ceil(rows.length / pageSize) - 1));
  const start = page * pageSize;
  const table = byId("rows");
  table.replaceChildren(...rows.slice(start, start + pageSize).map(fileRow));
  if (!rows.length) {
    const td = element("td", "empty", currentPlan ? "No files match this view." : "Scan a folder to build a move plan.");
    td.colSpan = 4;
    const row = element("tr");
    row.append(td);
    table.append(row);
  }
  byId("row-count").textContent = rows.length ? `Showing ${start + 1}–${Math.min(start + pageSize, rows.length)} of ${rows.length} files`
    : (currentPlan ? "0 files shown" : "No scan yet");
  byId("previous").disabled = page === 0;
  byId("next").disabled = start + pageSize >= rows.length;
}

function renderDuplicates() {
  const target = byId("duplicate-list");
  const groups = currentPlan?.duplicates ?? [];
  target.replaceChildren();
  if (!groups.length) {
    target.append(element("p", "empty", currentPlan ? "No duplicate groups in this scan." : "Scan a folder to check for duplicates."));
    return;
  }
  for (const group of groups) {
    const linked = new Set(group.hard_linked_paths);
    const card = element("article", "record");
    const summary = `${group.paths.length} files · ${group.size.toLocaleString()} bytes each`;
    card.append(element("h3", "", summary),
      element("p", "", `${group.potentially_redundant_bytes.toLocaleString()} potentially redundant bytes`));
    const list = element("ul");
    for (const path of group.paths) list.append(element("li", "", linked.has(path) ? path + " (shared inode)" : path));
    const details = element("details");
    details.append(element("summary", "", "SHA-256 digest"), element("p", "", group.sha256));
    card.append(list, details);
    target.append(card);
  }
}

function scanView() {
  const operations = currentPlan?.operations ?? [];
  const groups = currentPlan?.duplicates ?? [];
  const conflicts = operations.filter((row) => row.status_at_plan === "conflict").length;
  byId("total").textContent = scannedCount ?? "—";
  byId("ready").textContent = currentPlan ? operations.length - conflicts : "—";
  byId("groups").textContent = currentPlan ? groups.length : "—";
  byId("conflicts").textContent = currentPlan ? conflicts : "—";
  byId("nav-count").textContent = groups.length;
  byId("nav-count").hidden = groups.length === 0;
  const categories = [...new Set(operations.map((item) => item.category))].sort();
  byId("category").replaceChildren(new Option("All categories", ""), ...categories.map((name) => new Option(name, name)));
  byId("search").value = "";
  byId("status").value = "";
  page = 0;
  renderTable();
  renderDuplicates();
  const errors = currentPlan?.scan_errors ?? [];
  byId("issues").hidden = !errors.length;
  byId("issue-title").textContent = `Scan issues (${errors.length})`;
  const issues = byId("issue-list");
  issues.replaceChildren();
  for (const error of errors) issues.append(element("li", "", `${error.path} · ${error.detail || error.code.replaceAll("_", " ")}`));
}

function download(data, name) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2) + "\n"], { type: "application/json" }));
  const a = element("a");
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function runMessage(report) {
  const { moved, skipped, failed, ambiguous } = report.counts;
  return [`${moved} moved`, `${skipped} skipped`, `${failed} failed`, `${ambiguous} to inspect`].join(" · ");
}

function renderHistory() {
  const target = byId("history");
  target.replaceChildren();
  if (!history.length) {
    target.append(element("p", "empty", "No apply or recovery runs in this session."));
    return;
  }
  for (const report of history) {
    const card = element("article", "record");
    const date = new Date(report.finished_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
    card.append(element("h3", "", `${report.command === "apply" ? "Apply" : "Recovery"} · ${date}`),
      element("p", "", report.root), element("p", "", runMessage(report)));
    const fatal = report.errors.find((error) => error.code === "fatal_io");
    if (fatal) card.append(element("p", "", fatal.detail));
    if (report.results.length) {
      const details = element("details");
      details.append(element("summary", "", `File outcomes (${report.results.length})`));
      details.addEventListener("toggle", () => {
        if (!details.open || details.querySelector("ul")) return;
        const list = element("ul");
        for (const row of report.results.slice(0, 100)) {
          list.append(element("li", "", `${statusLabel(row.status)} · ${row.source_rel} → ${row.target_rel} · ${row.detail || reasons[row.reason] || row.reason}`));
        }
        if (report.results.length > 100) list.append(element("li", "", "Download the report for all outcomes."));
        details.append(list);
      });
      card.append(details);
    }
    const save = element("button", "button secondary", "↓ Download report");
    save.addEventListener("click", () => download(report, `smartfiles-${report.command}-${report.run_id.slice(0, 8)}.json`));
    card.append(save);
    if (report.journal) {
      const recover = element("button", "button secondary", "Inspect journal");
      recover.addEventListener("click", () => recoverRun(report.run_id));
      card.append(recover);
    }
    target.append(card);
  }
}

async function scan() {
  if (busy || !sessionToken || !byId("root").reportValidity()) return;
  const root = byId("root").value;
  setBusy(true, "Scanning…");
  showNotice();
  currentPlan = undefined;
  scannedCount = undefined;
  scanView();
  try {
    const result = await api("scan", { root });
    currentPlan = result.plan;
    scannedCount = result.count;
    byId("root").value = result.root;
    scanView();
  } catch (error) {
    showNotice(error.message, true);
  } finally {
    setBusy(false);
  }
}

async function apply() {
  if (busy || !currentPlan || !byId("confirm-check").checked) return;
  const planId = currentPlan.plan_id;
  setBusy(true, "Applying…");
  showNotice("Applying the reviewed plan…");
  try {
    const report = await api("apply", { plan_id: planId, confirmed: true });
    currentPlan = undefined;
    scannedCount = undefined;
    scanView();
    history = [report, ...history].slice(0, 10);
    renderHistory();
    showView("activity");
    showNotice(runMessage(report), report.counts.failed > 0 || report.errors.some((error) => error.code === "fatal_io"));
  } catch (error) {
    showNotice(error.message, true);
  } finally {
    setBusy(false);
  }
}

async function recoverRun(runId) {
  if (busy) return;
  setBusy(true);
  showNotice();
  try {
    const report = await api("recover", { run_id: runId });
    history = [report, ...history].slice(0, 10);
    renderHistory();
    showNotice(`Journal inspected · ${runMessage(report)}`);
  } catch (error) {
    showNotice(error.message, true);
  } finally {
    setBusy(false);
  }
}

for (const button of document.querySelectorAll("[data-view]")) {
  button.addEventListener("click", () => showView(button.dataset.view));
}
byId("folder-form").addEventListener("submit", (event) => {
  event.preventDefault();
  scan();
});
byId("root").addEventListener("input", () => setBusy(busy));
byId("search").addEventListener("input", () => { page = 0; renderTable(); });
for (const id of ["category", "status"]) {
  byId(id).addEventListener("change", () => { page = 0; renderTable(); });
}
byId("previous").addEventListener("click", () => { page -= 1; renderTable(); });
byId("next").addEventListener("click", () => { page += 1; renderTable(); });
byId("export-plan").addEventListener("click", () => {
  if (currentPlan) download(currentPlan, `smartfiles-plan-${currentPlan.plan_id.slice(0, 8)}.json`);
});
const dialog = byId("confirm-dialog");
byId("review").addEventListener("click", () => {
  dialog.returnValue = "";
  byId("confirm-check").checked = false;
  byId("apply").disabled = true;
  const ready = currentPlan.operations.filter((row) => row.status_at_plan === "ready").length;
  const conflicts = currentPlan.operations.length - ready;
  byId("confirm-summary").textContent = `${ready} ready to move into _Organized · ${conflicts} conflicts will be skipped.`;
  dialog.showModal();
});
byId("confirm-check").addEventListener("change", (event) => { byId("apply").disabled = !event.target.checked; });
dialog.addEventListener("close", () => { if (dialog.returnValue === "apply") apply(); });

async function init() {
  setBusy(true);
  scanView();
  renderHistory();
  try {
    const session = await api("session");
    sessionToken = session.token;
    history = session.history;
    byId("root").value = session.root;
    renderHistory();
    setBusy(false);
    if (session.root && !history.length) await scan();
  } catch (error) {
    showNotice(error.message, true);
    setBusy(false);
  }
}

init();
