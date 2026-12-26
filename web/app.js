const $ = id => document.getElementById(id);
const labels = {ok:'正常', limited:'受限', error:'异常', offline:'离线'};
const {sites, history: samples, time} = data;
const pageSize = 20;
const today = new Intl.DateTimeFormat('zh-CN', {
  timeZone:'Asia/Shanghai', month:'2-digit', day:'2-digit', hour:'2-digit', minute:'2-digit', hourCycle:'h23'
});
const stamp = seconds => today.format(seconds * 1000);
const current = new URLSearchParams(location.search);
let page = Number(current.get('page')) || 1;
const amount = n => n == null ? '—' : n >= 10000 ? (n / 10000).toFixed(1) + '万' : n.toLocaleString('zh-CN');
const percent = n => (Math.round(n * 1000) / 10) + '%';

function availability(site, days) {
  const rows = samples[site.api].filter(([ts]) => ts > time - days * 86400);
  const count = rows.filter(([,status]) => status === 'ok').length;
  return {rate:count / rows.length, count, rows};
}

for (const site of sites) {
  site.host = new URL(site.api).hostname;
  site.rate = availability(site, 1).rate;
}
$('updated').textContent = '更新于 ' + stamp(time) + '（北京时间）';
if (Date.now() / 1000 - time > 7200) {
  $('updated').prepend('数据已过期 · ');
  $('updated').className = 'stale';
}
$('filter').add(new Option('全部状态', ''));
for (const [key, name] of Object.entries(labels)) {
  $('filter').add(new Option(name + ' (' + sites.filter(s => s.status === key).length + ')', key));
}
const orders = {
  rate:(a,b) => b.rate - a.rate || (a.status !== 'ok') - (b.status !== 'ok') || a.ms - b.ms,
  ms:(a,b) => (a.status !== 'ok') - (b.status !== 'ok') || a.ms - b.ms,
  total:(a,b) => (b.total ?? -1) - (a.total ?? -1)
};

