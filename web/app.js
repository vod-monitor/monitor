const $ = id => document.getElementById(id);
const updated = $('updated');
if (Date.now() / 1000 - Number(updated.dataset.time) > 7200) {
  updated.prepend('数据已过期 · ');
  updated.className = 'stale';
}
document.documentElement.classList.toggle('dark', localStorage.getItem('theme') === 'dark');
$('theme').hidden = false;
$('theme').onclick = () => {
  const enabled = document.documentElement.classList.toggle('dark');
  localStorage.setItem('theme', enabled ? 'dark' : 'light');
};

for (const button of document.querySelectorAll('#copy, .copy-url')) {
  button.hidden = false;
  button.onclick = async () => {
    const field = button.previousElementSibling;
    field.select();
    let copied = false;
    try {
      await navigator.clipboard.writeText(field.value);
      copied = true;
    } catch {
      copied = document.execCommand('copy');
    }
    const label = button.querySelector('span');
    label.textContent = copied ? '已复制' : '请手动复制';
    setTimeout(() => { label.textContent = button.id === 'copy' ? '复制接口' : '复制'; }, 1800);
  };
}

if ($('grid')) {
  const cards = Array.from($('grid').children);
  const defaultSummary = $('summary').textContent;
  const pageSize = 20;
  const current = new URLSearchParams(location.search);
  let page = Number(current.get('page')) || 1;
  const fields = [$('category'), $('search'), $('filter'), $('sort')];
  document.querySelector('.filters').hidden = false;

  function render() {
    const term = $('search').value.trim().toLowerCase().replace(/^#/, '');
    const category = $('category').value;
    const status = $('filter').value;
    const results = cards.filter(card => (!category || category === card.dataset.category) &&
      (!status || status === card.dataset.status) &&
      (!term || card.querySelector('h2').textContent.toLowerCase().includes(term) ||
       card.querySelector('small').textContent.includes(term) ||
       card.querySelector('.tags').textContent.toLowerCase().includes(term)));
    if ($('sort').value === 'order') {
      results.sort((a,b) => a.dataset.order - b.dataset.order);
    } else if ($('sort').value === 'ms') {
      results.sort((a,b) => (a.dataset.status !== 'ok') - (b.dataset.status !== 'ok') ||
        a.dataset.ms - b.dataset.ms);
    } else if ($('sort').value === 'total') {
      results.sort((a,b) => b.dataset.total - a.dataset.total);
    }
    const pages = Math.ceil(results.length / pageSize);
    page = Math.max(1, Math.min(Math.floor(page), pages));
    $('summary').textContent = term || status || category ? '共收录 ' + cards.length + ' 个影视资源站 · 筛选出 ' +
      results.length + ' 个' : defaultSummary;
    $('empty').hidden = results.length > 0;
    for (const card of cards) card.hidden = true;
    const visible = results.slice((page-1)*pageSize, page*pageSize);
    for (const card of visible) card.hidden = false;
    $('grid').prepend(...visible);
    $('pages').replaceChildren();
    if (pages > 1) {
      for (let i = 0; i <= pages+1; i++) {
        const button = document.createElement('button');
        const target = i === 0 ? page-1 : i > pages ? page+1 : i;
        button.textContent = i === 0 ? '上一页' : i > pages ? '下一页' : i;
        button.disabled = target < 1 || target > pages;
        if (i === page) button.setAttribute('aria-current','page');
        button.onclick = () => { page = target; render(); window.scrollTo(0,0); };
        $('pages').append(button);
      }
    }
    const params = new URLSearchParams();
    for (const field of fields) {
      if (field.value && !(field.id === 'sort' && field.value === 'rate')) params.set(field.id, field.value);
    }
    if (page > 1) params.set('page',page);
    if (location.protocol !== 'file:') history.replaceState(null,'',location.pathname + (params.size ? '?' + params : ''));
  }

  for (const field of fields) {
    const value = current.get(field.id);
    if (value && (field.id === 'search' || Array.from(field.options).some(o => o.value === value))) field.value = value;
    field.oninput = () => { page=1; render(); };
  }
  $('reset').onclick = () => {
    $('category').value = $('search').value = $('filter').value = '';
    $('sort').value = 'rate';
    page = 1;
    render();
  };
  render();
}
