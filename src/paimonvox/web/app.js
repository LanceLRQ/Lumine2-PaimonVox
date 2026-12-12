"use strict";

const byId = id => document.getElementById(id);
const links = [...document.querySelectorAll("nav a")];
const setup = byId("setup");
const config = byId("config");
const fields = ["executor", "process", "endpoint", "model"];
let settings = Object.fromEntries(fields.map(key => [key, byId(key).value]));
let state = null;
let sending = false;
let noticeTimer;
let previousEvents = "";
let selectedFile = "";
let auditNumber = 0;

function notify(message) {
  const notice = byId("notice");
  notice.textContent = message;
  notice.hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { notice.hidden = true; }, 6000);
}

function navigate() {
  const current = links.find(a => a.hash === location.hash) || links[0];
  for (const link of links) {
    const selected = link === current;
    byId(link.hash.slice(1)).hidden = !selected;
    if (selected) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  byId("heading").textContent = current.title;
  document.title = current.title + " · PaimonVox";
  if (location.hash) byId("heading").focus();
  if (current.hash === "#replay") replay();
}

async function api(route, data) {
  const response = await fetch("/api/" + route, data === undefined ? {} : {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-PaimonVox": "1"},
    body: JSON.stringify(data),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "请求失败，请重试。");
  return result;
}

const labels = {
  choice: "发现剧情选项", pending: "正在识别选项", answer: "采纳选项建议",
  discard: "忽略过期建议", confirm: "发出确认", hud: "恢复自主操作",
  move: "移动输入", exit: "选项已退出", takeover: "玩家接管", stop: "会话结束",
  pause: "暂停", down: "按下", up: "松开", slice: "执行动作片段",
  observation: "画面观察", abstain: "等待手动选择", outcome: "结果核验",
  capture_lost: "采集中断", guard_lost: "鼠标监控中断",
};
const reasons = {
  stale: "跨场景点击", duplicate: "重复确认", wrong_target: "选择不符",
  premature: "提前确认", matched: "选项匹配", unknown: "结果未知",
  timeout: "规划超时", manual: "模型弃答", cursor: "光标未对齐",
};

function eventRow(event, start, violation) {
  const li = document.createElement("li");
  const time = document.createElement("time");
  const detail = document.createElement("small");
  time.textContent = ((event.at_ms - start) / 1000).toFixed(3) + " s";
  detail.textContent = violation ? reasons[violation.reason] :
    reasons[event.reason] || event.reason || event.key ||
    (event.target ? "选项 " + event.target : event.batch != null ? "批次 " + event.batch : "");
  li.classList.toggle("bad", Boolean(violation));
  li.append(time, document.createTextNode(labels[event.event] || event.event), detail);
  return li;
}

function updateMode() {
  const assist = byId("assist").checked;
  byId("assist-fields").hidden = !assist;
  byId("profile").required = assist;
  const missing = !state?.client;
  const unsupported = assist && !state?.windows;
  byId("launch").disabled = !state || state.running || sending;
  byId("launch").querySelector("span").textContent = state?.running ? "会话进行中" :
    missing || unsupported ? "查看安装说明" : "启动会话";
  byId("launch-info").textContent = missing ? "未检测到桌面客户端" : unsupported ?
    "选项辅助需要 Windows" : assist && byId("planner").value === "remote" ?
      "将发送任务和选项截图给规划模型" : "启动后，荧将控制游戏窗口";
}

function render(next) {
  const changed = next.error && next.error !== state?.error;
  state = next;
  if (!state?.running && state?.error) byId("session-description").title = state.error;
  if (!byId("connection").classList.contains("online")) byId("connection").textContent = "本地服务在线";
  byId("connection").classList.add("online");
  byId("client-status").textContent = state.client ? "桌面客户端已安装" : "未安装桌面客户端 · 可离线回放";
  byId("session-title").textContent = {idle: "准备出发", running: "会话进行中", stopping: "正在停止", error: "会话已停止"}[state.status];
  byId("session-description").textContent = state.running ? "在游戏窗口按 Ctrl + F12 可随时停止。" :
    state.error ? "请检查游戏、模型和客户端设置。" : "选择协作方式，告诉荧接下来要做什么。";
  if (changed) notify(next.error);
  byId("stop-session").hidden = !state.running;
  byId("stop-session").disabled = state.status === "stopping";
  for (const el of document.querySelectorAll("#setup input, #setup select, #config input, #config button"))
    el.disabled = state.running;
  const snapshot = JSON.stringify(state.events);
  if (snapshot !== previousEvents) {
    const events = state.events;
    byId("event-count").textContent = events.length + " 条";
    byId("empty").hidden = events.length > 0;
    byId("feed-list").hidden = !events.length;
    byId("feed-list").replaceChildren(...events.map(e => eventRow(e, events[0].at_ms)).reverse());
    previousEvents = snapshot;
  }
  updateMode();
}

async function refresh() {
  try {
    if (!sending) {
      const snapshot = await api("state");
      if (!sending) render(snapshot);
    }
  } catch {
    byId("connection").classList.remove("online");
    byId("connection").textContent = "本地服务离线";
    byId("launch").disabled = true;
  } finally {
    setTimeout(refresh, 1000);
  }
}

async function command(route, data) {
  if (sending) return;
  sending = true;
  byId("launch").disabled = true;
  try {
    render(await api(route, data));
  } catch (error) {
    notify(error.message);
  } finally {
    sending = false;
    updateMode();
  }
}

setup.addEventListener("change", updateMode);
byId("launch").addEventListener("click", event => {
  if (!state?.client || (byId("assist").checked && !state.windows)) {
    event.preventDefault();
    location.hash = "help";
  }
});
setup.addEventListener("submit", event => {
  event.preventDefault();
  const assist = byId("assist").checked;
  if (!state || state.running || !state.client || (assist && !state.windows)) return;
  if (assist && byId("planner").value === "remote" && (!settings.endpoint || !settings.model)) {
    location.hash = "settings";
    notify("请填写规划接口地址和模型名称，应用设置后再启动。");
    return;
  }
  command("start", {...settings, mode: assist ? "assist" : "observe",
    goal: byId("goal").value.trim(), stream: byId("stream").checked,
    planner: assist ? byId("planner").value : "manual", profile: assist ? byId("profile").value.trim() : ""});
});
byId("stop-session").onclick = () => command("stop", {});
config.addEventListener("submit", event => {
  event.preventDefault();
  const values = Object.fromEntries(fields.map(key => [key, byId(key).value.trim()]));
  for (const key of ["executor", "endpoint"]) {
    if (!values[key]) continue;
    const url = new URL(values[key]);
    if (!["https:", "http:"].includes(url.protocol) || url.username || url.password || url.search || url.hash ||
        (key === "endpoint" && !url.pathname.endsWith("/chat/completions"))) {
      byId(key).focus();
      notify("请使用不含凭据和查询参数的 HTTP 或 HTTPS 地址。规划接口需以 /chat/completions 结尾。");
      return;
    }
  }
  if (Boolean(values.model) !== Boolean(values.endpoint)) {
    notify("请同时填写规划接口与模型名称，或将两者都留空。");
    return;
  }
  settings = values;
  location.hash = "home";
  notify("本次窗口的连接设置已更新。");
});

const normal = [
  {at_ms: 0, event: "choice", choice: 1},
  {at_ms: 1200, event: "takeover"},
  {at_ms: 2000, event: "hud"},
  {at_ms: 2250, event: "move", batch: 8},
  {at_ms: 8000, event: "discard", choice: 1},
];
async function replay() {
  const sample = byId("sample").value;
  const id = ++auditNumber;
  const events = sample === "stale" ? [...normal, {at_ms: 8010, event: "confirm", choice: 1, target: "2", batch: 9}] : normal;
  const text = sample === "file" ? selectedFile : events.map(row => JSON.stringify(row)).join("\n");
  const list = byId("timeline");
  list.replaceChildren();
  for (const key of ["num", "latency", "violations"]) byId(key).textContent = "—";
  try {
    const report = await api("replay", {text});
    if (id !== auditNumber) return;
    const lines = text.trimEnd().split("\n");
    const rows = lines.slice(-500).map(line => JSON.parse(line));
    byId("num").textContent = report.events.toLocaleString("zh-CN");
    byId("latency").textContent = report.recovery_ms.length ? report.recovery_ms[0] + " ms" : "—";
    byId("violations").textContent = report.violations.length;
    byId("violations").classList.toggle("bad", report.violations.length > 0);
    const failures = new Map(report.violations.map(v => [v.at_ms + "/" + v.batch, v]));
    const start = JSON.parse(lines[0]).at_ms;
    if (lines.length > 500) list.append("仅显示最近 500 条事件，统计覆盖整份记录。");
    for (const row of rows) list.append(eventRow(row, start,
      row.event === "confirm" && failures.get(row.at_ms + "/" + row.batch)));
  } catch (error) {
    notify("无法读取事件记录。" + error.message);
  }
}
byId("sample").onchange = replay;
byId("open-file").onclick = () => byId("file").click();
byId("file").onchange = async () => {
  const file = byId("file").files[0];
  if (!file) return;
  byId("file").value = "";
  if (file.size > 4 * 1024 * 1024) return notify("请选择不超过 4 MiB 的 JSONL 记录。");
  selectedFile = await file.text();
  const select = byId("sample");
  select.querySelector('[value="file"]')?.remove();
  select.add(new Option(file.name, "file"));
  select.value = "file";
  replay();
};

window.addEventListener("hashchange", navigate);
window.addEventListener("pagehide", () => {
  if (state?.running) fetch("/api/stop", {method: "POST", keepalive: true, body: "{}",
    headers: {"Content-Type": "application/json", "X-PaimonVox": "1"}});
});
navigate();
updateMode();
refresh();
