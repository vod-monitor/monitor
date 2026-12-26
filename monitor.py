"""Probe the public MacCMS lists and build a portable static dashboard."""
import json
import re
import shutil
import socket
import ssl
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

CST = timezone(timedelta(hours=8))
HISTORY = Path("history.json")
UPDATES = Path("updates.json")
OUTPUT = Path("dist")


def read_sources():
    sources = json.loads(Path("sources.json").read_text())
    seen = set()
    for source in sources:
        api = source["api"]
        url = urlsplit(api)
        if (url.scheme not in ("http", "https") or not url.hostname or url.username
                or url.query or url.fragment or api in seen or not source["name"]):
            raise ValueError("请检查站点名称、公开接口地址及重复项")
        seen.add(api)
    if not sources:
        raise ValueError("站点列表为空")
    return sources


def parse_list(data, today):
    if not isinstance(data, dict) or str(data.get("code", 1)) != "1":
        return {"status": "error", "reason": "接口返回错误"}
    items = data.get("list")
    if not isinstance(items, list) or not items:
        return {"status": "error", "reason": "列表为空或格式错误"}
    if not all(isinstance(row, dict) and row.get("vod_id") and row.get("vod_name") for row in items):
        return {"status": "error", "reason": "缺少资源字段"}
    total = str(data.get("total", ""))
    result = {"status": "ok", "total": int(total) if re.fullmatch(r"[0-9]{1,12}", total) else None}
    # A full page of recent records only proves a lower bound.
    dates = [str(row.get("vod_time", ""))[:10] for row in items]
    if all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) for day in dates):
        result["today"] = dates.count(today)
        result["more"] = result["total"] is None or len(items) < result["total"]
        if dates == sorted(dates, reverse=True) and dates[-1] < today:
            result["more"] = False
    return result


def fetch(api, page=1, hours=None):
    query = f"?ac=list&pg={page}"
    if hours:
        query += f"&h={hours}"
    request = Request(api + query, headers={
        "User-Agent": "VOD-Status/1.0 (+https://github.com/vod-monitor/monitor)",
        "Accept": "application/json",
    })
    with urlopen(request, timeout=10) as response:
        body = response.read(1024 * 1024 + 1)
    if len(body) > 1024 * 1024:
        raise ValueError("response too large")
    return json.loads(body)


def count_today(api, now, result):
    # MacCMS h is a rolling hour window. Remove yesterday's spillover on its last page.
    day = now.date().isoformat()
    window = fetch(api, hours=now.hour + 1)
    summary = parse_list(window, day)
    total = summary.get("total")
    if not total or total < result["today"] or total == result["total"]:
        return
    last = int(window["pagecount"])
    tail = window if last == 1 else fetch(api, last, now.hour + 1)
    size = len(window["list"])
    if total != (last - 1) * size + len(tail["list"]):
        return
    count = parse_list(tail, day).get("today")
    if count == 0 and last > 1:
        # A short last page can be entirely from yesterday.
        last -= 1
        tail = window if last == 1 else fetch(api, last, now.hour + 1)
        count = parse_list(tail, day).get("today")
    if count and int(tail["page"]) == last and int(tail["total"]) == total:
        result["today"] = (last - 1) * size + count
        result["more"] = False


def collect_updates(api, data, result, state, now):
    today = now.date().isoformat()
    stamp = int(now.timestamp())
    classes = data.get("class")
    categories = {}
    for row in classes if isinstance(classes, list) else []:
        if not isinstance(row, dict) or not isinstance(row.get("type_name"), str):
            continue
        name = row["type_name"].strip()
        key = str(row.get("type_id") or name)
        if name:
            categories[key] = {"id": key, "name": name, "parent": str(row.get("type_pid") or "0")}
    if categories:
        state.update(categories=list(categories.values()), categoryTime=stamp, partial=False)
    elif state.get("partial"):
        categories = {c["id"]: c for c in state["categories"]}

    daily = state.setdefault("daily", {})
    if "today" in result:
        daily.setdefault(today, {})

    # Read only recent list pages. Stop at the previous poll or after five pages.
    since = state.get("since", today)
    state["since"] = now.strftime("%Y-%m-%d %H:%M:%S")
    progress = state.setdefault("progress", {})
    visited = set()
    observed = 0
    infer_categories = not state.get("categories") or state.get("partial")
    for page in range(1, 6):
        if page > 1:
            try:
                data = fetch(api, page)
            except (OSError, HTTPException, ValueError, RecursionError):
                break
            if parse_list(data, today)["status"] != "ok" or str(data.get("page")) != str(page):
                break
        items = data["list"]
        for row in items:
            key = str(row["vod_id"])
            if key in visited:
                continue
            visited.add(key)
            if infer_categories:
                name = row.get("type_name")
                name = name.strip() if isinstance(name, str) else ""
                category = str(row.get("type_id") or name)
                if category and (name or category.isdigit() and category not in categories):
                    categories[category] = {"id": category, "name": name or f"分类 #{category}", "parent": "0"}
            day = str(row.get("vod_time", ""))[:10]
            observed += day == today
            note = str(row.get("vod_remarks", "")).strip()
            match = re.fullmatch(r"(?:更新至第?|第)([0-9]{1,4})集(?:完结)?", note)
            if not match or not int(match[1]):
                continue
            current = int(match[1])
            previous = progress.get(key)
            if previous and day in daily and current >= previous[0]:
                delta = current - previous[0]
                if delta or day == today:
                    record = daily[day]
                    record["episodes"] = record.get("episodes", 0) + delta
            # A reset to a lower number must not count the same episodes again.
            progress[key] = [max(previous[0], current) if previous else current, today]
        if (str(data.get("pagecount", page)) == str(page)
                or str(items[-1].get("vod_time", "")) < since):
            break

    if infer_categories and categories:
        state.update(categories=list(categories.values()), categoryTime=stamp, partial=True)
    if "today" in result:
        if observed > result["today"]:
            result.update(today=observed, more=True)
        # Snapshots are cumulative, not increments. Keep the strongest reading.
        sample = daily[today]
        if not result["more"] or result["today"] > sample.get("items", -1):
            sample.update(items=result["today"], more=result["more"], time=stamp)
        else:
            result.update(today=sample["items"], more=sample["more"])


