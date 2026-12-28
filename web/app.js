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
  const filters = document.querySelector('.filters');
  const fields = filters.elements;
  for (const name of ['category', 'search', 'filter', 'sort']) {
    if (current.has(name)) fields[name].value = current.get(name);
  }
  filters.hidden = false;

  for (const group of filters.querySelectorAll('.switch')) {
    const radios = Array.from(group.querySelectorAll('input'));
    const position = index => {
      group.style.setProperty('--index', index);
      radios.forEach((radio, i) => radio.parentElement.classList.toggle('active', i === index));
    };
    const sync = () => position(radios.findIndex(radio => radio.checked));
    sync();
    group.onchange = sync;
    group.onpointerdown = event => {
      if (!event.isPrimary || event.button !== 0) return;
      const {left, width} = group.getBoundingClientRect();
      const indexAt = x => Math.max(0, Math.min(radios.length - 1, Math.floor((x - left) / width * radios.length)));
      group.setPointerCapture(event.pointerId);
      group.onpointermove = move => position(indexAt(move.clientX));
      group.onpointerup = up => {
        const radio = radios[indexAt(up.clientX)];
        radio.focus({preventScroll:true});
        radio.click();
      };
      group.onlostpointercapture = () => {
        group.onpointermove = group.onpointerup = null;
        sync();
      };
    };
  }

  function render() {
    const term = $('search').value.trim().toLowerCase().replace(/^#/, '');
    const category = fields.category.value;
    const status = fields.filter.value;
    const results = cards.filter(card => (!category || category === card.dataset.category) &&
      (!status || status === card.dataset.status) &&
      (!term || card.querySelector('h2').textContent.toLowerCase().includes(term) ||
       card.querySelector('small').textContent.includes(term) ||
       card.querySelector('.tags').textContent.toLowerCase().includes(term)));
    if (fields.sort.value === 'order') {
      results.sort((a,b) => a.dataset.order - b.dataset.order);
    } else if (fields.sort.value === 'ms') {
      results.sort((a,b) => (a.dataset.status !== 'ok') - (b.dataset.status !== 'ok') ||
        a.dataset.ms - b.dataset.ms);
    } else if (fields.sort.value === 'total') {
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
    for (const [name, value] of new FormData(filters)) {
      if (value && !(name === 'sort' && value === 'rate')) params.set(name, value);
    }
    if (page > 1) params.set('page',page);
    if (location.protocol !== 'file:') history.replaceState(null,'',location.pathname + (params.size ? '?' + params : ''));
  }

  filters.onsubmit = event => event.preventDefault();
  filters.oninput = () => { page = 1; render(); };
  $('reset').onclick = () => {
    filters.reset();
    for (const group of filters.querySelectorAll('.switch')) group.onchange();
    page = 1;
    render();
  };
  render();
}
