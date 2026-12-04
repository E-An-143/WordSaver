const $ = (id) => document.getElementById(id);
const token = document.querySelector('meta[name="docxwash-token"]').content;
const advanced = $("advanced");
const advancedToggle = $("advanced-toggle");
const readyCount = () => state.inspection?.files.filter((file) => file.status === "ready").length ?? 0;
const state = {
  direction: "en-zh", view: "inline", busy: "",
  config: null, inspection: null, result: null,
};
const formNames = {
  encoding: "修复乱码",
  hidden_chars: "删除零宽空格等不可见字符",
  normalize_width: "全角字母和数字转半角，不间断空格转普通空格",
  punctuation: "统一标点格式",
  spacing: "调整文字中的空格",
  trim_tail: "删除段落末尾的空格",
  indent: "首行缩进 2 字符",
  blank_paragraphs: "删除多余的空白段落",
  fonts: "设置中文字体和西文字体",
  exact_line_spacing: "将固定值行距改为 1.5 倍行距",
};
const visibleChars = new Map([
  ["\u200b", "⟦零宽空格⟧"], ["\u00ad", "⟦可选连字符⟧"], ["\ufeff", "⟦零宽不间断空格⟧"],
  ["\u2060", "⟦不换行连接符⟧"], ["\u00a0", "⟦不间断空格⟧"], ["\t", "⟦制表符⟧"],
]);
const visibleText = (text) => text.replace(/[\u200b\u00ad\ufeff\u2060\u00a0\t]/g, (character) => visibleChars.get(character));
const visDelta = (text) => visibleText(text).replace(/\n/g, "↵").replace(/^ +$|^ +| +$/g, (spaces) => "␠".repeat(spaces.length));

function node(tag, className = "", text = "") {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  return element;
}

function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const use = document.createElementNS(ns, "use");
  svg.setAttribute("aria-hidden", "true");
  use.setAttribute("href", "/static/icons.svg#" + name);
  svg.append(use);
  return svg;
}

async function api(path, options = {}) {
  const { data, files, ...init } = options;
  const headers = { "X-DocxWash-Token": token };
  if (data !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch("/api/" + path, {
    ...init, headers, credentials: "same-origin",
    body: files ?? (data === undefined ? undefined : JSON.stringify(data)),
  }).catch(() => {
    throw new Error("无法连接到本机应用，请重新打开应用。");
  });
  if (response.status === 204) return null;
  const payload = await response.json().catch(() => null);
  if (!response.ok || payload === null) throw new Error(payload?.detail || "操作未完成，请重试。");
  return payload;
}

function notice(message = "", error = false) {
  $("notice").textContent = message;
  $("notice").hidden = !message;
  $("notice").classList.toggle("is-error", error);
}

function controls() {
  const disabled = Boolean(state.busy);
  const ready = readyCount();
  $("drop-zone").disabled = disabled;
  $("clear").disabled = disabled || !state.inspection;
  $("wash").disabled = disabled || !state.config || !ready;
  $("wash").classList.toggle("is-busy", state.busy === "washing");
  $("wash-label").textContent = state.busy === "washing" ? "正在整理…" : "开始整理";
  const hint = $("wash-hint");
  hint.textContent = state.busy === "inspecting" ? "正在检查文档"
    : ready ? ready + " 个文档可整理" : "";
  hint.hidden = !hint.textContent;
  $("workspace").setAttribute("aria-busy", String(Boolean(state.busy)));
}

function segments(element, select) {
  const buttons = [...element.querySelectorAll("button")];
  for (const [index, button] of buttons.entries()) {
    button.addEventListener("click", () => {
      element.dataset.selected = index;
      for (const sibling of buttons) sibling.setAttribute("aria-pressed", String(sibling === button));
      select(button.dataset.value);
    });
    button.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1
        : (index + buttons.length + (event.key === "ArrowLeft" ? -1 : 1)) % buttons.length;
      buttons[next].focus();
      buttons[next].click();
    });
  }
}

function currentRules() {
  const values = {};
  for (const control of $("rule-fields").querySelectorAll("input,select:enabled")) {
    values[control.name] = control.type === "checkbox" ? control.checked : control.value;
  }
  return values;
}

function field(name, labelText, input) {
  const row = node("div", "rule-row");
  const label = node("label", "", labelText);
  input.id = "option-" + name;
  input.name = name;
  label.htmlFor = input.id;
  row.append(label, input);
  return row;
}

