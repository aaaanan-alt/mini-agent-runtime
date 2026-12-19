"use strict";
const $ = selector => document.querySelector(selector);
const log = $("section"), input = $("textarea"), send = $("#compose button");
const notice = $("[role=alert]");
let token, view, generation = 0;
const drafts = new Map();
sessionStorage.removeItem("user");

function node(tag, text, cls = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = cls;
  return el;
}

async function api(url, body, key) {
  const headers = {"Content-Type": "application/json"};
  if (token) headers.Authorization = "Bearer " + token;
  if (key) headers["Idempotency-Key"] = key;
  const res = await fetch(url, {
    headers, method: body ? "POST" : "GET", body: JSON.stringify(body),
    signal: AbortSignal.timeout(15000)
  });
  if (res.status === 401 && token) location.reload();
  if (res.status === 204) return;
  const data = await res.json();
  if (!res.ok) throw Error(data.error?.message || "请求失败 " + res.status);
  return data;
}

function welcome() {
  const box = node("article", "");
  box.append(node("b", "✳"), node("h2", view ? "想先做点什么？" :
    "新建会话，开始聊天"));
  if (view) for (const q of ["查广州明天天气，下雨就提醒我带伞", "写周报并添加提交周报待办", "列出我的待办", "计算 (18+6)*3"]) {
    const btn = node("button", q);
    btn.onclick = () => { if (input.disabled) return; input.value = q; input.dispatchEvent(new Event("input")); input.focus(); };
    box.append(btn);
  }
  log.replaceChildren(box);
}

function hasUsage(r) {
  return r.usage_known && r.finished_at && r.model_attempts > 0 &&
    Number.isInteger(r.input_tokens) && Number.isInteger(r.output_tokens);
}

const states = {QUEUED:"已接收", RUNNING:"正在处理", COMPLETED:"已完成",
  FAILED:"执行失败", EXPIRED:"已过期", INTERRUPTED:"执行中断", LIMIT_REACHED:"达到限制"};

function processLines(steps) {
  const names = {weather:"查询天气", calculator:"计算表达式", todo:"处理待办", search:"搜索信息"};
  const events = {RUN_STARTED:"开始处理", HISTORY_LOADED:"已加载会话历史",
    SUMMARY_STARTED:"正在生成摘要", SUMMARY_FINISHED:"已生成摘要", SUMMARY_FAILED:"摘要生成失败",
    CONTEXT_COMPRESSED:"已压缩上下文", CONTEXT_BUILT:"已组装上下文",
    MODEL_STARTED:"正在分析请求", MODEL_FINISHED:"模型已返回结果", MODEL_RETRY:"正在重试模型请求"};
  const lines = [];
  let tools = false;
  for (const step of steps) {
    const type = step.event_type;
    if (type === "TOOL_STARTED" || type === "TOOL_FINISHED") {
      const tool = step.metadata?.tool;
      const label = names[tool] || tool || "调用工具";
      if (type === "TOOL_STARTED") lines.push("正在" + label);
      else {
        tools = true;
        const result = label + (step.status === "ok" ? " · 完成" : " · 失败");
        if (lines.at(-1) === "正在" + label) lines.pop();
        lines.push(result);
      }
    } else if (events[type]) {
      if (type === "MODEL_FINISHED" && lines.at(-1)?.startsWith("正在")) lines.pop();
      lines.push(type === "MODEL_STARTED" && tools ? "正在整理工具结果" : events[type]);
    }
  }
  return lines.slice(-4);
}

