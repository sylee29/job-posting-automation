// 공고필터.py가 날짜와 그 날짜의 검토표에 있는 공고 ID만 전달한다.
const task = cfg.own ? await createTaskSpace(cfg.name) : await useTaskSpace(cfg.name);
const paths = new Set(Object.keys(cfg.boards).map(date =>
  (cfg.root + '/' + date + '/검토표.html').normalize('NFC')));
const tabs = await task.tabs();
const match = tabs.find(tab => {
  const u = new URL(tab.url);
  return u.protocol === 'file:' && paths.has(decodeURIComponent(u.pathname).normalize('NFC'));
});
let page = match?.page;
if (!page) {
  page = cfg.own ? task.page('p1') : await task.newPage();
  const {pathToFileURL} = await import('node:url');
  await page.goto(pathToFileURL([...paths].at(-1)).href, {timeout:15000});
}
const changes = await page.evaluate(({boards, paths}) => {
  if (location.protocol !== 'file:' || !paths.includes(decodeURIComponent(location.pathname).normalize('NFC'))) {
    throw Error('검토표 경로를 확인하세요.');
  }
  const flags = {};
  for (const [date, ids] of Object.entries(boards)) {
    const key = 'career-' + date.replaceAll('-', '') + '-v1';
    const saved = JSON.parse(localStorage.getItem(key) || '{}');
    if (!saved || typeof saved !== 'object' || Array.isArray(saved)) throw Error('검토 표시 형식 오류');
    flags[date] = {};
    for (const id of ids) {
      const entry = saved[id];
      if (!entry) continue;
      for (const k of ['applied', 'deleted']) {
        if (typeof entry[k] === 'boolean') (flags[date][id] ??= {})[k] = entry[k];
      }
    }
  }
  return flags;
}, {boards:cfg.boards, paths:[...paths]});
if (!match && !cfg.own) await page.close();
console.log('CHOICE ' + JSON.stringify(changes));
