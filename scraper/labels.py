"""價格歷史與標籤判斷。

價格歷史用「區段」存：[開始秒, 最後看到秒, 價格]。
同一價格連續出現就延長區段，價格變了或中斷太久就開新區段，檔案才不會越長越大。
"""

HOUR = 3600
DAY = 86400


def add_observation(item, ts, price, gap_seconds):
    spans = item.setdefault("h", [])
    if spans and spans[-1][2] == price and ts - spans[-1][1] <= gap_seconds:
        spans[-1][1] = ts
    else:
        spans.append([ts, ts, price])
    item.setdefault("f", ts)
    item["ls"] = ts


def prune(item, now, keep_days):
    cutoff = now - keep_days * DAY
    item["h"] = [s for s in item.get("h", []) if s[1] >= cutoff]


def common_price(spans, now, window_days):
    """近 window_days 天出現時間最久的價格，回傳 (價格, 涵蓋秒數)。每次觀察至少算 1 小時。"""
    start = now - window_days * DAY
    weight = {}
    coverage = 0
    for s0, s1, p in spans:
        a = max(s0, start)
        b = min(s1 + HOUR, now + HOUR)
        if b <= a:
            continue
        w = b - a
        weight[p] = weight.get(p, 0) + w
        coverage += w
    if not weight:
        return None, 0
    best = max(weight.items(), key=lambda kv: (kv[1], kv[0]))[0]
    return best, coverage


def evaluate(item, now, rules):
    spans = item.get("h", [])
    if not spans:
        return None
    price = spans[-1][2]
    labels = []
    glitch_from = None

    # 疑似標錯價：相鄰兩次觀察(間隔不超過 glitch_window_minutes)價格掉到一半以下，
    # 而且現在還維持在那個低價。標籤保留 glitch_label_hours 小時。
    window = rules["glitch_window_minutes"] * 60
    since = now - rules["glitch_label_hours"] * HOUR
    for i in range(len(spans) - 1, 0, -1):
        cur, prev = spans[i], spans[i - 1]
        if cur[0] < since:
            break
        if (cur[0] - prev[1] <= window
                and cur[2] <= rules["glitch_ratio"] * prev[2]
                and price <= rules["glitch_ratio"] * prev[2]):
            labels.append("疑似標錯價")
            glitch_from = prev[2]
            break

    # 歷史新低：比近 30 天(不含目前這段)的最低價還低。資料不足 low_min_history_hours 不判斷。
    low_cut = now - rules["low_window_days"] * DAY
    earlier = [s[2] for s in spans[:-1] if s[1] >= low_cut]
    tracked = now - item.get("f", now)
    if earlier and tracked >= rules["low_min_history_hours"] * HOUR and price < min(earlier):
        labels.append("歷史新低")

    # 大降價：比近 7 天常見價低 40% 以上。涵蓋不足 drop_min_history_hours 不判斷。
    common, coverage = common_price(spans, now, rules["drop_window_days"])
    has_common = common is not None and coverage >= rules["drop_min_history_hours"] * HOUR
    if has_common and price <= rules["drop_ratio"] * common:
        labels.append("大降價")

    ref, ref_type = None, None
    if has_common:
        ref, ref_type = common, "常見價"
    elif item.get("o") and item["o"] > price:
        ref, ref_type = item["o"], "原價"

    drop = 0.0
    if ref and ref > price:
        drop = (ref - price) / ref
    if glitch_from:
        drop = max(drop, (glitch_from - price) / glitch_from)

    return {
        "price": price,
        "ref": ref,
        "refType": ref_type,
        "drop": round(drop * 100, 1),
        "labels": labels,
        "since": spans[-1][0],
    }