function turn(r) {
  const box = node("div", "");
  const status = states[r.status] || r.status;
  box.append(node("p", r.user_input, "question"), node("strong", "✳ Mini Agent"),
    node("p", r.final_answer || [status, r.error_code].filter(Boolean).join(" · "),
      r.error_code ? "error" : ""));
  if (["RUNNING","QUEUED"].includes(r.status)) {
    box.lastChild.className = "progress-lines";
    box.lastChild.setAttribute("role", "status");
  }
  const details = node("details", "");
  details.hidden = r.status === "QUEUED";
  const time = r.finished_at && r.started_at ?
    (Date.parse(r.finished_at) - Date.parse(r.started_at)) + " ms" : "";
  const tokens = hasUsage(r) ?
    "Token 输入 " + r.input_tokens + " / 输出 " + r.output_tokens : "";
  const summary = node("summary", ["执行轨迹", status, time, tokens].filter(Boolean).join(" · "));
  details.append(summary);
  details.ontoggle = async () => {
    if (!details.open) return;
    const pre = node("pre", "读取中…");
    details.replaceChildren(summary, pre);
    try {
      const steps = await api("/runs/" + r.id + "/steps");
      pre.textContent = steps.map(s => [
        "#" + s.step_index, s.event_type, s.status,
        s.duration_ms == null ? "" : s.duration_ms + " ms",
        "\n" + JSON.stringify(s.metadata, null, 2)
      ].join(" ")).join("\n\n") || "暂无步骤";
    } catch (e) { pre.textContent = e.message + "，重新展开可重试"; }
  };
  box.append(details);
  return box;
}

async function refresh(v, bottom = false) {
  clearTimeout(v.timer);
  const ticket = ++v.ticket;
  const current = () => v === view && ticket === v.ticket;
  try {
    const rows = await api(v.path);
    if (!current()) return;
    if (v.offline) notice.textContent = "";
    v.offline = false;
    const running = rows.find(r => r.status === "RUNNING");
    if (!running) v.live = null;
    else if (v.live?.id !== running.id || v.live.done) {
      const live = {id:running.id};
      live.steps = api("/runs/" + running.id + "/steps").finally(() => { live.done = true; });
      v.live = live;
    }
    inspectRows(v, rows);
    const follow = bottom || log.scrollHeight - log.scrollTop - log.clientHeight < 60;
    if (!rows.length) welcome();
    else {
      if (!v.items.size) log.replaceChildren();
      for (const r of rows) {
        const old = v.items.get(r.id);
        const data = JSON.stringify(r);
        if (old?.data === data) continue;
        const el = turn(r);
        if (old) {
          old.el.replaceWith(el);
          el.lastChild.open = old.el.lastChild.open;
        } else log.append(el);
        v.items.set(r.id, {el, data});
      }
    }
    if (running) {
      for (const row of rows) {
        if (row.status === "QUEUED") {
          const line = v.items.get(row.id).el.querySelector(".progress-lines");
          line.textContent = "已接收 · 正在处理任务 #" + running.sequence;
        }
      }
      const el = v.items.get(running.id).el;
      v.live.steps.then(steps => {
        if (!current()) return;
        const lines = processLines(steps);
        const progress = el.querySelector(".progress-lines");
        const text = lines.join("\n") || states.RUNNING;
        if (progress.textContent !== text) {
          const nearBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
          progress.textContent = text;
          if (nearBottom) log.scrollTop = log.scrollHeight;
        }
      }).catch(() => { /* Keep the last confirmed step until the next poll. */ });
    }
    if (follow) log.scrollTop = log.scrollHeight;
    if (rows.some(r => ["RUNNING","QUEUED"].includes(r.status)))
      v.timer = setTimeout(() => refresh(v), 900);
  } catch (e) {
    if (!current()) return;
    v.offline = true;
    notice.textContent = e.message + "，3 秒后重新读取";
    v.timer = setTimeout(() => refresh(v, bottom), 3000);
  }
}

function select(btn, blank = false) {
  if (view) {
    clearTimeout(view.timer);
    view.draft.text = input.value;
  }
  view = null;
  resetPanel();
  notice.textContent = input.value = "";
  input.disabled = send.disabled = !btn;
  $("#title").textContent = btn?.textContent || "对话";
  $("nav .active")?.classList.remove("active");
  log.replaceChildren();
  if (!btn && !blank) return welcome();
  if (smallScreen.matches) panel(false);
  document.body.classList.remove("open");
  btn?.classList.add("active");
  const path = blank ? "" : "/sessions/" + btn.dataset.id + "/runs";
  const draft = drafts.get(path) || {};
  drafts.set(path, draft);
  input.value = draft.text || "";
  input.disabled = send.disabled = !!draft.pending;
  notice.textContent = draft.error || "";
  view = {path, draft, items:new Map(), ticket:0};
  if (blank) {
    $("#title").textContent = "新对话";
    welcome();
    input.focus();
  } else refresh(view, true);
}

