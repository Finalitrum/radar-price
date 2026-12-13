"""每小時執行一次：抓 PChome、momo、酷澎(經 FindPrice)價格，更新歷史，輸出網頁用的 latest.json。

抓不到的平台不會補假資料，網頁上會顯示暫無資料。
"""

import json
import random
import re
import sys
import time
import traceback
from pathlib import Path
from urllib.parse import quote

import requests

from labels import add_observation, evaluate, prune

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "scraper" / "config.json").read_text(encoding="utf-8"))
HISTORY_PATH = ROOT / "data" / "history.json"
LATEST_PATH = ROOT / "docs" / "data" / "latest.json"
DEBUG_DIR = ROOT / "debug"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
EXCLUDE = re.compile("|".join(re.escape(p) for p in CONFIG["exclude_title_patterns"]), re.I)


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def pause():
    time.sleep(random.uniform(*CONFIG["delay_seconds"]))


def to_int(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    digits = re.sub(r"[^\d]", "", str(v))
    return int(digits) if digits else None


def keywords():
    for cat, kws in CONFIG["categories"].items():
        for kw in kws:
            yield cat, kw


def save_debug(name, html):
    DEBUG_DIR.mkdir(exist_ok=True)
    (DEBUG_DIR / f"{name}.html").write_text(html, encoding="utf-8")


# ---------- PChome：公開搜尋 API ----------

def fetch_pchome():
    out = []
    limit = CONFIG["per_keyword"]["pchome"]
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Referer": "https://24h.pchome.com.tw/"})
    for cat, kw in keywords():
        if len(out) >= CONFIG["max_items_per_platform"]:
            break
        r = s.get("https://ecshweb.pchome.com.tw/search/v3.3/all/results",
                  params={"q": kw, "page": 1, "sort": "sale/dc"}, timeout=30)
        r.raise_for_status()
        prods = (r.json() or {}).get("prods") or []
        n = 0
        for p in prods:
            pid, price = p.get("Id"), to_int(p.get("price"))
            if not pid or not price:
                continue
            pic = p.get("picB") or p.get("picS") or ""
            orig = to_int(p.get("originPrice"))
            out.append({
                "id": f"pchome:{pid}", "p": "pchome", "n": p.get("name") or "",
                "img": ("https://cs-a.ecimg.tw" + pic) if pic.startswith("/") else pic,
                "u": f"https://24h.pchome.com.tw/prod/{pid}",
                "c": cat, "price": price, "o": orig if orig and orig > price else None,
            })
            n += 1
            if n >= limit:
                break
        log("pchome", kw, n)
        pause()
    return out


# ---------- momo、FindPrice：用無頭瀏覽器讀搜尋頁 ----------

MOMO_JS = r"""
(limit) => {
  const out = [], seen = new Set();
  const codeOf = h => (h.match(/i_code=(\d+)/) || [])[1];
  for (const a of document.querySelectorAll('a[href*="i_code="]')) {
    const code = codeOf(a.href);
    if (!code || seen.has(code)) continue;
    let el = a, card = null;
    for (let i = 0; i < 8 && el; i++) {
      if (/\$\s*[\d,]+/.test(el.innerText || '') && el.querySelector('img')) { card = el; break; }
      el = el.parentElement;
    }
    if (!card) continue;
    const codes = new Set([...card.querySelectorAll('a[href*="i_code="]')].map(x => codeOf(x.href)));
    if (codes.size > 1) continue;
    const text = card.innerText || '';
    const pm = text.match(/\$\s*([\d,]+)/);
    if (!pm) continue;
    let name = '';
    const named = card.querySelector('[class*="prdName"],[class*="goodsName"],[class*="prdname"]');
    if (named) name = named.innerText.trim();
    if (!name) {
      const lines = text.split('\n').map(s => s.trim())
        .filter(s => s && !s.includes('$') && !/總銷量|評價|登記|折價券|贈品/.test(s));
      name = lines.sort((x, y) => y.length - x.length)[0] || '';
    }
    const imgs = [...card.querySelectorAll('img')];
    const src = i => i.getAttribute('src') || i.dataset.src || i.getAttribute('data-original') || '';
    const img = imgs.find(i => /goodsimg/.test(src(i))) || imgs[0];
    seen.add(code);
    out.push({ code, name, price: pm[1], img: img ? src(img) : '' });
    if (out.length >= limit) break;
  }
  return out;
}
"""

FINDPRICE_JS = r"""
(limit) => {
  const out = [], seen = new Set();
  const goOf = h => (h.match(/\/go\/([^/?#]+)/) || [])[1];
  let side = null;
  for (const el of document.querySelectorAll('div,span,h2,h3')) {
    if ((el.textContent || '').trim() === '熱門搜尋商品') {
      side = el;
      while (side && !side.querySelector('a[href*="/go/"]')) side = side.parentElement;
      break;
    }
  }
  for (const logo of document.querySelectorAll('img[alt*="Coupang"]')) {
    let el = logo.parentElement, card = null;
    for (let i = 0; i < 8 && el; i++) {
      if (el.querySelector('a[href*="/go/"]') && /\$\s*[\d,]+/.test(el.innerText || '')) { card = el; break; }
      el = el.parentElement;
    }
    if (!card || (side && side.contains(card))) continue;
    const anchors = [...card.querySelectorAll('a[href*="/go/"]')];
    const codes = new Set(anchors.map(a => goOf(a.href)));
    if (codes.size !== 1) continue;
    const code = [...codes][0];
    if (!code || seen.has(code)) continue;
    const text = card.innerText || '';
    const priceLine = (text.match(/\$[^\n]*/) || [''])[0];
    if (/[～~]/.test(priceLine) || /商品選項/.test(text) || (/分期/.test(text) && /每期/.test(text))) continue;
    const pm = priceLine.match(/\$\s*([\d,]+)/);
    if (!pm) continue;
    const named = anchors.map(a => (a.textContent || '').trim()).sort((x, y) => y.length - x.length)[0] || '';
    const pic = anchors.map(a => a.querySelector('img')).find(Boolean);
    const src = pic ? (pic.getAttribute('src') || pic.dataset.src || pic.getAttribute('data-original') || '') : '';
    seen.add(code);
    out.push({ code, name: named, price: pm[1], img: src, url: anchors[0].href });
    if (out.length >= limit) break;
  }
  return out;
}
"""


def open_page(page, url, name):
    resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(3000)
    for _ in range(4):
        page.mouse.wheel(0, 2500)
        page.wait_for_timeout(700)
    status = resp.status if resp else 0
    title = page.title()
    if status >= 400 or "Access Denied" in title:
        save_debug(name, page.content())
        raise RuntimeError(f"{url} 回應 {status} {title}")
    return page


def fetch_momo(page):
    out = []
    limit = CONFIG["per_keyword"]["momo"]
    for i, (cat, kw) in enumerate(keywords()):
        if len(out) >= CONFIG["max_items_per_platform"]:
            break
        url = f"https://www.momoshop.com.tw/search/searchShop.jsp?keyword={quote(kw)}&searchType=1"
        open_page(page, url, f"momo-{i}")
        rows = page.evaluate(MOMO_JS, limit)
        if not rows:
            save_debug(f"momo-empty-{i}", page.content())
        for r in rows:
            price = to_int(r["price"])
            if not price:
                continue
            img = r["img"] or ""
            if img.startswith("//"):
                img = "https:" + img
            out.append({
                "id": f"momo:{r['code']}", "p": "momo", "n": r["name"], "img": img,
                "u": f"https://www.momoshop.com.tw/goods/GoodsDetail.jsp?i_code={r['code']}",
                "c": cat, "price": price, "o": None,
            })
        log("momo", kw, len(rows))
        pause()
    return out


def fetch_coupang_via_findprice(page):
    out = []
    limit = CONFIG["per_keyword"]["coupang"]
    for i, (cat, kw) in enumerate(keywords()):
        if len(out) >= CONFIG["max_items_per_platform"]:
            break
        url = f"https://www.findprice.com.tw/g/{quote(kw)}"
        open_page(page, url, f"findprice-{i}")
        rows = page.evaluate(FINDPRICE_JS, limit)
        if not rows:
            save_debug(f"findprice-empty-{i}", page.content())
        for r in rows:
            price = to_int(r["price"])
            if not price:
                continue
            img = r["img"] or ""
            if img.startswith("//"):
                img = "https:" + img
            out.append({
                "id": f"coupang:{r['code']}", "p": "coupang", "n": r["name"], "img": img,
                "u": r["url"].split("&k=")[0], "c": cat, "price": price, "o": None,
            })
        log("coupang(findprice)", kw, len(rows))
        pause()
    return out


def run_browser_sources(status, results):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(user_agent=UA, locale="zh-TW", timezone_id="Asia/Taipei",
                                  viewport={"width": 1366, "height": 900})
        ctx.route("**/*", lambda route: route.abort()
                  if route.request.resource_type in ("image", "font", "media") else route.continue_())
        page = ctx.new_page()
        for key, fn in (("momo", fetch_momo), ("coupang", fetch_coupang_via_findprice)):
            try:
                items = fn(page)
                results.extend(items)
                status[key] = {"ok": bool(items), "count": len(items)}
            except Exception as e:  # 單一平台失敗不影響其他平台
                traceback.print_exc()
                status[key] = {"ok": False, "count": 0, "error": str(e)[:200]}
        browser.close()


# ---------- 歷史檔：一行一件商品，git diff 比較小 ----------

def load_history():
    if not HISTORY_PATH.exists():
        return {}
    data = json.loads(HISTORY_PATH.read_text(encoding="utf-8") or "{}")
    return data.get("items", {})


def save_history(items, now):
    lines = [f'  {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False, separators=(",", ":"))}'
             for k, v in sorted(items.items())]
    body = ",\n".join(lines)
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(f'{{"updated":{now},"items":{{\n{body}\n}}}}\n', encoding="utf-8")


def main():
    status, results = {}, []
    try:
        items = fetch_pchome()
        results.extend(items)
        status["pchome"] = {"ok": bool(items), "count": len(items)}
    except Exception as e:
        traceback.print_exc()
        status["pchome"] = {"ok": False, "count": 0, "error": str(e)[:200]}

    try:
        run_browser_sources(status, results)
    except Exception as e:
        traceback.print_exc()
        for k in ("momo", "coupang"):
            status.setdefault(k, {"ok": False, "count": 0, "error": str(e)[:200]})

    status["coupang"]["source"] = "FindPrice"
    log("status", json.dumps(status, ensure_ascii=False))
    if not any(s["ok"] for s in status.values()):
        log("三個平台都沒抓到資料，這次不更新檔案")
        sys.exit(1)

    now = int(time.time())
    hist = load_history()
    seen = set()
    for r in results:
        if r["id"] in seen or not r["n"] or EXCLUDE.search(r["n"]):
            continue
        seen.add(r["id"])
        it = hist.setdefault(r["id"], {})
        it.update({"p": r["p"], "n": r["n"], "u": r["u"], "c": r["c"], "o": r["o"]})
        if r["img"]:
            it["img"] = r["img"]
        add_observation(it, now, r["price"], CONFIG["span_gap_minutes"] * 60)

    keep_days = max(CONFIG["rules"]["low_window_days"], CONFIG["rules"]["drop_window_days"]) + 1
    for k in list(hist):
        it = hist[k]
        prune(it, now, keep_days)
        if not it["h"] or now - it.get("ls", 0) > CONFIG["keep_unseen_days"] * 86400:
            del hist[k]

    out = []
    show_after = now - CONFIG["show_unseen_hours"] * 3600
    for k, it in hist.items():
        if it.get("ls", 0) < show_after or EXCLUDE.search(it.get("n", "")):
            continue
        ev = evaluate(it, it["ls"], CONFIG["rules"])
        if not ev:
            continue
        out.append({"id": k, "p": it["p"], "n": it["n"], "img": it.get("img", ""), "u": it["u"],
                    "c": it["c"], "seen": it["ls"], **ev})

    save_history(hist, now)
    LATEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    LATEST_PATH.write_text(json.dumps({
        "updated": now,
        "cronMinute": CONFIG["cron_minute"],
        "status": status,
        "categories": list(CONFIG["categories"].keys()),
        "items": out,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log("寫入", len(out), "件商品")


if __name__ == "__main__":
    main()