function switchField(name, text, checked) {
  const row = node("div", "rule-row");
  const label = node("label", "toggle");
  const control = node("input");
  const track = node("span", "switch");
  track.setAttribute("aria-hidden", "true");
  control.type = "checkbox";
  control.name = name;
  control.checked = checked;
  control.setAttribute("role", "switch");
  label.append(node("span", "", text), control, track);
  row.append(label);
  return row;
}

function renderRules({ rules: values, font_families: fontFamilies, font_choices: fontChoices = {} }) {
  const changes = Object.entries(formNames).map(([key, label]) => switchField(key, label, values[key]));

  const markdown = node("select");
  for (const [key, label] of Object.entries({ off: "保留标记", remove: "仅删除标记", bold: "删除标记并加粗" })) {
    markdown.add(new Option(label, key));
  }
  markdown.value = values.markdown;
  const markdownField = field("markdown", "标题和加粗标记（", markdown);
  markdownField.querySelector("label").append(
    node("span", "rule-example", "# 标题"), "、", node("span", "rule-example", "**文字**"), "）",
  );
  changes.splice(3, 0, markdownField);

  const fontControls = [];
  for (const [key, label] of Object.entries({ east_asia_font: "中文字体", western_font: "西文字体" })) {
    const control = node("select");
    if (!values[key]) {
      const placeholder = new Option(fontFamilies.length ? "选择本机字体" : "未找到本机字体", "");
      placeholder.disabled = true;
      control.add(placeholder);
    }
    for (const family of fontChoices[key] ?? fontFamilies) control.add(new Option(family, family));
    control.required = true;
    control.value = values[key];
    fontControls.push(control);
    changes.push(field(key, label, control));
  }
  const fields = $("rule-fields");
  fields.replaceChildren(...changes);
  const fontSwitch = fields.querySelector('input[name="fonts"]');
  fontSwitch.disabled = !fontFamilies.length;
  const updateFonts = () => {
    for (const control of fontControls) control.disabled = !fontSwitch.checked;
  };
  fontSwitch.addEventListener("change", updateFonts);
  updateFonts();
}

function warning(text, isError = false) {
  const banner = node("div", "warning-box" + (isError ? " is-error" : ""));
  banner.append(icon("warning"), node("span", "", text));
  return banner;
}

function renderInspection() {
  const files = state.inspection?.files ?? [];
  $("inspection").hidden = !files.length;
  $("file-count").hidden = !files.length;
  $("file-count").textContent = "已导入 " + readyCount() + " / " + files.length + " 个文档";
  $("drop-title").textContent = files.length ? "拖放新文档以替换当前文档" : "拖放 Word 文档到这里";
  $("choose-label").textContent = files.length ? "替换文件" : "选择文件";

  $("inspection").replaceChildren(...files.map((file) => {
    const healthy = file.status === "ready";
    const card = node("article", "file-card animate" + (healthy ? "" : " error"));
    const head = node("div", "file-card-top");
    const format = healthy ? (file.converted ? "已转换为 .docx" : ".docx") : "无法导入";
    head.append(icon(healthy ? "check" : "warning"), node("strong", "filename", file.filename), node("span", "file-meta", format));
    card.append(head);
    if (!healthy) {
      card.append(warning(file.error, true));
      return card;
    }
    const counts = file.counts;
    const stats = [counts.paragraphs + " 个段落"];
    for (const [key, label] of Object.entries({ tables: "个表格", headers: "个页眉", footers: "个页脚" })) {
      if (counts[key]) stats.push(counts[key] + " " + label);
    }
    if (counts.exact_spacing) stats.push(counts.exact_spacing + " 个段落使用固定值行距");
    card.append(node("p", "file-stats", stats.join(" · ")));
    for (const item of file.warnings) card.append(warning(item.message));
    return card;
  }));
}