def probe(source, state=None):
    if state is None:
        state = {}
    start = time.monotonic()
    now = datetime.now(CST)
    try:
        data = fetch(source["api"])
        result = parse_list(data, now.date().isoformat())
    except HTTPError as exc:
        status = "limited" if exc.code in (401, 403, 429) else "error"
        result = {"status": status, "reason": f"HTTP {exc.code}"}
    except (ValueError, RecursionError):
        result = {"status": "error", "reason": "响应无效或超过 1 MiB"}
    except (OSError, HTTPException) as exc:
        cause = getattr(exc, "reason", exc)
        reason = "连接失败"
        if isinstance(cause, TimeoutError):
            reason = "请求超时"
        elif isinstance(cause, ssl.SSLError):
            reason = "TLS 验证失败"
        elif isinstance(cause, socket.gaierror):
            reason = "域名解析失败"
        result = {"status": "offline", "reason": reason}
    elapsed = round((time.monotonic() - start) * 1000)
    if result.get("more") and result["today"]:
        try:
            count_today(source["api"], now, result)
        except (OSError, HTTPException, ValueError, TypeError, KeyError, RecursionError):
            pass  # Optional date filters must not change a successful health check.
    cutoff = (now.date() - timedelta(days=29)).isoformat()
    state["progress"] = {k: v for k, v in state.get("progress", {}).items() if v[1] >= cutoff}
    state["daily"] = {d: row for d, row in state.get("daily", {}).items() if d >= cutoff}
    if result["status"] == "ok":
        collect_updates(source["api"], data, result, state, now)
    return {**source, **result, "ms": elapsed, "daily": state["daily"],
            "partial": state.get("partial", False),
            "categories": state.get("categories", []), "categoryTime": state.get("categoryTime")}


def update_history(previous, results, now):
    history = {}
    for site in results:
        samples = previous.get(site["api"], [])
        samples = [row for row in samples if now - 30 * 86400 < row[0] < now]
        samples.append([now, site["status"], site["ms"]])
        history[site["api"]] = samples
    return history


def build(results, history, now):
    OUTPUT.mkdir(exist_ok=True)
    snapshot = {"time": now, "sites": results}
    (OUTPUT / "latest.json").write_text(json.dumps(snapshot, ensure_ascii=False))
    snapshot["history"] = history
    page = Path("web/index.html").read_text()
    page = page.replace("/* STYLE */", Path("web/style.css").read_text())
    page = page.replace("/* SCRIPT */", Path("web/app.js").read_text())
    for icon in Path("web/icons").glob("*.svg"):
        page = page.replace("{{" + icon.stem + "}}", icon.read_text())
    payload = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    (OUTPUT / "index.html").write_text(page.replace("/* DATA */", payload))
    shutil.copy("web/icons/LICENSE", OUTPUT / "LICENSE.icons.txt")
    shutil.copy("LICENSE.sources", OUTPUT / "LICENSE.sources.txt")


if __name__ == "__main__":
    previous = json.loads(HISTORY.read_text()) if HISTORY.exists() else {}
    old = json.loads(UPDATES.read_text()) if UPDATES.exists() else {}
    sources = read_sources()
    updates = {s["api"]: old.get(s["api"], {}) for s in sources}
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(probe, sources, updates.values()))
    now = int(time.time())
    print(dict(Counter(site["status"] for site in results)))
    history = update_history(previous, results, now)
    build(results, history, now)
    HISTORY.write_text(json.dumps(history, separators=(",", ":")))
    UPDATES.write_text(json.dumps(updates, ensure_ascii=False, separators=(",", ":")))
