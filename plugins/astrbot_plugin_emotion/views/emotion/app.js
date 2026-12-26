/* 情感 · AstrBot 插件页面 */
const bridge = window.AstrBotPluginView || window.AstrBotPluginPage;
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const ORDER = ["joy", "anger", "sadness", "fear", "envy", "shy", "disgust", "affection"];
const CN = { joy: "喜", anger: "怒", sadness: "哀", fear: "惧", envy: "嫉", shy: "羞", disgust: "厌", affection: "亲" };
const STAGE_DESC = {
  "傲娇·硬撑": "嘴上不承认，行动上照顾人",
  "别扭": "偶尔承认，别扭地关心",
  "软下来": "直球、粘人、会撒娇",
  "炸毛": "顶嘴、短句、句尾带刺",
};
const TRAIT_COLOR = { 傲娇: "#ff6b81", 粘人: "#3ecf8e", 活泼: "#f5a623", 温柔: "#5b8cff", 毒舌: "#a78bfa", 想念: "#ff9ecd" };

function showError(msg) {
  const el = $("err");
  el.style.display = msg ? "block" : "none";
  el.textContent = msg || "";
}

/* ---------- 雷达 ---------- */
function radar(em) {
  const cx = 120, cy = 120, R = 90;
  let s = `<svg viewBox="0 0 240 240">`;
  for (const p of [20, 40, 60, 80, 100]) {
    const pts = ORDER.map((_, i) => {
      const a = -Math.PI / 2 + (i * Math.PI) / 4;
      const r = (R * p) / 100;
      return (cx + r * Math.cos(a)).toFixed(1) + "," + (cy + r * Math.sin(a)).toFixed(1);
    }).join(" ");
    s += `<polygon points="${pts}" fill="none" stroke="#2a3145" stroke-width="1"/>`;
  }
  ORDER.forEach((k, i) => {
    const a = -Math.PI / 2 + (i * Math.PI) / 4;
    const x = cx + R * Math.cos(a), y = cy + R * Math.sin(a);
    s += `<line x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" stroke="#2a3145" stroke-width="1"/>`;
    const lx = cx + (R + 17) * Math.cos(a), ly = cy + (R + 17) * Math.sin(a);
    const v = Math.round(em[k] || 0);
    s += `<text x="${lx.toFixed(1)}" y="${(ly - 2).toFixed(1)}" fill="#8b90a0" font-size="10" text-anchor="middle">${CN[k]}</text>`;
    s += `<text x="${lx.toFixed(1)}" y="${(ly + 8).toFixed(1)}" fill="#c9cdd9" font-size="9" text-anchor="middle">${v}</text>`;
  });
  const pts = ORDER.map((k, i) => {
    const a = -Math.PI / 2 + (i * Math.PI) / 4;
    const r = (R * Math.max(0, Math.min(100, em[k] || 0))) / 100;
    return (cx + r * Math.cos(a)).toFixed(1) + "," + (cy + r * Math.sin(a)).toFixed(1);
  }).join(" ");
  s += `<polygon points="${pts}" fill="rgba(91,140,255,.28)" stroke="#5b8cff" stroke-width="2"/>`;
  s += `</svg>`;
  return s;
}