function render() {
  const term = $('search').value.trim().toLowerCase().replace(/^#/, '');
  const status = $('filter').value;
  const results = sites.filter(s => (!status || status === s.status) &&
    [s.name, s.host, ...s.tags].some(value => value.toLowerCase().includes(term)));
  results.sort(orders[$('sort').value]);
  const pages = Math.ceil(results.length / pageSize);
  page = Math.max(1, Math.min(Math.floor(page), pages));
  $('page').textContent = '第 ' + page + ' 页';
  $('summary').textContent = '共收录 ' + sites.length + ' 个影视资源站 · ' +
    (term || status ? '筛选出 ' + results.length + ' 个' : '当前正常 ' + sites.filter(s => s.status === 'ok').length + ' 个');
  $('empty').hidden = results.length > 0;
  $('grid').replaceChildren();
  for (const site of results.slice((page-1)*pageSize, page*pageSize)) {
    const card = $('card').content.firstElementChild.cloneNode(true);
    card.className = site.status;
    card.querySelector('h2').textContent = site.name;
    card.querySelector('small').textContent = site.host;
    card.querySelector('b').textContent = labels[site.status];
    const values = [amount(site.total), percent(site.rate), site.ms + 'ms'];
    card.querySelectorAll('.metrics span span').forEach((el,i) => el.textContent = values[i]);
    for (const tag of site.tags) {
      const chip = document.createElement('span');
      chip.textContent = '#' + tag;
      card.querySelector('.tags').append(chip);
    }
    const button = card.querySelector('button');
    button.setAttribute('aria-label', '查看详情 ' + site.name);
    button.onclick = () => details(site);
    $('grid').append(card);
  }
  $('pages').replaceChildren();
  if (pages > 1) {
    for (let i = 0; i <= pages+1; i++) {
      const button = document.createElement('button');
      const target = i === 0 ? page-1 : i > pages ? page+1 : i;
      if (i === 0 || i > pages) {
        button.innerHTML = i === 0 ? `{{chevron-left}}` : `{{chevron-right}}`;
        button.setAttribute('aria-label', i === 0 ? '上一页' : '下一页');
        button.disabled = target < 1 || target > pages;
      } else {
        button.textContent = i;
        if (page === i) button.setAttribute('aria-current','page');
      }
      button.onclick = () => { page = target; render(); window.scrollTo(0,0); };
      $('pages').append(button);
    }
  }
  if (location.protocol !== 'file:') {
    const params = new URLSearchParams();
    for (const key of ['search','filter','sort']) {
      if ($(key).value && $(key).value !== 'rate') params.set(key, $(key).value);
    }
    if (page > 1) params.set('page', page);
    history.replaceState(null,'',location.pathname + (params.size ? '?' + params : ''));
  }
}

function showUpdates(daily) {
  $('daily').hidden = !daily;
  $('categories').hidden = daily;
  $('showDaily').setAttribute('aria-pressed', daily);
  $('showCategories').setAttribute('aria-pressed', !daily);
}
$('showDaily').onclick = () => showUpdates(true);
$('showCategories').onclick = () => showUpdates(false);

function renderUpdates(site) {
  showUpdates(true);
  const dates = Object.keys(site.daily).sort().reverse();
  $('dailyRows').replaceChildren();
  for (const date of dates) {
    const {items, more, episodes, time} = site.daily[date];
    const row = $('dailyRows').insertRow();
    row.insertCell().textContent = date.slice(5) + '  ' + stamp(time).slice(-5);
    row.insertCell().textContent = (more ? '≥ ' : '') + items.toLocaleString('zh-CN');
    row.insertCell().textContent = episodes == null ? '—' : episodes.toLocaleString('zh-CN') + ' 集';
  }
  $('daily').querySelector('table').hidden = !dates.length;
  $('dailyNote').textContent = dates.length
    ? '近 30 天有记录的日期，≥ 表示下限。按同一视频的集号增量统计，首次采样或无法核实时显示 —。'
    : '暂无每日更新记录，等待接口返回有效的更新时间。';

  $('categoryLabel').textContent = site.partial ? '已发现分类' : '全部分类';
  $('categoryCount').textContent = site.categories.length || '';
  $('categoryNote').textContent = site.categories.length
    ? (site.partial ? '仅列出检测到的分类，缺少名称时显示编号 · ' : '分类采集于 ') + stamp(site.categoryTime) + '（北京时间）'
    : '暂未获取到本站的分类目录。';
  const groups = $('categoryGroups');
  groups.replaceChildren();
  const parents = new Set(site.categories.map(c => c.parent));
  const roots = site.categories.filter(c => parents.has(c.id) && c.id !== '0');
  const rootIds = new Set(roots.map(c => c.id));
  for (const root of [...roots, null]) {
    const children = site.categories.filter(c => root ? c.parent === root.id :
      !rootIds.has(c.id) && !rootIds.has(c.parent));
    if (!children.length) continue;
    const group = document.createElement('div');
    if (roots.length) {
      const label = document.createElement('strong');
      label.textContent = root ? root.name : '其他分类';
      group.append(label);
    }
    for (const child of children) {
      const chip = document.createElement('span');
      chip.textContent = child.name;
      group.append(chip);
    }
    groups.append(group);
  }
}

function details(site) {
  $('title').textContent = site.name;
  $('result').textContent = [labels[site.status], site.reason, site.ms + ' ms', stamp(time)].filter(Boolean).join(' · ');
  $('address').value = site.api;
  $('copy').querySelector('span').textContent = '复制接口';
  const updates = site.today == null ? '—' : (site.more ? '≥ ' : '') + site.today;
  $('facts').textContent = '资源总量 ' + (site.total?.toLocaleString('zh-CN') ?? '—') + '　今日更新 ' + updates +
    (site.more ? '（已核实下限）' : '');
  renderUpdates(site);
  $('rates').replaceChildren();
  for (const days of [1,7,30]) {
    const {rate, count, rows} = availability(site, days);
    const cell = document.createElement('div');
    const value = document.createElement('b');
    value.textContent = percent(rate);
    cell.append(days === 1 ? '近 24 小时' : '近 ' + days + ' 天', value, count + ' / ' + rows.length + ' 次');
    $('rates').append(cell);
  }
  const {rows} = availability(site, 1);
  $('window').textContent = '近 24 小时 · ' + rows.length + ' 次';
  $('note').textContent = rows.length === 1 ? '已记录第一个样本，后续检测将形成趋势。' : '折线为每次请求耗时，红点表示当次接口不可用。';
  const canvas = $('trend');
  const ctx = canvas.getContext('2d');
  const max = Math.max(1,...rows.map(r => r[2]));
  const points = rows.map(([ts,status,ms]) => ({
    x:115 + (ts - time + 86400) / 86400 * 813, y:224 - ms / max * 195, status
  }));
  ctx.clearRect(0,0,1000,288);
  ctx.font = '24px system-ui';
  ctx.fillStyle = getComputedStyle($('note')).color;
  ctx.textAlign = 'right';
  ctx.fillText(max + ' ms',105,36);
  ctx.fillText('0',105,230);
  ctx.textAlign = 'center';
  for (let i=0; i<=4; i++) ctx.fillText(stamp(time-(4-i)*21600).slice(-5),115+i*813/4,270);
  ctx.fillRect(115,224,813,1);
  ctx.strokeStyle = '#13b996';
  ctx.lineWidth = 4;
  ctx.beginPath();
  for (const p of points) ctx.lineTo(p.x,p.y);
  ctx.stroke();
  for (const p of points) {
    ctx.fillStyle = p.status === 'ok' ? '#13b996' : '#e85a62';
    ctx.beginPath();
    ctx.arc(p.x,p.y,7,0,2*Math.PI);
    ctx.fill();
  }
  const dialog = document.querySelector('dialog');
  dialog.showModal();
  dialog.scrollTop = 0;
  document.querySelector('.daily-list').scrollTop = 0;
}

$('copy').onclick = async () => {
  const field = $('address');
  field.select();
  let copied = false;
  try {
    await navigator.clipboard.writeText(field.value);
    copied = true;
  } catch {
    copied = document.execCommand('copy');
  }
  $('copy').querySelector('span').textContent = copied ? '已复制' : '请手动复制';
};
const dark = localStorage.getItem('theme') === 'dark';
document.documentElement.classList.toggle('dark',dark);
$('theme').onclick = () => {
  const enabled = document.documentElement.classList.toggle('dark');
  localStorage.setItem('theme',enabled ? 'dark' : 'light');
};
for (const key of ['search','filter','sort']) {
  const field = $(key);
  const value = current.get(key);
  if (value && (key === 'search' || Array.from(field.options).some(o => o.value === value))) field.value = value;
  field.oninput = () => { page=1; render(); };
}
$('home').onclick = $('all').onclick = $('reset').onclick = () => {
  $('search').value = $('filter').value = '';
  $('sort').value = 'rate';
  page = 1;
  render();
};
render();