function diffCard(change) {
  const card = node("article", "change animate");
  const head = node("div", "change-head");
  head.append(node("h4", "", change.location));
  for (const rule of change.rules) head.append(node("span", "rule-tag", rule.label));
  card.append(head);
  if (state.view === "inline" && change.diff.length) {
    const delta = node("p", "delta");
    for (const edit of change.diff) {
      const tag = edit.type === "add" ? "ins" : edit.type === "remove" ? "del" : "span";
      delta.append(node(tag, "", edit.type === "equal" ? visibleText(edit.text) : visDelta(edit.text)));
    }
    card.append(delta);
  }
  if (state.view === "side") {
    const panes = node("div", "compare-rows");
    for (const [label, value] of [["整理前", change.before], ["整理后", change.after]]) {
      const pane = node("div", "compare-pane");
      pane.append(node("strong", "", label), node("p", "", visibleText(value) || "（空）"));
      panes.append(pane);
    }
    card.append(panes);
  }
  for (const detail of change.details) card.append(node("p", "change-note", detail));
  if (change.excerpt) card.append(node("p", "change-note", "仅显示段落开头。"));
  return card;
}

function renderResults(keepOpen = false) {
  const result = state.result;
  const root = $("diff-reports");
  const open = keepOpen ? new Set([...root.querySelectorAll("details[open]")].map((item) => item.dataset.index)) : null;
  $("result-empty").hidden = Boolean(result);
  $("result-content").hidden = !result;
  $("export-actions").hidden = !result;
  root.replaceChildren();
  if (!result) {
    $("export-link").removeAttribute("href");
    $("report-link").removeAttribute("href");
    return;
  }
  const endpoint = "/api/download/" + result.job_id;
  $("export-link").href = endpoint;
  $("report-link").href = endpoint + "?kind=report";
  $("export-label").textContent = result.filename.endsWith(".zip") ? "导出 ZIP 压缩包" : "导出 Word 文档";
  const changes = result.files.reduce((sum, file) => sum + (file.changed ?? 0), 0);
  const alerts = result.files.reduce((sum, file) => sum + (file.warning_count ?? Number(Boolean(file.error))), 0);
  $("result-count").textContent = changes + " 个段落已更改 · " + alerts + " 条提示";
  for (const [index, file] of result.files.entries()) {
    const section = node("details", "result-group animate");
    section.dataset.index = String(index);
    section.open = open ? open.has(String(index)) : index === 0 || Boolean(file.error);
    const summary = node("summary");
    summary.append(icon("chevron"), node("span", "filename", file.filename),
      node("span", "file-meta", file.error ? "无法整理" : file.changed + " 个段落已更改"));
    const body = node("div", "result-group-body");
    if (file.error) {
      body.append(warning(file.error, true));
    } else {
      for (const item of file.warnings) body.append(warning(item.location + " · " + item.message));
      if (file.changes.length) {
        const grid = node("div", "change-grid");
        grid.append(...file.changes.map(diffCard));
        body.append(grid);
      } else {
        body.append(node("p", "field-hint", "本次未更改此文档。"));
      }
      if (file.omitted_changes) body.append(node("p", "change-note", "另有 " + file.omitted_changes + " 个已更改的段落未显示。"));
      if (file.omitted_warnings) body.append(node("p", "change-note", "另有 " + file.omitted_warnings + " 条提示未显示。"));
    }
    section.append(summary, body);
    root.append(section);
  }
}

async function importFiles(list) {
  if (state.busy || !list.length) return;
  const files = [...list];
  const maximum = state.config?.max_files ?? 12;
  if (files.length > maximum) {
    notice("每次最多导入 " + maximum + " 个文档。", true);
    return;
  }
  const total = files.reduce((sum, file) => sum + file.size, 0);
  if (total > (state.config?.max_upload_bytes ?? 72 * 1024 ** 2)) {
    notice("每次导入的文件总大小不能超过 72 MB。", true);
    return;
  }
  const form = new FormData();
  for (const file of files) form.append("files", file, file.name);
  advanced.hidePopover();
  state.busy = "inspecting";
  controls();
  notice("正在检查 " + files.length + " 个文档…");
  try {
    state.inspection = await api("inspect", { method: "POST", files: form });
    state.result = null;
    renderInspection();
    renderResults();
    notice();
  } catch (error) {
    notice(error.message || "无法导入文档，请重试。", true);
  } finally {
    state.busy = "";
    controls();
  }
}