function entry(id, title) {
  const btn = node("button", title || "会话 " + id.slice(0, 8));
  btn.dataset.id = id;
  btn.onclick = () => select(btn);
  return btn;
}

async function connect() {
  const n = ++generation;
  $("nav").replaceChildren();
  select(null);
  $("#create").disabled = true;
  try {
    const rows = await api("/sessions");
    if (n !== generation) return;
    $("nav").append(...rows.map(r => entry(r.id, r.title)));
    $("#create").disabled = false;
    select($("nav button"), !rows.length);
  } catch (e) { if (n === generation) notice.textContent = e.message + "，请重新进入"; }
}

let registering = false;
$("#switchAuth").onclick = () => {
  registering = !registering;
  $("#auth h1").textContent = $("#submitAuth").textContent = registering ? "注册" : "登录";
  $("#switchAuth").textContent = registering ? "已有账号？登录" : "没有账号？注册";
  $("#password").autocomplete = registering ? "new-password" : "current-password";
  $("#password").value = $("#authError").textContent = "";
  $("#username").focus();
};
$("#auth").onsubmit = async e => {
  e.preventDefault();
  if ($("#submitAuth").disabled) return;
  $("#submitAuth").disabled = $("#switchAuth").disabled = true;
  $("#authError").textContent = "";
  try {
    const account = await api(registering ? "/auth/register" : "/auth/login", {
      username: $("#username").value.trim(), password: $("#password").value
    });
    token = account.token;
    $("#auth").reset();
    $("#user").textContent = account.username;
    document.body.classList.remove("locked");
    await connect();
  } catch (err) {
    $("#authError").textContent = err.message;
  } finally {
    $("#submitAuth").disabled = $("#switchAuth").disabled = false;
  }
};
$("#logout").onclick = async () => {
  document.body.classList.add("locked");
  $("#auth").inert = true;
  try { await api("/auth/logout", {}); }
  finally { location.reload(); }
};
window.addEventListener("pageshow", e => { if (e.persisted) location.reload(); });
$("#create").onclick = () => select(null, true);

async function createForMessage(v, message) {
  const title = Array.from(message.replace(/\s+/g, " ")).slice(0, 24).join("");
  const sidebar = $("aside");
  sidebar.inert = true;
  try {
    const r = await api("/sessions", {title});
    const btn = entry(r.session_id, title);
    $("nav").prepend(btn);
    btn.classList.add("active");
    $("#title").textContent = title;
    v.path = "/sessions/" + r.session_id + "/runs";
    drafts.delete("");
    drafts.set(v.path, v.draft);
  } catch (error) {
    // Session creation has no idempotency key. Never guess ownership by title.
    try {
      const rows = await api("/sessions");
      $("nav").replaceChildren(...rows.map(r => entry(r.id, r.title)));
    } catch {
      throw Error("会话创建和历史读取均未确认，请先核对历史再重试。");
    }
    throw Error(error.message + "。已刷新历史，请先检查会话是否已创建。");
  } finally {
    sidebar.inert = false;
  }
}

$("#compose").onsubmit = async e => {
  e.preventDefault();
  const message = input.value.trim();
  if (!view || !message || send.disabled) return;
  const v = view;
  const {draft} = v;
  if (draft.message !== message) {
    draft.key = crypto.getRandomValues(new Uint32Array(4)).join("-");
    draft.message = message;
  }
  draft.pending = input.disabled = send.disabled = true;
  draft.error = notice.textContent = "";
  try {
    if (!v.path) await createForMessage(v, message);
    await api(v.path, {message}, draft.key);
    draft.message = draft.text = "";
  } catch (e) {
    draft.text = message;
    draft.error = v.path ? e.message + "。原文重发会复用请求键。" : e.message;
  } finally {
    draft.pending = false;
    if (view?.draft === draft) {
      input.value = draft.text;
      notice.textContent = draft.error;
      input.disabled = send.disabled = false;
      input.focus();
      if (view.path) refresh(view, true);
    }
  }
};
input.onkeydown = e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    if (!e.repeat) $("#compose").requestSubmit();
  }
};
$("#menu").onclick = () => document.body.classList.toggle("open");
$("main").onpointerdown = () => document.body.classList.remove("open");


