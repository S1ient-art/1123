/* 言谈 · AstrBot 插件页面 */
const bridge = window.AstrBotPluginView || window.AstrBotPluginPage;
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const TAG_CN = { light: "轻快", soft: "撒娇", sarcasm: "吐槽", selfmock: "自嘲", neutral: "中性", serious: "严肃" };
const CAT_CN = { emotion: "情感", meme: "梗", news: "时事" };

function showError(msg) {
  const el = $("err");
  el.style.display = msg ? "block" : "none";
  el.textContent = msg || "";
}

function fmtTime(ts) {
  if (!ts) return "还没刷过";
  const d = new Date(ts * 1000);
  return `${d.getMonth() + 1}-${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function render(s) {
  $("level").textContent = s.level;
  $("perTurn").textContent = s.perTurn;
  $("cacheCount").textContent = s.cacheCount;
  $("stageChip").textContent = "人格：" + (s.stage || "—");
  $("postChip").textContent = "后处理：" + (s.postprocess ? "开" : "关");
  $("samplesChip").textContent = "学习样本：" + (s.samples || 0);
  const lex = s.lexicon || {};
  const stt = s.lastStats || {};
  const by = stt.byCat || {};
  $("sub").textContent = (s.enabled ? "已启用" : "已关闭") + " · 上次刷新 " + fmtTime(s.lastRefresh) +
    " · 网络表达库 " + (lex.count || 0) + " 条" +
    (s.minScore ? " · 入库门槛 " + s.minScore + " 分" : "") +
    (stt.raw ? " · 上轮 情" + (by.emotion || 0) + " 梗" + (by.meme || 0) + " 事" + (by.news || 0) + " 过" + (stt.accepted || 0) + " 滤" + (stt.dropped || 0) : "");

  const tw = s.tagWeight || {};
  $("weights").innerHTML = Object.keys(tw).length
    ? Object.keys(tw)
        .map((k) => {
          const v = Math.round((tw[k] || 0) * 100);
          return (
            '<div class="kv"><b>' + esc(TAG_CN[k] || k) + "</b><span>" + v + "%</span></div>" +
            '<div class="bar"><i style="width:' + v + '%"></i></div>'
          );
        })
        .join("")
    : '<div class="empty">还没有学习样本</div>';

  const cache = s.cache || [];
  $("cache").innerHTML = cache.length
    ? cache
        .map(
          (it) =>
            '<div class="row"><span class="tag">' + esc((CAT_CN[it.cat] || TAG_CN[it.tag] || it.tag || "") + (it.score ? " " + it.score : "")) +
            '</span><span class="t">' + esc(it.text || "") + "</span></div>",
        )
        .join("")
    : '<div class="empty">缓存是空的，点右上角「刷新素材」</div>';

  const src = s.sources || {};
  const keys = Object.keys(src);
  $("sources").innerHTML = keys.length
    ? keys.map((k) => '<div class="kv"><b>' + esc(k) + "</b><span>失败 " + src[k] + " 次</span></div>").join("")
    : '<div class="empty">各源正常</div>';
}

async function load() {
  try {
    const r = await bridge.apiGet("state");
    if (r && r.speech) {
      render(r.speech);
      showError("");
    } else {
      showError("接口返回异常");
    }
  } catch (e) {
    showError("读取失败：" + (e && e.message ? e.message : e) + "\n请从 AstrBot 后台的插件页打开这个页面。");
  }
}

async function refreshAll() {
  try {
    if (bridge.apiPost) {
      await bridge.apiPost("refresh", {});
    } else {
      await bridge.apiGet("refresh");
    }
    await load();
  } catch (e) {
    showError("刷新失败：" + (e && e.message ? e.message : e));
  }
}

(async function init() {
  if (!bridge) {
    showError("没有检测到 AstrBot 插件 SDK。请从「AstrBot 后台 → 插件 → 言谈」打开，不要直接访问页面地址。");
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
  $("refresh").addEventListener("click", refreshAll);
  await load();
  setInterval(load, 60000);
})();
