"""Generate crawlable Pages documents from one monitoring snapshot."""
import json
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

from jinja2 import Environment, FileSystemLoader, StrictUndefined

CST = timezone(timedelta(hours=8))
BASE = "https://monitor.37video.us.ci/"
STATUS = {"ok": "正常", "limited": "受限", "error": "异常", "offline": "离线"}
CATEGORIES = {
    "movie": ("电影", r"电影|^(动作|喜剧|爱情|科幻|恐怖|剧情|战争|悬疑|犯罪)片$"),
    "tv": ("电视剧", r"^(电视剧|连续剧|国产剧|欧美剧|香港剧|台湾剧|海外剧|日本剧|韩国剧|泰国剧|港剧|台剧|日剧|韩剧|泰剧)$"),
    "anime": ("动漫", r"动漫|动画片|番剧"),
    "variety": ("综艺", r"综艺"),
    "short-drama": ("短剧", r"短剧|古装仙侠|反转爽剧|脑洞悬疑"),
    "documentary": ("纪录片", r"纪[实录]片|记录片"),
    "sports": ("体育赛事", r"体育|足球|篮球|斯诺克|台球"),
}
RANKINGS = {
    "uptime": ("接口稳定性", "按近 30 天的成功检测占比排序，比例相同优先展示样本较多的站点。"),
    "speed": ("响应速度", "只比较本轮正常接口的列表请求耗时，耗时越短排名越高。"),
    "updates": ("每日更新量", "按北京时间今日累计更新条目排序。仅有下限的站点单独列出，不参与排名。"),
    "total": ("资源总量", "按各接口本轮报告的资源条目总数排序，不跨站去重。"),
}


def stamp(ts):
    return datetime.fromtimestamp(ts, CST).strftime("%m/%d %H:%M")


def amount(value):
    if value is None:
        return "—"
    return f"{value / 10000:.1f}万" if value >= 10000 else f"{value:,}"


def outages(samples):
    periods = []
    for row in samples:
        ts, status = row[:2]
        active = periods[-1] if periods and periods[-1]["end"] is None else None
        if status == "ok":
            if active:
                active["end"] = ts
            continue
        if not active:
            active = {"start": ts, "end": None, "reasons": [], "count": 0}
            periods.append(active)
        reason = row[3] if len(row) > 3 else STATUS[status]
        if reason not in active["reasons"]:
            active["reasons"].append(reason)
        active["count"] += 1
    return periods[::-1]


def chart(rows, start, end, gap):
    """Return SVG coordinates, keeping unsampled days disconnected."""
    peak = max((value for _, value, _ in rows), default=0)
    segments = []
    previous = None
    for x, value, note in rows:
        if previous is None or x - previous > gap:
            segments.append([])
        segments[-1].append((round(12 + (x-start)/(end-start)*576, 2),
                             round(144 - value/max(peak, 1)*130, 2), note))
        previous = x
    return {"peak": peak, "lines": segments}


def describe(source, samples, now):
    site = dict(source)
    site.setdefault("total", None)
    site["host"] = urlsplit(site["api"]).hostname
    site["path"] = 'source/' + site["slug"] + '/'
    site["rates"] = []
    for days in (1, 7, 30):
        window = [r for r in samples if r[0] > now - days*86400]
        ok = sum(r[1] == "ok" for r in window)
        site["rates"].append(dict(rate=ok/len(window), ok=ok, n=len(window)))
    site["groups"] = [key for key, (_, pattern) in CATEGORIES.items()
                      if any(re.search(pattern, c["name"]) for c in site["categories"])]
    return site


def detail_data(site, samples, now):
    today = datetime.fromtimestamp(now, CST).date()
    start = today - timedelta(days=29)
    updates = []
    for day, row in sorted(site["daily"].items()):
        day_date = datetime.fromisoformat(day).date()
        updates.append(((day_date-start).days, row["items"],
                        day + (" ≥ " if row["more"] else " ") + str(row["items"]) + " 条"))
    latency = [(r[0], r[2], f"{stamp(r[0])} · {STATUS[r[1]]} · {r[2]} ms")
               for r in samples if r[0] > now-86400]
    categories = site["categories"]
    parents = {c["parent"] for c in categories}
    groups = {c["id"]: (c["name"], []) for c in categories if c["id"] in parents and c["id"] != "0"}
    other = []
    for c in categories:
        if c["parent"] in groups:
            groups[c["parent"]][1].append(c)
        elif c["id"] not in groups:
            other.append(c)
    sections = list(groups.values())
    if other:
        sections.append(("其他分类" if groups else "", other))
    return dict(sections=sections, incidents=outages(samples),
                updates=chart(updates, 0, 29, 1), first_day=start.strftime("%m/%d"),
                latency=chart(latency, now-86400, now, 7200))


