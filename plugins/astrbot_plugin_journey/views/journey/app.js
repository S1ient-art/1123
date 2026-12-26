/* 环游世界 · AstrBot 插件页面 */
const bridge = window.AstrBotPluginView || window.AstrBotPluginPage;
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function showError(msg) {
  const el = $("err");
  el.style.display = msg ? "block" : "none";
  el.textContent = msg || "";
}

function money(v) {
  const n = Math.round(Number(v) || 0);
  return "¥" + n.toLocaleString("zh-CN");
}

function tone(v, lo, hi) {
  if (v <= lo) return "m-bad";
  if (v <= hi) return "m-warn";
  return "m-good";
}

function render(st) {
  $("city").textContent = st.city || "路上";
  const parts = [];
  if (st.province) parts.push(st.province);
  if (st.cityName && st.cityName !== st.province) parts.push(st.cityName);
  parts.push("第 " + (st.dayIndex || 1) + " 天");
  parts.push("出门 " + (st.daysOut || 1) + " 天");
  $("sub").textContent = parts.join(" · ");

  $("metrics").innerHTML =
    '<div class="metric"><div class="v">' + money(st.budget) + '</div><div class="l">钱包</div></div>' +
    '<div class="metric"><div class="v ' + tone(st.hunger, 20, 40) + '">' + Math.round(st.hunger || 0) + '</div><div class="l">饱食</div></div>' +
    '<div class="metric"><div class="v ' + tone(st.mood, 25, 45) + '">' + Math.round(st.mood || 0) + '</div><div class="l">心情</div></div>' +
    '<div class="metric"><div class="v">' + Math.round((st.phone && st.phone.battery) || 0) + '</div><div class="l">电量</div></div>';

  const chips = [];
  if (st.dateText) chips.push(st.dateText + " · " + (st.season || ""));
  if (st.weather && st.weather.text) chips.push("☁️ " + st.weather.text + (st.weather.temp != null ? " " + st.weather.temp + "℃" : ""));
  if (st.economyLabel) chips.push("物价" + st.economyLabel);
  if (st.home) chips.push("🏠 " + st.home);
  if (st.vehicle) chips.push("🚗 " + st.vehicle.label + " " + Math.round(st.vehicle.odo || 0) + "km");
  if (st.pet) chips.push("🐾 " + st.pet.breed);
  if (st.hotspot && st.hotspot.text) chips.push("🔥 " + st.hotspot.text);
  $("chips").innerHTML = chips.map((c) => '<span class="chip">' + esc(c) + "</span>").join("");

  const today = st.today || [];
  $("today").innerHTML = today.length
    ? today
        .map((a) => {
          const m = Number(a.money) || 0;
          return (
            '<div class="act"><span class="slot">' + esc(a.slot || "") + "</span>" +
            '<span class="txt">' + esc(a.text || a.name || "") + "</span>" +
            '<span class="money">' + (m ? (m > 0 ? "+" : "") + m : "") + "</span></div>"
          );
        })
        .join("")
    : '<div class="empty">今天还没出门</div>';

  const pack = st.pack || [];
  const food = st.food || [];
  let bag = "";
  bag += '<div class="kv"><b>背包 ' + pack.length + " 件</b><span></span></div>";
  if (pack.length) bag += '<div class="kv"><span>' + pack.slice(0, 6).map((x) => esc(x.name)).join("、") + "</span></div>";
  bag += '<div class="kv"><b>吃的 ' + food.length + " 份</b><span></span></div>";
  if (food.length) bag += '<div class="kv"><span>' + food.slice(0, 6).map((x) => esc(x.name)).join("、") + "</span></div>";
  if (st.furniture && st.furniture.length) bag += '<div class="kv"><b>家具 ' + st.furniture.length + " 件</b><span></span></div>";
  $("bag").innerHTML = bag;

  const stay = st.stay || {};
  let info = "";
  info += '<div class="kv"><b>住处</b><span>' + esc(stay.name || "—") + "</span></div>";
  info += '<div class="kv"><b>第几天</b><span>' + (st.dayIndex || 1) + " / " + (st.stayDays || 1) + "</span></div>";
  if (st.economyLabel) info += '<div class="kv"><b>物价</b><span>' + esc(st.economyLabel) + "</span></div>";
  if (st.photos) info += '<div class="kv"><b>照片</b><span>' + st.photos + " 张（自己拍 " + (st.photosSelf || 0) + " · 应你要求 " + (st.photosAsk || 0) + "）</span></div>";
  if (st.postCount) info += '<div class="kv"><b>动态</b><span>' + st.postCount + " 条</span></div>";
  const nextIn = Number(st.nextInSec) || 0;
  if (nextIn > 0) {
    const h = Math.floor(nextIn / 3600), m = Math.floor((nextIn % 3600) / 60);
    info += '<div class="kv"><b>下一步</b><span>' + (h ? h + " 小时 " : "") + m + " 分钟</span></div>";
  }
  $("info").innerHTML = info;

  const goals = st.goals || [];
  const doneGoals = st.goalsDone || [];
  let goalHtml = "";
  if (goals.length) {
    goalHtml += goals
      .map((g) => {
        const lv = { short: "短期", medium: "中期", long: "长期" }[g.level] || "";
        const p = Math.min(100, ((g.progress || 0) / Math.max(1, g.need || 1)) * 100);
        return (
          '<div class="kv"><b>' + lv + "</b><span>" + esc(g.text) + " " + (g.progress || 0) + "/" + (g.need || 1) + "</span></div>" +
          '<div class="prog" style="height:5px;margin:2px 0 8px"><i style="width:' + p + '%"></i></div>'
        );
      })
      .join("");
  } else {
    goalHtml = '<div class="empty">还没有目标</div>';
  }
  if (doneGoals.length) {
    goalHtml += '<div class="kv"><b>最近完成</b><span>' + doneGoals.slice(-3).map((g) => esc(g.text)).join("、") + "</span></div>";
  }
  $("goals").innerHTML = goalHtml;

  const diary = st.diary || [];
  $("diary").innerHTML = diary.length
    ? diary
        .slice()
        .reverse()
        .map((d) => {
          const t = new Date((d.t || 0) * 1000);
          return '<div class="diary"><b>' + t.getMonth() + 1 + "-" + t.getDate() + " " + esc(d.city || "") +
            "</b>" + esc(d.text || "") + "</div>";
        })
        .join("")
    : '<div class="empty">还没有日记</div>';
}

async function load() {
  try {
    const r = await bridge.apiGet("status");
    if (r && r.state) {
      render(r.state);
      showError("");
    } else {
      showError("接口返回异常");
    }
  } catch (e) {
    showError("读取失败：" + (e && e.message ? e.message : e) + "\n请从 AstrBot 后台的插件页打开这个页面。");
  }
}

(async function init() {
  if (!bridge) {
    showError("没有检测到 AstrBot 插件 SDK。请从「AstrBot 后台 → 插件 → 环游世界」打开，不要直接访问页面地址。");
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
  await load();
  $("refresh").addEventListener("click", load);
  setInterval(load, 30000);
})();
