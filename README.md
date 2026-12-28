# VOD 资源监控

[打开监控站](https://monitor.37video.us.ci/) · [查看本轮数据](https://monitor.37video.us.ci/latest.json) · [查看运行记录](https://github.com/vod-monitor/monitor/actions/workflows/monitor.yml)

每小时第 17 分钟，GitHub 托管的 Ubuntu Runner 检查公开的 MacCMS 列表接口。GitHub Pages 发布独立的静态 HTML 和 JSON。每个站点的详情、趋势图、分类和故障记录均在构建时写入 HTML。详情页提供分类视频的标题、M3U8 地址和播放按钮。点击播放后，浏览器直接从源站加载视频，监控站不保存或中转视频文件。

## 页面与索引

- 首页静态输出全部站点链接。搜索、筛选、分页参数只记录浏览状态，规范地址统一指向首页。
- 每个站点使用固定的 `source/<slug>/` 地址，例如[非凡资源站](https://monitor.37video.us.ci/source/feifan/)。维护站点名称或域名时保留 slug。API 地址变更后会为新接口重新积累历史。
- [接口稳定性](https://monitor.37video.us.ci/ranking/uptime/)比较 30 天可用率。其他三个榜单只统计本轮正常且有对应数据的接口，更新量下限单列。七个分类页按实际分类名称匹配，一个站点可以属于多个分类。
- [Sitemap](https://monitor.37video.us.ci/sitemap.xml) 列出所有规范页面。更换发布地址时同步修改 [render.py](render.py) 的 BASE。404 页面不纳入索引。
- 每日更新图按北京时间自然日绘制，缺失日期不补零。故障表合并连续失败的样本，显示首次观察到的异常及其后第一次恢复正常的时间。旧样本没有详细原因时显示状态分类。

## 数据口径

- **正常**表示首个列表请求返回非空 JSON 列表，条目包含资源编号与名称。**受限**对应 HTTP 401、403、429。其他 HTTP 错误、无效响应和空列表标为**异常**。连接、超时、DNS 和证书问题标为**离线**。结果只代表当次 Runner 的网络视角，无法证明可播放性或各地区可用性。
- 单轮并发 8，单次连接和读取超时 10 秒，响应上限 1 MiB。耗时只统计首个列表请求。总量读取接口的 total 字段。今日更新按北京时间与接口的 vod_time 统计，假定列表按更新时间倒序。必要时补查小时过滤窗口和尾页，剔除前一日记录。无法核实全量时用 ≥ 表示下限，缺失字段用 — 表示。
- 详情中的「每日更新」保留近 30 个北京时间自然日有数据的记录。更新条目是该日采样时接口报告的累计值，一部剧当天连更两集通常仍为一条。表格显示取数时间，未覆盖到的日末更新可能缺失。
- 已核实新增集数只统计同站同一视频 ID 的明确集号增长，按接口更新时间归日。例如从第 8 集到第 10 集计 2 集。每轮最多读取最近 5 页，遇到上轮检测时间就停止。首次出现、仅标注完结或没有可比较集号时显示 —，有可比记录但没有增长时显示 0。漏采、缺失集号或上游修订进度均可能影响结果，集号增量不能证明视频已可播放。
- 「全部分类」展示接口 class 目录，保留父子分组。无目录时按已检测条目汇总「已发现分类」，缺少名称时展示编号。检测失败时保留上次分类及采集时间。
- 每个有数字编号的末级分类读取一次 `ac=detail&t=分类编号` 首页，按 `vod_time` 倒序选取首条带公开 M3U8 地址的视频，取第一条 HLS 线路的末个有效分集。没有 M3U8 时仅显示最新标题。接口忽略分类筛选时不会借用其他分类的视频。播放使用 [hls.js](https://github.com/video-dev/hls.js) 或浏览器原生 HLS，受源站跨域策略、防盗链和浏览器格式支持限制。
- 先完成全部列表检测，再查分类视频。发现更新的分类在本轮刷新，其他分类每 24 小时复查。详情请求失败时保留上次记录，运行满 6 分钟后停止发起新的详情请求，缺失的分类下轮优先补查。视频摘要缓存在 updates.json，仅展示在对应详情页，不改变 latest.json 和可用率统计。
- 卡片显示最近 24 小时可用率。详情显示 24 小时、7 天、30 天三个窗口的正常次数和实际样本数。未运行的时段不计入分母。首次运行只有一次样本。超过两小时未更新时页面会在加载时提示。
- 工作流从上一个 monitor-history 制品恢复按接口地址索引的 30 天滚动样本。history.json 保留可用性记录，updates.json 保留每日统计、分类及视频 ID 对应的最大集号和最近观察日期。页面和 latest.json 不包含单条视频的跟踪记录。每份制品保留 7 天，新制品包含整个窗口。连续停跑超过 7 天且制品已失效时会重新积累。工作流不向源码分支提交数据。

## 开发和维护

使用 Python 3.11 或以上版本及带 npm 的 Node.js。在项目根目录运行下列命令。

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
npm ci --ignore-scripts
python3 -m unittest
python3 monitor.py
python3 -m http.server 8080 --bind 127.0.0.1 --directory dist
```

公开目录由后台管理。监控任务通过 GitHub Actions OIDC 获取短期身份，只读访问固定 HTTPS 接口，不需要管理员账号或长期访问令牌。仓库 Actions secret `MONITOR_SOURCES_URL` 指向正式目录。过渡期间可仅配置 `MONITOR_PREVIEW_URL`，此时只接受与 [仓库已审核的公开目录](sources.json) 逐项一致的结果，任何测试改动均不会发布。正式目录优先。

只有允许监控且同意公开的站点才会进入目录。请勿填写凭据或私有地址。首页可按全部、普通、暗黑筛选，并与搜索和状态筛选组合使用。公开信息包含 slug、名称、视频分类（video_category 为 normal 或 dark）、标准 MacCMS API、标签、介绍与目录顺序。目录接口异常、空列表或格式错误时复用历史制品内的 directory.json，正式模式缺少缓存时保留上次 Pages 发布。首次过渡允许用仓库原始目录启动。页面、数据和历史制品对外公开。

后台主动拉取 latest.json。每站的 uptime30 为最近 30 天成功率百分数，today 和 more 分别表示当日更新数与是否仅为下限。

仓库 Pages 的发布来源选择 GitHub Actions。默认分支 main 上的 [工作流](.github/workflows/monitor.yml) 支持手动运行。GitHub 的[定时任务](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)可能延迟或跳过，公开仓库 60 天无活动时会自动停用，需要在 Actions 中重新启用。

## 来源

初始目录整理自 [mylazily/ziyuanzhan](https://github.com/mylazily/ziyuanzhan/blob/fb39f8243229654b3d78f9c18ffaa2859b36f30b/docs/data/sources.json)，保留 [MIT 许可](LICENSE.sources)。本次补充的接口来自 [NodeSeek](https://www.nodeseek.com/post-1143485-1)、[网管老李](https://071058.com/index.php/archives/619/)、[MacCMS 资源站一览](https://mac-cms.com/cms/cms-share) 和 [GitHub Gist](https://gist.github.com/zimplexing/e3e18b50869160b4c201c7c301c1dfaf)，仅收录通过列表检测的公开接口。状态和延迟由本项目独立测量。界面采用 [Tabler Icons 3.62.0](https://github.com/tabler/tabler-icons) 的部分图标，见 [MIT 许可](web/icons/LICENSE)。本项目独立维护，与上述项目及被监测站点无隶属关系。
