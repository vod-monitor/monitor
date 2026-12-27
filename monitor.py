"""Probe the public MacCMS lists and build a portable static dashboard."""
import json
import re
import socket
import ssl
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urljoin, urlsplit

from directory import API, CACHE, HOST, public_connection, read_sources, validate

from render import CST, render_site

HISTORY = Path("history.json")
UPDATES = Path("updates.json")
OUTPUT = Path("dist")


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


def fetch(api, page=1, hours=None, *, category=None):
    query = f"?ac=detail&pg=1&t={category}" if category else f"?ac=list&pg={page}"
    if hours:
        query += f"&h={hours}"
    for _ in range(4):
        if not API.fullmatch(api):
            raise ValueError("unsafe API")
        url = urlsplit(api)
        conn = public_connection(url.hostname, url.scheme == "https")
        try:
            conn.request("GET", url.path + query, headers={
                "User-Agent": "VOD-Status/1.0 (+https://github.com/vod-monitor/monitor)",
                "Accept": "application/json",
            })
            response = conn.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                target = urljoin(api, response.getheader("Location") or "")
                api = target.removesuffix(query)
                if url.scheme == "https" and not api.startswith("https://"):
                    raise ValueError("HTTPS downgrade")
                continue
            if response.status != 200:
                raise HTTPError(api, response.status, "probe failed", {}, None)
            body = response.read(1024 * 1024 + 1)
            break
        finally:
            conn.close()
    else:
        raise ValueError("too many redirects")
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
    changed = set()
    complete = False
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
            if str(row.get("vod_time", "")) >= since:
                changed.add(str(row.get("type_id")))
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
            complete = True
            break

    # A gap in the update window means any category could have changed.
    for key, video in state.get("videos", {}).items():
        if not complete or key in changed:
            video["pending"] = True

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


def latest_video(data, category):
    if not isinstance(data, dict) or str(data.get("code", 1)) != "1" or not isinstance(data.get("list"), list):
        raise ValueError("invalid detail response")
    if not data["list"]:
        return {}
    rows = [r for r in data["list"] if isinstance(r, dict) and str(r.get("type_id")) == category
            and isinstance(r.get("vod_name"), str) and r["vod_name"].strip()]
    if not rows:
        raise ValueError("category filter ignored")
    rows.sort(key=lambda r: str(r.get("vod_time", "")), reverse=True)
    for row in rows:
        streams = row.get("vod_play_url")
        if not isinstance(streams, str):
            continue
        for line in streams.split("$$$"):
            # Prefer the latest episode on the first HLS line over web player links.
            for entry in reversed(line.split("#")):
                episode, _, url = entry.rpartition("$")
                url = url.strip()
                if not re.fullmatch(r"https?://" + HOST + r"/[^\s\\?#]*\.m3u8(?:\?[^\s\\#]*)?", url, re.I):
                    continue
                if any(re.search(r"token|secret|passw|auth|sign|^sig$|^key$", key, re.I)
                       for key, _ in parse_qsl(urlsplit(url).query)):
                    continue
                return dict(title=row["vod_name"].strip(), episode=episode.strip(), url=url)
    return {"title": rows[0]["vod_name"].strip()}


def collect_videos(site, state, deadline):
    # Refresh changed categories hourly and recheck quiet categories once a day.
    parents = {c["parent"] for c in site["categories"]}
    keys = [c["id"] for c in site["categories"]
            if c["id"] not in parents and re.fullmatch(r"[1-9][0-9]{0,11}", c["id"])]
    previous = state.get("videos", {})
    videos = {key: previous[key] for key in keys if key in previous}
    site["videos"] = state["videos"] = videos
    if site["status"] != "ok":
        return
    now = int(time.time())
    for key in sorted(keys, key=lambda k: videos.get(k, {}).get("checked", 0)):
        if time.monotonic() >= deadline:
            break
        cached = videos.get(key)
        if cached and not cached.get("pending") and now - cached["checked"] < 86400:
            continue
        try:
            video = latest_video(fetch(site["api"], category=key), key)
        except HTTPError as exc:
            if exc.code in (401, 403, 429):
                break
            continue
        except (OSError, HTTPException):
            break
        except (ValueError, RecursionError):
            continue
        videos[key] = dict(video, checked=now)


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
        row = [now, site["status"], site["ms"]]
        if site.get("reason"):
            row.append(site["reason"])
        samples.append(row)
        history[site["api"]] = samples
    return history


def build(results, history, now):
    render_site(OUTPUT, results, history, now)


if __name__ == "__main__":
    previous = json.loads(HISTORY.read_text()) if HISTORY.exists() else {}
    old = json.loads(UPDATES.read_text()) if UPDATES.exists() else {}
    sources = validate(json.loads(CACHE.read_text())) if CACHE.exists() else read_sources()
    updates = {s["api"]: old.get(s["api"], {}) for s in sources}
    deadline = time.monotonic() + 360
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(probe, sources, updates.values()))
        now = int(time.time())
        # Optional detail lookups must not delay the initial health checks.
        list(pool.map(collect_videos, results, updates.values(), [deadline] * len(results)))
    print(dict(Counter(site["status"] for site in results)))
    history = update_history(previous, results, now)
    build(results, history, now)
    HISTORY.write_text(json.dumps(history, separators=(",", ":")))
    UPDATES.write_text(json.dumps(updates, ensure_ascii=False, separators=(",", ":")))
