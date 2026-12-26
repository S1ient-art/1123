/* 旅行日记 · AstrBot 插件页面 */
const bridge = window.AstrBotPluginView || window.AstrBotPluginPage;
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let allDays = [];
let keyword = "";

function showError(msg) {
  const el = $("err");
  el.style.display = msg ? "block" : "none";
  el.textContent = msg || "";
}

function todayStr() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate());
}

function render() {
  const today = todayStr();
  const kw = keyword.trim();
  const days = allDays
    .map((d) => ({
      ...d,
      entries: (d.entries || []).filter((e) => !kw || (e.text || "").includes(kw) || (e.city || "").includes(kw)),
    }))
    .filter((d) => d.entries.length);

  if (!days.length) {
    $("days").innerHTML = '<div class="panel"><div class="empty">' + (kw ? "没搜到相关日记" : "还没有日记") + "</div></div>";
    return;
  }
  $("days").innerHTML = days
    .map((d) => {
      const isToday = d.date === today;
      const head = '<div class="day' + (isToday ? " today" : "") + '">' + esc(d.date) + (isToday ? " · 今天" : "") + "</div>";
      const rows = d.entries
        .map(
          (e) =>
            '<div class="ev"><span class="city">' + esc(e.city || "") + '</span><span class="txt">' +
            esc(e.text || "") + "</span></div>",
        )
        .join("");
      return '<div class="panel">' + head + rows + "</div>";
    })
    .join("");
}

async function load() {
  try {
    const [sum, day] = await Promise.all([
      bridge.apiGet("summary").catch(() => null),
      bridge.apiGet("diary").catch(() => null),
    ]);
    if (sum && sum.summary) {
      const s = sum.summary;
      $("city").textContent = "旅行日记";
      const parts = [];
      if (s.city) parts.push("在 " + s.city);
      if (s.daysOut) parts.push("出门 " + s.daysOut + " 天");
      if (s.diaryCount) parts.push(s.diaryCount + " 条日记");
      $("sub").textContent = parts.join(" · ");
    }
    allDays = (day && day.days) || [];
    render();
    showError("");
  } catch (e) {
    showError("读取失败：" + (e && e.message ? e.message : e) + "\n请从 AstrBot 后台的插件页打开这个页面。");
  }
}

(async function init() {
  if (!bridge) {
    showError("没有检测到 AstrBot 插件 SDK。请从「AstrBot 后台 → 插件 → 旅行日记」打开，不要直接访问页面地址。");
    return;
  }
  try {
    await Promise.race([
      bridge.ready(),
      new Promise((_, rej) => setTimeout(() => rej(new Error("等待插件 SDK 超时")), 8000)),
    ]);
  } catch (e) {
    showError("连接 AstrBot 失败：" + (e && e.message ? e.message : e));
    return;
  }
  $("search").addEventListener("input", (ev) => {
    keyword = ev.target.value || "";
    render();
  });
  $("refresh").addEventListener("click", load);
  await load();
  setInterval(load, 60000);
})();
