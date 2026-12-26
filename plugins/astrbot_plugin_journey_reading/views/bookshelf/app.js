/* 书架 · AstrBot 插件页面 */
const bridge = window.AstrBotPluginView || window.AstrBotPluginPage;
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function showError(msg) {
  const el = $("err");
  el.style.display = msg ? "block" : "none";
  el.textContent = msg || "";
}

function pct(read, total) {
  return total ? Math.min(100, (read / total) * 100) : 0;
}

function fmtLast(ts) {
  const d = new Date(ts * 1000);
  return `${d.getMonth() + 1}-${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

async function scan() {
  try {
    const r = bridge.apiPost ? await bridge.apiPost("scan", {}) : await bridge.apiGet("scan");
    if (r && r.status) render(r.status);
    if (r && r.ok === false) showError("扫描失败：" + (r.error || ""));
    else showError("");
  } catch (e) {
    showError("扫描失败：" + (e && e.message ? e.message : e));
  }
}

function render(st) {
  const cur = st.current;
  if (cur) {
    $("now").textContent = "《" + cur.name + "》";
    const p = pct(cur.readChars || 0, cur.chars || 0);
    $("nowBar").style.width = p + "%";
    $("nowMeta").textContent =
      "已读 " + (cur.readChars || 0).toLocaleString("zh-CN") + " / " + (cur.chars || 0).toLocaleString("zh-CN") +
      " 字 · " + Math.round(p) + "%";
  } else {
    $("now").textContent = "书架是空的";
    $("nowBar").style.width = "0";
    $("nowMeta").textContent = "把 txt 或 md 文档放进自动读取文件夹，或发给机器人";
  }
  $("sub").textContent = "她在路上读的书 · 共 " + (st.count || 0) + " 本";

  const a = st.auto || {};
  const dir = st.autoDir || a.dir || "";
  let autoTxt;
  if (!dir) {
    autoTxt = "还没设置文件夹（插件配置 → 自动读取 → auto_dir）";
  } else if (!a.exists) {
    autoTxt = "文件夹不存在：" + dir + "\n（AstrBot 看不到这个路径，换它可访问的目录）";
  } else {
    autoTxt = "文件夹：" + dir + "\n有 " + (a.files || 0) + " 个 txt/md · 已扫描 " + (a.seen || 0) +
      " 个 · " + (a.last ? "上次扫描 " + fmtLast(a.last) : "还没扫描过") + " · 自动读：" + (a.read ? "开" : "关");
  }
  $("auto").textContent = autoTxt;

  const books = st.books || [];
  const curName = cur ? cur.name : "";
  $("books").innerHTML = books.length
    ? books
        .map((b) => {
          const p = pct(b.readChars || 0, b.chars || 0);
          const isCur = b.name === curName;
          return (
            '<div class="book' + (isCur ? " cur" : "") + '"><div class="t"><b>' + esc(b.name) + "</b><span>" +
            (b.readChars || 0).toLocaleString("zh-CN") + "/" + (b.chars || 0).toLocaleString("zh-CN") + " 字</span></div>" +
            '<div class="p"><i style="width:' + p + '%"></i></div></div>'
          );
        })
        .join("")
    : '<div class="empty">还没有书</div>';

  const ex = (st.excerpts || []).slice().reverse();
  $("excerpts").innerHTML = ex.length
    ? ex.map((e) => '<div class="ex"><b>' + esc(e.book || "") + "</b>" + esc(e.text) + "</div>").join("")
    : '<div class="empty">还没摘抄什么</div>';
}

async function load() {
  try {
    const r = await bridge.apiGet("status");
    if (r && r.status) {
      render(r.status);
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
    showError("没有检测到 AstrBot 插件 SDK。请从「AstrBot 后台 → 插件 → 旅途中读书」打开，不要直接访问页面地址。");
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
  $("refresh").addEventListener("click", load);
  $("scan").addEventListener("click", scan);
  await load();
  setInterval(load, 60000);
})();