def ranked(sites, key):
    if key == "uptime":
        return sorted(sites, key=lambda s: (-s["rates"][-1]["rate"], -s["rates"][-1]["n"]))
    normal = [s for s in sites if s["status"] == "ok"]
    if key == "speed":
        return sorted(normal, key=lambda s: s["ms"])
    if key == "updates":
        return sorted((s for s in normal if s.get("today") is not None and not s["more"]),
                      key=lambda s: -s["today"])
    return sorted((s for s in normal if s["total"] is not None), key=lambda s: -s["total"])


def render_site(output, results, history, now):
    web = Path("web")
    env = Environment(loader=FileSystemLoader(web), autoescape=True,
                      undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
    env.filters.update(stamp=stamp, amount=amount, pct=lambda n: f"{n*100:.1f}".removesuffix(".0")+"%")
    sites = [describe(s, history[s["api"]], now) for s in results]
    sites.sort(key=lambda s: (-s["rates"][0]["rate"], s["status"] != "ok", s["ms"]))
    env.globals.update(base=BASE, now=now, status=STATUS, categories=CATEGORIES, rankings=RANKINGS,
                       icons={p.stem: p.read_text() for p in (web/"icons").glob("*.svg")})
    output.mkdir(exist_ok=True)
    for asset in ("style.css", "app.js", "player.js", "share.png", "favicon.ico", "favicon.svg",
                  "apple-touch-icon.png", "googlec89f5ce283d7e6b2.html"):
        shutil.copy(web / asset, output / asset)
    hls = Path("node_modules/hls.js")
    shutil.copy(hls / "dist/hls.min.mjs", output / "hls.min.mjs")
    shutil.copy(hls / "LICENSE", output / "LICENSE.hls.txt")
    shutil.copy(web / "icons/LICENSE", output / "LICENSE.icons.txt")
    shutil.copy("LICENSE.sources", output / "LICENSE.sources.txt")
    uptime = {s["slug"]: round(s["rates"][2]["rate"] * 100, 2) for s in sites}
    snapshot = {"time": now, "sites": []}
    for source in results:
        summary = dict(source, uptime30=uptime[source["slug"]])
        summary.pop("videos", None)
        snapshot["sites"].append(summary)
    (output / "latest.json").write_text(json.dumps(snapshot, ensure_ascii=False))
    sitemap = ET.Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")

    def write(template, path, title, description, heading, **data):
        missing = path == "404.html"
        target = output / path if missing else output / path / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        root = "../" * path.count("/") or "./"
        page = env.get_template(template + ".html").render(
            path=path, root=root, title=title, description=description, heading=heading, **data)
        target.write_text(page)
        if not missing:
            ET.SubElement(ET.SubElement(sitemap, "url"), "loc").text = BASE + path

    count = sum(s["status"] == "ok" for s in sites)
    write("index", "", "影视资源站大全与 API 可用率监控",
          f"每小时检测 {len(sites)} 个影视资源站的采集接口，查看响应速度、每日更新、资源分类及故障恢复记录。",
          "资源站大全", sites=sites, count=count)
    for s in sites:
        related = sorted((other for other in sites if other != s),
                         key=lambda other: -len(set(other["groups"]) & set(s["groups"])))[:4]
        write("source", s["path"], s["name"] + " API 接口、每日更新与可用率",
              f'{s["name"]}（{s["host"]}）采集接口监控。查看分类目录、近 30 天更新趋势、'
              f'新增剧集、故障与恢复时间，最近 24 小时成功 {s["rates"][0]["ok"]} 次，共 {s["rates"][0]["n"]} 次检测。',
              s["name"], site=s, related=related, **detail_data(s, history[s["api"]], now))
    for key, (name, intro) in RANKINGS.items():
        title = name + "排行榜" if key == "total" else "资源站" + name + "排行榜"
        write("ranking", f"ranking/{key}/", title, title + "。" + intro, title, key=key, intro=intro,
              sites=ranked(sites, key), estimates=[s for s in sites if s.get("more")])
    for key, (name, _) in CATEGORIES.items():
        members = [s for s in sites if key in s["groups"]]
        write("category", f"category/{key}/", name + "资源站与采集接口",
              f"查看 {len(members)} 个提供{name}分类的资源站，比较接口状态、可用率和响应速度。",
              name + "资源站", sites=members)
    write("missing", "404.html", "找不到页面", "返回资源站大全查找监控数据。", "找不到页面")
    ET.indent(sitemap)
    ET.ElementTree(sitemap).write(output / "sitemap.xml", encoding="utf-8", xml_declaration=True)