const task = $("#task"), stats = $("#stats");
const smallScreen = matchMedia("(max-width: 1050px)");
function panel(open) {
  $("#panel").hidden = !open;
  $("#toggle").setAttribute("aria-expanded", String(open));
}
$("#toggle").onclick = () => panel($("#panel").hidden);
smallScreen.onchange = () => panel(!smallScreen.matches);
panel(!smallScreen.matches);

function metric(label, value) {
  const line = node("div", "", "metric");
  line.append(node("span", label), node("span", value ?? "—"));
  return line;
}
function resetPanel() {
  task.replaceChildren(new Option("当前会话", ""));
  task.disabled = true;
  stats.replaceChildren(node("h3", "上下文"), node("small", "发送消息后显示上下文用量和执行详情"));
}
function inspectRows(v, rows) {
  if (!rows.length) return;
  if (v.rows?.length !== rows.length) {
    const selected = task.value;
    task.replaceChildren(new Option("最新任务", ""), ...rows.slice().reverse().map(r =>
      new Option("#" + r.sequence + "  " + r.user_input.slice(0, 32), r.id)));
    task.value = selected;
    task.disabled = false;
  }
  v.rows = rows;
  showTask(v);
}
task.onchange = () => showTask(view);

async function showTask(v) {
  const r = v.rows.find(row => row.id === task.value) || v.rows.at(-1);
  const stamp = v.inspection = {};
  const context = node("div", v.last === r.id ? "" : "读取中…");
  const tools = node("div", "");
  const status = metric("状态", states[r.status] || r.status);
  const elapsed = r.finished_at && r.started_at ?
    (Date.parse(r.finished_at) - Date.parse(r.started_at)) + " ms" : "—";

  if (v.last !== r.id) stats.replaceChildren();
  v.last = r.id;
  const parts = [node("h3","上下文"), context, node("hr",""),
    node("h3","任务 #" + r.sequence), node("div",r.user_input.slice(0,100),"excerpt"),
    status, metric("执行耗时",elapsed),
    metric("模型轮次",r.model_rounds), metric("工具调用",r.tool_call_count),
    ...(hasUsage(r) ? [metric("Token 输入 / 输出", r.input_tokens + " / " + r.output_tokens)] : []),
    tools];
  if (!stats.childElementCount || task.disabled) stats.replaceChildren(...parts);
  try {
    const steps = await (v.live?.id === r.id ? v.live.steps : api("/runs/" + r.id + "/steps"));
    if (r.status === "RUNNING") status.lastChild.textContent = processLines(steps).at(-1) || states.RUNNING;
    if (view !== v || stamp !== v.inspection) return;
    const last = type => steps.findLast(s => s.event_type === type)?.metadata;
    const built = last("CONTEXT_BUILT"), history = last("HISTORY_LOADED");
    const total = built?.input_budget, used = built?.estimated_input;
    context.replaceChildren();
    if (total) {
      const bar = node("progress","");
      bar.max = total;
      bar.value = used;
      bar.setAttribute("aria-label","估算输入占比");
      context.append(metric("估算占用 " + Math.round(100 * used / total) + "%",
        used.toLocaleString() + " / " + total.toLocaleString()), bar);
    } else context.append(metric("估算输入",used));
    if (built) context.append(metric("预留输出",built.output_reserved));
    if (history) context.append(metric("载入历史",history.runs + " 轮"),
      metric("记忆召回",history.recalled + " 条"));
    const compressed = steps.filter(s => s.event_type === "CONTEXT_COMPRESSED");
    context.append(metric("上下文压缩",compressed.length + " 次"));
    if (compressed.length) {
      const c = compressed.at(-1).metadata;
      context.append(metric("最近压缩",c.before + " → " + c.after));
    }
    const calls = steps.filter(s => s.event_type === "TOOL_STARTED");
    if (calls.length) tools.append(node("hr",""),node("h3","工具执行"));
    for (const call of calls) {
      const end = steps.find(s => s.event_type === "TOOL_FINISHED" && s.tool_call_id === call.tool_call_id);
      tools.append(metric(call.metadata.tool, end ? end.status + " · " + (end.duration_ms ?? "—") + " ms" : "未结束"));
    }
  } catch (e) {
    context.textContent = "轨迹读取失败，切换任务可重试";
  }
  if (view === v && stamp === v.inspection) stats.replaceChildren(...parts);
}
