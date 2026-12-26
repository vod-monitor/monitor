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
    count = parse_list(tail, day).get("today")
    if (count and int(tail["page"]) == last and int(tail["total"]) == total
            and total == (last - 1) * len(window["list"]) + len(tail["list"])):
        result["today"] = total - len(tail["list"]) + count
        result["more"] = False


def probe(source):
    start = time.monotonic()
    now = datetime.now(CST)
    try:
        result = parse_list(fetch(source["api"]), now.date().isoformat())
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
    return {**source, **result, "ms": elapsed}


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
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(probe, read_sources()))
    now = int(time.time())
    print(dict(Counter(site["status"] for site in results)))
    history = update_history(previous, results, now)
    build(results, history, now)
    HISTORY.write_text(json.dumps(history, separators=(",", ":")))
