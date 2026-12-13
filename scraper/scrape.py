"""每小時執行一次：抓 PChome、momo、酷澎(經飛比)價格，更新歷史，輸出網頁用的 latest.json。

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


# ---------- momo、酷澎：經飛比價格公開搜尋頁 ----------
# momo 與酷澎本站都擋爬蟲(403)，改讀飛比的搜尋結果，
# 商品列上帶有 data-id="平台:商品編號"、data-title、data-price。

FEEBEE_ITEM = re.compile(
    r'data-id="(momoshop|coupang):([^"]+)"\s+data-title="([^"]*)"\s+'
    r'data-provider="(?:momoshop|coupang)"[^>]*data-price="([\d.]+)"[^>]*'
    r'data-compare-found-url="([^"]*)"', re.S)


def fetch_feebee():
    """一次抓飛比，同時取得 momo 與酷澎商品。回傳 (momo清單, 酷澎清單)。"""
    import html as html_mod
    from urllib.parse import parse_qs, urlparse
    out = {"momo": [], "coupang": []}
    seen_ids = set()
    fails = 0
    limits = {"momo": CONFIG["per_keyword"]["momo"],
              "coupang": CONFIG["per_keyword"]["coupang"]}
    provider_map = {"momoshop": "momo", "coupang": "coupang"}
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Referer": "https://feebee.com.tw/"})
    for cat, kw in keywords():
        if all(len(v) >= CONFIG["max_items_per_platform"] for v in out.values()):
            break
        r = None
        for attempt in range(2):
            try:
                r = s.get(f"https://feebee.com.tw/s/{quote(kw)}/", timeout=15)
                r.raise_for_status()
                break
            except Exception as e:
                log("feebee", kw, "失敗", attempt + 1, str(e)[:100])
                r = None
                time.sleep(5)
        if r is None:
            fails += 1
            if fails >= 3 and not any(out.values()):
                log("feebee 連續失敗，先放棄這次")
                break
            continue
        counts = {"momo": 0, "coupang": 0}
        for provider, code, title, price, compare_url in FEEBEE_ITEM.findall(r.text):
            plat = provider_map[provider]
            if counts[plat] >= limits[plat] or len(out[plat]) >= CONFIG["max_items_per_platform"]:
                continue
            price = to_int(price)
            if not price or f"{plat}:{code}" in seen_ids:
                continue
            seen_ids.add(f"{plat}:{code}")
            qs = parse_qs(urlparse(html_mod.unescape(compare_url)).query)
            img = (qs.get("image") or [""])[0]
            url = (qs.get("url") or [""])[0]
            if not url:
                url = (f"https://www.momoshop.com.tw/goods/GoodsDetail.jsp?i_code={code}"
                       if plat == "momo" else "https://www.tw.coupang.com/")
            out[plat].append({
                "id": f"{plat}:{code}", "p": plat, "n": html_mod.unescape(title),
                "img": img, "u": url, "c": cat, "price": price, "o": None,
            })
            counts[plat] += 1
        log("feebee", kw, counts)
        pause()
    return out["momo"], out["coupang"]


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
        momo_items, coupang_items = fetch_feebee()
        results.extend(momo_items)
        results.extend(coupang_items)
        status["momo"] = {"ok": bool(momo_items), "count": len(momo_items)}
        status["coupang"] = {"ok": bool(coupang_items), "count": len(coupang_items)}
    except Exception as e:
        traceback.print_exc()
        for k in ("momo", "coupang"):
            status.setdefault(k, {"ok": False, "count": 0, "error": str(e)[:200]})

    status["momo"]["source"] = "飛比"
    status["coupang"]["source"] = "飛比"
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