async function wash() {
  if (!readyCount() || state.busy) return;
  const invalid = $("rule-fields").querySelector(":invalid");
  if (invalid) {
    advanced.showPopover();
    invalid.reportValidity();
    return;
  }
  const chosen = currentRules();
  advanced.hidePopover();
  state.busy = "washing";
  controls();
  notice("正在整理文档…");
  try {
    state.result = await api("wash", {
      method: "POST",
      data: { inspection_id: state.inspection.inspection_id, direction: state.direction, rules: chosen },
    });
    renderResults();
    notice();
    $("results-title").focus({ preventScroll: true });
    $("results").scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
  } catch (error) {
    notice(error.message || "无法整理文档，请重试。", true);
  } finally {
    state.busy = "";
    controls();
  }
}

async function cleanup() {
  if (state.busy) return;
  advanced.hidePopover();
  state.busy = "cleaning";
  controls();
  try {
    await api("cleanup", { method: "POST", data: { close: false } });
    state.inspection = state.result = null;
    renderInspection();
    renderResults();
    notice("已清除临时文件。");
  } catch (error) {
    notice(error.message || "无法清除临时文件，请重试。", true);
  } finally {
    state.busy = "";
    controls();
  }
}

segments($("directions"), (chosen) => { state.direction = chosen; });
segments($("views"), (chosen) => { state.view = chosen; renderResults(true); });

function positionAdvanced() {
  const anchor = advancedToggle.getBoundingClientRect();
  const { clientWidth, clientHeight } = document.documentElement;
  const margin = 8;
  const gap = 6;
  const heightLimit = 540;
  const belowTop = Math.max(margin, anchor.bottom + gap);
  const aboveBottom = Math.min(clientHeight - margin, anchor.top - gap);
  const below = clientHeight - margin - belowTop;
  const above = aboveBottom - margin;
  const belowAnchor = below >= heightLimit || below >= above;
  const width = Math.min(anchor.width, clientWidth - 2 * margin);
  const left = Math.max(margin, Math.min(anchor.left, clientWidth - width - margin));

  advanced.style.left = `${left}px`;
  advanced.style.width = `${width}px`;
  advanced.style.top = belowAnchor ? `${belowTop}px` : "auto";
  advanced.style.bottom = belowAnchor ? "auto" : `${clientHeight - aboveBottom}px`;
  advanced.style.maxHeight = `${Math.min(heightLimit, belowAnchor ? below : above)}px`;
}

function repositionAdvanced() {
  if (advanced.matches(":popover-open")) positionAdvanced();
}

advanced.addEventListener("beforetoggle", (event) => {
  if (event.newState === "open") positionAdvanced();
});
window.addEventListener("resize", repositionAdvanced);
window.addEventListener("scroll", repositionAdvanced, { passive: true });

const drop = $("drop-zone");
let dragDepth = 0;
drop.addEventListener("click", () => $("file-input").click());
$("file-input").addEventListener("change", (event) => {
  importFiles(event.target.files);
  event.target.value = "";
});
drop.addEventListener("dragenter", (event) => {
  event.preventDefault();
  if (!drop.disabled && [...event.dataTransfer.types].includes("Files")) {
    dragDepth += 1;
    drop.classList.add("is-dragging");
  }
});
drop.addEventListener("dragleave", () => {
  dragDepth = Math.max(0, dragDepth - 1);
  if (!dragDepth) drop.classList.remove("is-dragging");
});
drop.addEventListener("dragover", (event) => {
  event.preventDefault();
  event.dataTransfer.dropEffect = drop.disabled ? "none" : "copy";
});
drop.addEventListener("drop", (event) => {
  event.preventDefault();
  dragDepth = 0;
  drop.classList.remove("is-dragging");
  importFiles(event.dataTransfer.files);
});
for (const name of ["drop", "dragover"]) {
  window.addEventListener(name, (event) => {
    if ([...event.dataTransfer.types].includes("Files")) event.preventDefault();
  });
}

$("wash").addEventListener("click", wash);
$("clear").addEventListener("click", cleanup);

const pulse = () => api("pulse", { method: "POST" }).catch(() => {});
setInterval(pulse, 30000);
pulse();
window.addEventListener("pagehide", () => {
  if (!state.inspection && !state.busy) return;
  api("cleanup", { method: "POST", data: { close: false }, keepalive: true }).catch(() => {});
});
window.addEventListener("pageshow", (event) => {
  if (event.persisted) {
    state.inspection = state.result = null;
    renderInspection();
    renderResults();
    controls();
  }
  pulse();
});
api("config").then((config) => {
  renderRules(config);
  state.config = config;
  controls();
}).catch((error) => notice(error.message || "无法读取整理选项。", true));
