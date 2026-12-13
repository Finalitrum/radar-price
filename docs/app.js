(() => {
  const PLATFORM = { coupang: "酷澎", pchome: "PChome", momo: "momo" };
  const LABELS = [["疑似標錯價", "l-glitch"], ["歷史新低", "l-low"], ["大降價", "l-drop"]];
  const store = {
    get: (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
    set: (k, v) => localStorage.setItem(k, JSON.stringify(v)),
  };

  let data = { items: [], status: {}, categories: [], updated: null, cronMinute: 7 };
  let favs = store.get("radar.favs", {});      // id -> 收藏當下的價格
  let hidden = store.get("radar.hidden", {});  // id -> true
  const state = { view: "all", q: "", platform: "", category: "", label: "", sort: "drop" };

  const $ = (s) => document.querySelector(s);
  const money = (n) => "$" + Number(n).toLocaleString("zh-TW");
  const tilt = (s) => { let h = 0; for (const c of s) h = (h * 31 + c.charCodeAt(0)) | 0; return ((Math.abs(h) % 7) - 3); };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  async function load() {
    try {
      const r = await fetch("data/latest.json?t=" + Date.now(), { cache: "no-store" });
      if (r.ok) data = await r.json();
    } catch { /* 保留舊資料 */ }
    render();
  }

  function baseList() {
    const q = state.q.trim().toLowerCase();
    return data.items.filter((it) => {
      if (state.view === "fav" && !(it.id in favs)) return false;
      if (state.view === "hidden" ? !hidden[it.id] : hidden[it.id]) return false;
      if (q && !it.n.toLowerCase().includes(q)) return false;
      return true;
    });
  }

  const match = (it, skip) =>
    (skip === "platform" || !state.platform || it.p === state.platform) &&
    (skip === "category" || !state.category || it.c === state.category) &&
    (skip === "label" || !state.label || it.labels.includes(state.label));

  function chips(el, key, options, base) {
    el.innerHTML = "";
    const pool = base.filter((it) => match(it, key));
    for (const [value, text, test, note] of options) {
      const b = document.createElement("button");
      b.className = "chip" + (state[key] === value ? " on" : "");
      const n = value ? pool.filter(test).length : pool.length;
      b.innerHTML = `${esc(text)}<span class="n">${note ?? n}</span>`;
      b.onclick = () => { state[key] = state[key] === value ? "" : value; render(); };
      el.appendChild(b);
    }
  }

  function renderPanel(base) {
    const st = data.status || {};
    chips($("#fPlatform"), "platform", [
      ["", "全部", null],
      ...Object.entries(PLATFORM).map(([k, v]) => [k, v, (it) => it.p === k,
        st[k] && !st[k].ok && !data.items.some((it) => it.p === k) ? "暫無資料" : undefined]),
    ], base);
    const cats = data.categories?.length ? data.categories : [...new Set(data.items.map((it) => it.c))];
    chips($("#fCategory"), "category", [["", "全部", null], ...cats.map((c) => [c, c, (it) => it.c === c])], base);
    chips($("#fLabel"), "label", [["", "全部", null], ...LABELS.map(([l]) => [l, l, (it) => it.labels.includes(l)])], base);
    const active = ["q", "platform", "category", "label"].filter((k) => state[k]).length + (state.sort !== "drop" ? 1 : 0);
    $("#activeCount").hidden = !active;
    $("#activeCount").textContent = active;
  }

  function sorted(list) {
    const by = {
      drop: (a, b) => b.drop - a.drop || a.price - b.price,
      priceAsc: (a, b) => a.price - b.price,
      priceDesc: (a, b) => b.price - a.price,
      recent: (a, b) => b.since - a.since,
    }[state.sort];
    return list.slice().sort(by);
  }

  function card(it) {
    const saved = favs[it.id];
    const cheaper = typeof saved === "number" && it.price < saved;
    const el = document.createElement("article");
    el.className = "card" + (cheaper ? " cheaper" : "");
    const labels = LABELS.filter(([l]) => it.labels.includes(l))
      .map(([l, cls]) => `<span class="label ${cls}" style="transform:rotate(${tilt(it.id + l)}deg)">${l}</span>`).join("");
    const favTag = cheaper ? `<span class="label l-fav">比收藏時便宜 ${money(saved - it.price)}</span>` : "";
    const ref = it.ref ? `${it.refType} <s>${money(it.ref)}</s>` : "原價/常見價 暫無資料";
    const pct = it.drop > 0 ? `<span class="pct">-${Math.round(it.drop)}%</span>` : "";
    const img = it.img
      ? `<img src="${esc(it.img)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'noimg',textContent:'暫無圖片'}))">`
      : `<div class="noimg">暫無圖片</div>`;
    el.innerHTML = `
      <div class="thumb">${img}<span class="plat ${it.p}">${PLATFORM[it.p]}</span></div>
      <div class="labels">${favTag}${labels}</div>
      <div class="name" title="${esc(it.n)}">${esc(it.n)}</div>
      <div class="prices"><span class="now">${money(it.price)}</span><span class="ref">${ref}</span>${pct}</div>
      <div class="actions">
        <button class="icon fav ${it.id in favs ? "on" : ""}" title="收藏">${it.id in favs ? "★" : "☆"}</button>
        <button class="icon hide" title="${hidden[it.id] ? "還原" : "不感興趣"}">${hidden[it.id] ? "↺" : "✕"}</button>
        <a class="buy ${it.p}" href="${esc(it.u)}" target="_blank" rel="noopener noreferrer">去${PLATFORM[it.p]}搶</a>
      </div>`;
    el.querySelector(".fav").onclick = () => {
      if (it.id in favs) delete favs[it.id]; else favs[it.id] = it.price;
      store.set("radar.favs", favs); render();
    };
    el.querySelector(".hide").onclick = () => {
      if (hidden[it.id]) delete hidden[it.id]; else hidden[it.id] = true;
      store.set("radar.hidden", hidden); render();
    };
    return el;
  }

  function render() {
    const base = baseList();
    renderPanel(base);
    const list = sorted(base.filter((it) => match(it)));
    const grid = $("#grid");
    grid.innerHTML = "";
    list.forEach((it) => grid.appendChild(card(it)));
    $("#empty").hidden = list.length > 0;

    $("#favCount").textContent = data.items.filter((it) => it.id in favs).length;
    $("#hiddenCount").textContent = data.items.filter((it) => hidden[it.id]).length;
    document.querySelectorAll(".views .chip").forEach((b) => b.classList.toggle("on", b.dataset.view === state.view));

    $("#updated").textContent = data.updated
      ? new Date(data.updated * 1000).toLocaleString("zh-TW", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false })
      : "暫無資料";

    const src = data.status?.coupang?.source;
    $("#foot").textContent = src ? `酷澎價格來自 ${src} 公開比價資料` : "";
  }

  function tick() {
    const now = new Date();
    const next = new Date(now);
    next.setUTCMinutes(data.cronMinute ?? 7, 0, 0);
    if (next <= now) next.setUTCHours(next.getUTCHours() + 1);
    const s = Math.floor((next - now) / 1000);
    $("#countdown").textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }

  // 事件
  $("#menuBtn").onclick = (e) => {
    const p = $("#panel");
    p.hidden = !p.hidden;
    e.currentTarget.setAttribute("aria-expanded", String(!p.hidden));
  };
  document.addEventListener("click", (e) => {
    if (!e.target.isConnected) return;
    const p = $("#panel");
    if (!p.hidden && !p.contains(e.target) && !$("#menuBtn").contains(e.target)) {
      p.hidden = true; $("#menuBtn").setAttribute("aria-expanded", "false");
    }
  });
  $("#q").oninput = (e) => { state.q = e.target.value; render(); };
  $("#sort").onchange = (e) => { state.sort = e.target.value; render(); };
  $("#clear").onclick = () => {
    Object.assign(state, { q: "", platform: "", category: "", label: "", sort: "drop" });
    $("#q").value = ""; $("#sort").value = "drop"; render();
  };
  document.querySelectorAll(".views .chip").forEach((b) => (b.onclick = () => { state.view = b.dataset.view; render(); }));

  load();
  tick();
  setInterval(tick, 1000);
  setInterval(load, 5 * 60 * 1000);
})();