/* ---------- 曲线 ---------- */
function curve(hist) {
  if (!hist || hist.length < 2) {
    return '<div class="muted-empty">还没有足够的历史快照，聊几天就有了</div>';
  }
  const W = 320, H = 110, pad = 6;
  const n = hist.length;
  const xs = (i) => pad + (i * (W - 2 * pad)) / Math.max(1, n - 1);
  const ys = (v) => H - pad - (Math.max(0, Math.min(100, v)) * (H - 2 * pad)) / 100;
  let s = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" style="width:100%;height:120px">`;
  for (const g of [25, 50, 75]) {
    s += `<line x1="${pad}" y1="${ys(g)}" x2="${W - pad}" y2="${ys(g)}" stroke="#232838" stroke-width="1" stroke-dasharray="3 4"/>`;
  }
  const lines = [
    ["joy", "#5b8cff"],
    ["sadness", "#a78bfa"],
    ["affection", "#3ecf8e"],
  ];
  for (const [k, color] of lines) {
    const pts = hist.map((h, i) => xs(i).toFixed(1) + "," + ys(h.em && h.em[k]).toFixed(1)).join(" ");
    s += `<polyline points="${pts}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
    const last = hist[hist.length - 1].em || {};
    s += `<circle cx="${xs(n - 1).toFixed(1)}" cy="${ys(last[k]).toFixed(1)}" r="2.5" fill="${color}"/>`;
  }
  s += `</svg>`;
  const first = hist[0].day || "", lastd = hist[hist.length - 1].day || "";
  return s + `<div class="legend"><span>${esc(first)}</span><span style="margin-left:auto">${esc(lastd)}</span></div>`;
}

function render(state) {
  const em = state.emotions || {};
  const p = state.persona || {};
  const t = p.traits || {};

  $("stage").firstChild.textContent = p.stage || "—";
  $("stageDesc").textContent = STAGE_DESC[p.stage] || "";
  const chips = [];
  chips.push(`<span class="chip">喜 ${Math.round(em.joy || 0)}</span>`);
  chips.push(`<span class="chip">亲 ${Math.round(em.affection || 0)}</span>`);
  chips.push(`<span class="chip">哀 ${Math.round(em.sadness || 0)}</span>`);
  chips.push(`<span class="chip">怒 ${Math.round(em.anger || 0)}</span>`);
  $("chips").innerHTML = chips.join("");

  $("radar").innerHTML = radar(em);
  $("traits").innerHTML = Object.keys(t)
    .map((k) => {
      const v = Math.max(0, Math.min(100, t[k]));
      const c = TRAIT_COLOR[k] || "#5b8cff";
      return (
        '<div class="trait"><span class="n">' + esc(k) + '</span><span class="bar"><i style="width:' + v +
        "%;background:" + c + '"></i></span><span class="v">' + Math.round(v) + "</span></div>"
      );
    })
    .join("");

  $("curve").innerHTML = curve(state.history || []);

  const ev = state.events || [];
  $("events").innerHTML = ev.length
    ? ev
        .map((e) => {
          const d = e.delta > 0 ? "pos" : "neg";
          const tm = new Date((e.t || 0) * 1000);
          const hh = String(tm.getHours()).padStart(2, "0");
          const mm = String(tm.getMinutes()).padStart(2, "0");
          return (
            '<div class="ev"><span class="d">' + (CN[e.dim] || e.dim) + '</span><span class="' + d + " " +
            (e.delta > 0 ? "" : "") + '">' + (e.delta > 0 ? "+" : "") + e.delta + '</span>' +
            '<span class="why">' + esc(e.why || "") + '</span><span class="t">' + tm.getMonth() + 1 + "-" +
            tm.getDate() + " " + hh + ":" + mm + "</span></div>"
          );
        })
        .join("")
    : '<div class="muted-empty">还没有情感事件</div>';

  const pro = state.proactive || [];
  $("proactive").innerHTML = pro.length
    ? pro
        .map((x) => {
          const tm = new Date((x.t || 0) * 1000);
          return (
            '<div class="pro">' + esc(x.text || "") + '<span>' + tm.getMonth() + 1 + "-" + tm.getDate() +
            " " + String(tm.getHours()).padStart(2, "0") + ":" + String(tm.getMinutes()).padStart(2, "0") + "</span></div>"
          );
        })
        .join("")
    : '<div class="muted-empty">最近没主动发过</div>';
}

async function load() {
  try {
    const r = await bridge.apiGet("state");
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
    showError("没有检测到 AstrBot 插件 SDK。请从「AstrBot 后台 → 插件 → 情感」打开，不要直接访问页面地址。");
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
  const btn = document.getElementById("refresh");
  if (btn) btn.addEventListener("click", load);
  await load();
  setInterval(load, 30000);
})();
