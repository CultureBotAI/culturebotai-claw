import assert from 'node:assert/strict';
import {createHash, webcrypto} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import {test} from 'node:test';

if (!globalThis.crypto?.subtle) Object.defineProperty(globalThis, 'crypto', {value: webcrypto, configurable: true});
// The deployed .js file is a browser ES module. Import it with identical semantics on Node 18+.
const location = new URL('../src/kg_microbe_embeddings/viewer/viewer.js', import.meta.url);
const source = await readFile(location);
const {fitMap, mountViewer, readIndex, readSet, readJSON, sitePath} = await import('data:text/javascript;base64,' + source.toString('base64'));
const root = new URL('https://example.org/Mech/pages/');
const indexURL = new URL('text-map/index.json', root);
const coverage = {total: 4, eligible: 3, embedded: 3, shown: 2};
const points = [['R:2', 0.25, -4], ['R:1', 0.25, -4]];
const set = {id: 'text', label: 'Record text', status: 'ready', modality: 'text', entity_type: 'record',
  path: 'sets/text.json', sha256: 'e'.repeat(64), coverage};
const payload = {format_version: 1, set_id: 'text', modality: 'text', entity_type: 'record', coverage, points};
const records = [{id: 'R:1', label: 'First', page: 'record.html?id=1'},
  {id: 'R:2', label: 'Second', page: 'catalogue/R2.html'}];

function savedFixture() {
  const entry = {id: 'saved', label: 'Observations', status: 'ready', modality: 'text', entity_type: 'observation',
    point_format: 'saved-coordinates-v1', path: 'saved.json', default_view: 'groups'};
  const digest = 'a'.repeat(64);
  const asset = {format_version: 1, set_id: 'saved', modality: 'text', entity_type: 'observation',
    view_id: 'observations', view_label: 'Observations', source: {revision: '2026-12', sha256: digest},
    frame: {xmin: 0, xmax: 1, ymin: 0, ymax: 1, y_direction: 'up'},
    coverage: {shown: 2, embedded: null, eligible: null, total: null,
      reasons: {embedded: 'Original vectors unavailable', eligible: 'No eligibility roster', total: 'Population unreported'}},
    points: [
      {id: 'a', x: 0.1, y: 0.5, label: 'First', page: 'g1.html', search_terms: ['alternate name'],
        links: [{label: 'Group two', page: 'g2.html'}, {label: 'Group one', page: 'g1.html'}]},
      {id: 'b', x: 0.3001, y: 0.9, label: 'Second', page: 'g1.html', links: [{label: 'Group one', page: 'g1.html'}]}],
    layers: [{id: 'groups', label: 'Group centres', entity_type: 'group', parent_sha256: digest,
      aggregation: 'mean-projected-coordinates', coordinate_decimals: 4, coverage: {shown: 1, total: 3},
      points: [{id: 'g1', label: 'Group one', page: 'g1.html', x: 0.2, y: 0.7, members: ['a', 'b']}]}]};
  return {entry, asset};
}

test('saved coordinate views share a frame and keep source counts and ordered destinations', () => {
  const {entry, asset} = savedFixture();
  const saved = readSet(entry, asset, null, root);
  assert.equal(saved.defaultView, 'groups');
  assert.deepEqual(saved.bounds, asset.frame);
  assert.equal(saved.yDown, false);
  assert.equal(saved.views.get('groups').coverage.total, 3);
  const raw = saved.views.get('observations');
  assert.equal(raw.coverage.total, null);
  assert.equal(raw.points[0].href, new URL('g1.html', root).href);
  assert.deepEqual(raw.points[0].links.map(link => link.href), ['g2.html', 'g1.html'].map(path => new URL(path, root).href));
  assert.match(raw.points[0].search, /alternate name/);

  for (const mutate of [
    a => { delete a.coverage.reasons.eligible; }, a => { a.coverage.total = 1; },
    a => { a.layers[0].points[0].x = 0.2002; }, a => { a.layers[0].points[0].members = ['a', 'missing']; },
    a => { a.layers[0].points[0].members = ['a', 'a']; }, a => { a.layers[0].parent_sha256 = 'b'.repeat(64); },
    a => { a.frame.xmax = 0.05; }, a => { a.layers[0].coverage.embedded = 1; },
    a => { a.points[0].links.pop(); }, a => { a.points[0].links.push(a.points[0].links[0]); },
    a => { a.source.sha256 = 'invalid'; }, a => { delete a.layers; a.source.sha256 = [a.source.sha256]; },
    a => { a.points[0].links = []; }, a => { a.points[0].search_terms = null; },
    a => { a.projection = 'umap'; }, a => { a.projection = {implementation: '  '}; },
    a => { a.projection = {method: 123}; }, a => { a.projection = {method: 'PaCMAP', distance: true}; },
    a => { a.encoder = {name: 2}; }, a => { a.encoder = null; }
  ]) {
    const invalid = structuredClone(asset);
    mutate(invalid);
    assert.throws(() => readSet(entry, invalid, null, root));
  }
  assert.doesNotThrow(() => readSet({...entry, coverage: asset.coverage}, asset, null, root));
  for (const change of [{records: {}}, {default_view: null}, {coverage: null}, {coverage: asset.layers[0].coverage}]) {
    assert.throws(() => readSet({...entry, ...change}, asset, null, root));
  }
  const empty = {...asset, points: [], layers: [], coverage: {...asset.coverage, shown: 0}};
  assert.equal(readSet({...entry, default_view: asset.view_id}, empty, null, root).points.length, 0);
});

test('member means respect decimal precision across finite frames', () => {
  const {entry, asset} = savedFixture();
  asset.frame.xmin = -Number.MAX_VALUE;
  asset.frame.xmax = Number.MAX_VALUE;
  const group = asset.layers[0].points[0];
  group.members = ['a'];
  group.y = asset.points[0].y;
  asset.points[0].x = 1e16;
  group.x = 1e16 + 2;
  assert.throws(() => readSet(entry, asset, null, root), /differs from its members/);
  group.x = 1e16;
  assert.doesNotThrow(() => readSet(entry, asset, null, root));
  group.members.push('b');
  group.y = 0.7;
  asset.points[0].x = asset.points[1].x = Number.MAX_VALUE;
  group.x = Number.MAX_VALUE;
  assert.doesNotThrow(() => readSet(entry, asset, null, root));
  asset.points[1].x = -Number.MAX_VALUE;
  group.x = 0.00005;
  const saved = readSet(entry, asset, null, root);
  const position = fitMap(saved.bounds, 300, 200, saved.yDown);
  assert.deepEqual(saved.views.get('observations').points.map(p => position(p)[0]), [282, 18]);
  assert.ok(saved.views.get('groups').points.every(p => position(p).every(Number.isFinite)));
  group.x = 0.00005000000000001;
  assert.throws(() => readSet(entry, asset, null, root), /differs from its members/);
});

function colorFixture() {
  const {entry, asset} = savedFixture();
  entry.default_view = asset.view_id;
  const colors = [
    {key: 'class', label: 'Class', fields: ['class', 'alternate'], missing: 'Unclassified'},
    {key: 'flag', label: 'Flag', fields: ['flag'], missing: 'Unassessed',
      boolean_labels: {true: 'Flagged', false: 'Unflagged'}},
  ];
  entry.view_profiles = {
    observations: {colors}, groups: {colors: [colors[0]]},
  };
  asset.points[0].metadata = {class: ' First ', flag: false};
  asset.points[1].metadata = {class: '  ', alternate: ' Second ', flag: true};
  const additional = Array.from({length: 10}, (_, i) => ({
    ...asset.points[0], id: 'extra-' + i, metadata: {class: i === 9 ? 'Second' : 'Other ' + i},
  }));
  asset.points.push(...additional);
  asset.coverage.shown = asset.points.length;
  return {entry, asset};
}

test('categorical colors preserve mode-specific populations, source-order ties and the top-ten cutoff', () => {
  const {entry, asset} = colorFixture();
  const collection = readSet(entry, asset, null, root);
  const colors = collection.views.get('observations').colors;
  const categories = colors.get('class');
  assert.deepEqual([...categories.legend.keys()], ['Second', 'First', ...Array.from({length: 8}, (_, i) => 'Other ' + i)]);
  assert.deepEqual(categories.legend.get('Second'), {count: 2, color: '#0f766e'});
  assert.equal(categories.groups.get('extra-8'), 'Other 8');
  assert.equal(categories.overflowCount, 1);
  assert.deepEqual([...colors.get('flag').legend.keys()], ['Unassessed', 'Unflagged', 'Flagged']);
  assert.deepEqual([...collection.views.get('groups').colors.get('class').legend.keys()], ['Unclassified']);
  for (const invalid of [[], [{}], [{...entry.view_profiles.observations.colors[0], fields: 'class'}]]) {
    const copy = structuredClone(entry);
    copy.view_profiles.observations.colors = invalid;
    assert.throws(() => readSet(copy, asset, null, root), /color/i);
    copy.sha256 = 'a'.repeat(64);
    assert.throws(() => readIndex({format_version: 1, default_set: copy.id, sets: [copy]}), /color/i);
  }
  asset.points[0].metadata.flag = 'false';
  assert.throws(() => readSet(entry, asset, null, root), /color field/i);
});

test('color legends count the entire view and keep the bookmark and text alternative in sync', async t => {
  const {entry, asset} = colorFixture();
  const {host, win, locate, status} = mockBrowser(t);
  const bytes = JSON.stringify(asset);
  entry.sha256 = createHash('sha256').update(bytes).digest('hex');
  const index = {format_version: 1, default_set: entry.id, sets: [entry]};
  t.mock.method(globalThis, 'fetch', async url =>
    new Response(url.pathname.endsWith('index.json') ? JSON.stringify(index) : bytes));
  win.location.search = '?q=second&color=flag&other=keep';
  win.location.hash = '#plot';
  const ready = status(detail => detail.count !== null);
  mountViewer(host);
  await ready;
  const color = locate(node => 'data-map-color' in node.attrs);
  const legend = locate(node => 'data-map-legend' in node.attrs);
  const results = locate(node => 'data-map-results' in node.attrs);
  assert.equal(color.value, 'flag');
  assert.deepEqual(legend.querySelectorAll('li').map(item => item.children[1].textContent),
    ['Unassessed (10)', 'Unflagged (1)', 'Flagged (1)']);
  assert.equal(results.children.length, 1);
  assert.equal(results.children[0].children.at(-1).textContent, ' · Flag: Flagged');
  const canvas = locate(node => 'data-map-canvas' in node.attrs);
  canvas.clientWidth = canvas.clientHeight = 240;
  canvas.getBoundingClientRect = () => ({left: 0, top: 0});
  const drawn = [];
  canvas.getContext = () => ({setTransform() {}, strokeRect() {}, beginPath() {}, arc(x, y) { drawn.push([x, y]); }, fill() {}});
  win.dispatchEvent(new Event('resize'));
  const click = new Event('click');
  Object.assign(click, {clientX: drawn.at(-1)[0] + canvas.clientLeft, clientY: drawn.at(-1)[1] + canvas.clientTop});
  canvas.dispatchEvent(click);
  const selected = locate(node => 'data-map-selected' in node.attrs);
  assert.equal(selected.children[0].children.at(-1).textContent, ' · Flag: Flagged');
  win.location.searchParams.set('color', 'retired');
  win.dispatchEvent(new Event('popstate'));
  assert.equal(color.value, 'retired');
  assert.match(legend.children[0].textContent, /unavailable/);
  color.value = 'class';
  color.dispatchEvent(new Event('change'));
  assert.equal(win.location.searchParams.has('color'), false);
  assert.equal(win.location.searchParams.get('other'), 'keep');
  assert.equal(win.location.hash, '#plot');
  assert.equal(color.children.some(option => option.value === 'retired'), false);
  assert.equal(legend.querySelectorAll('li').length, 10);
  assert.equal(legend.querySelectorAll('ul')[0].attrs.role, 'list');
  const overflow = locate(node => 'data-map-overflow' in node.attrs);
  assert.equal(overflow.children[0].attrs.style, 'background-color:#64748b');
  assert.equal(overflow.children[1].textContent, 'Remaining categories (1)');
  assert.match(locate(node => node.attrs.class === 'claw-map-high-contrast-note').textContent, /share one color/);
});

function filteredFixture() {
  const {entry, asset} = savedFixture();
  delete entry.default_view;
  delete asset.layers;
  entry.filters = [
    {key: 'format', label: 'Format', field: 'format', kind: 'text', values: ['letter', 'report']},
    {key: 'tag', label: 'Tag', field: 'tags', kind: 'terms'},
    {key: 'cited', label: 'Has citations', field: 'cited', kind: 'boolean'},
  ];
  entry.search_order = 'label-id-terms';
  asset.points[0].metadata = {format: 'letter', tags: ['blue', 'blue', 'red'], cited: false};
  asset.points[1].metadata = {format: 'other', tags: ['blue'], cited: null};
  return {entry, asset};
}

function layeredFilterFixture() {
  const {entry, asset} = savedFixture();
  const tags = {key: 'tag', field: 'tags', label: 'Tag', kind: 'terms', values: ['red', 'blue', 'new'],
    all_label: 'All tags', value_labels: {blue: 'Blue label'}};
  entry.view_profiles = {
    observations: {filters: [tags, {key: 'cited', field: 'cited', label: 'Has citations', kind: 'boolean'}],
      search_fields: ['label', 'id', 'metadata.optional', 'link_labels']},
    groups: {filters: [tags], search_fields: ['label', 'id', 'members']},
  };
  entry.reset_to_default_view = true;
  entry.preserve_set_param = true;
  entry.history_mode = 'replace';
  asset.points[0].metadata = {tags: ['red', 'blue', 'blue'], cited: true};
  asset.points[1].metadata = {tags: ['blue'], cited: false};
  asset.layers[0].points[0].metadata = {tags: ['red', 'blue'], optional: 'metadata only'};
  return {entry, asset};
}

for (const scenario of ['failed asset', 'colorless view', 'colorless view with local reset', 'host-owned color']) {
  test('Reset respects color bookmark ownership in a ' + scenario, async t => {
    const {entry, asset} = colorFixture();
    const localReset = scenario === 'colorless view with local reset';
    entry.reset_to_default_view = !localReset;
    delete entry.view_profiles.groups.colors;
    if (scenario === 'host-owned color') delete entry.view_profiles.observations.colors;
    const bytes = JSON.stringify(asset);
    entry.sha256 = createHash('sha256').update(bytes).digest('hex');
    const index = {format_version: 1, default_set: entry.id, sets: [entry]};
    const {host, win, locate, status} = mockBrowser(t);
    let fail = scenario === 'failed asset';
    t.mock.method(globalThis, 'fetch', async url => {
      if (url.pathname.endsWith('index.json')) return new Response(JSON.stringify(index));
      return fail ? new Response('', {status: 503}) : new Response(bytes);
    });
    win.location.search = '?mode=groups&color=flag&other=keep';
    win.location.hash = '#plot';
    const first = status(detail => fail ? detail.text.includes('503') : detail.count !== null);
    mountViewer(host);
    await first;
    const legend = locate(node => 'data-map-legend' in node.attrs);
    const reset = locate(node => /^Reset (map|search)/.test(node.textContent));
    if (scenario.startsWith('colorless view')) {
      assert.equal(legend.hidden, false);
      assert.equal(reset.textContent, 'Reset map');
      assert.match(legend.children[0].textContent, /“flag” is unavailable/);
      win.location.searchParams.delete('color');
      win.dispatchEvent(new Event('popstate'));
      assert.equal(legend.hidden, true);
      if (localReset) assert.equal(reset.textContent, 'Reset search');
      win.location.searchParams.set('color', 'new');
      win.dispatchEvent(new Event('popstate'));
      assert.match(legend.children[0].textContent, /“new” is unavailable/);
      assert.equal(reset.textContent, 'Reset map');
    } else {
      assert.equal(legend.hidden, true);
    }
    reset.dispatchEvent(new Event('click'));
    if (localReset) assert.equal(reset.textContent, 'Reset search');
    assert.equal(win.location.searchParams.get('color'), scenario === 'host-owned color' ? 'flag' : null);
    assert.equal(win.location.searchParams.get('other'), 'keep');
    assert.equal(win.location.hash, '#plot');
    if (fail) {
      fail = false;
      const ready = status(detail => detail.count !== null);
      locate(node => node.textContent === 'Retry').dispatchEvent(new Event('click'));
      await ready;
      assert.equal(locate(node => 'data-map-color' in node.attrs).value, 'class');
    }
  });
}

test('large category counts use the same locale formatting as map coverage', async t => {
  const {entry, asset} = colorFixture();
  const count = 1005;
  asset.points = Array.from({length: count}, (_, i) => ({...asset.points[0], id: 'item-' + i}));
  asset.coverage.shown = count;
  delete asset.layers;
  delete entry.view_profiles.groups;
  const bytes = JSON.stringify(asset);
  entry.sha256 = createHash('sha256').update(bytes).digest('hex');
  const index = {format_version: 1, default_set: entry.id, sets: [entry]};
  const {host, locate, status} = mockBrowser(t);
  t.mock.method(globalThis, 'fetch', async url => new Response(url.pathname.endsWith('index.json') ? JSON.stringify(index) : bytes));
  const ready = status(detail => detail.count === count);
  mountViewer(host);
  await ready;
  const legend = locate(node => 'data-map-legend' in node.attrs);
  assert.equal(legend.querySelectorAll('li')[0].children[1].textContent, 'First (' + count.toLocaleString() + ')');
});

for (const destinationOwnsColor of [true, false]) {
  test('switching sets checks the destination color ownership: ' + destinationOwnsColor, async t => {
    const {entry, asset} = colorFixture();
    const first = {...entry, id: 'plain', path: 'plain.json'};
    delete first.view_profiles;
    if (!destinationOwnsColor) delete entry.view_profiles;
    const firstBytes = JSON.stringify({...asset, set_id: first.id}), nextBytes = JSON.stringify(asset);
    first.sha256 = createHash('sha256').update(firstBytes).digest('hex');
    entry.sha256 = createHash('sha256').update(nextBytes).digest('hex');
    const index = {format_version: 1, default_set: first.id, sets: [first, entry]};
    const files = new Map([['index.json', JSON.stringify(index)], [first.path, firstBytes], [entry.path, nextBytes]]);
    const {host, win, locate, status} = mockBrowser(t);
    t.mock.method(globalThis, 'fetch', async url => new Response(files.get(url.pathname.split('/').pop())));
    win.location.search = '?color=retired&other=keep';
    const firstReady = status(detail => detail.count !== null);
    mountViewer(host);
    await firstReady;
    assert.equal(win.location.searchParams.get('color'), 'retired');
    const select = locate(node => node.textContent === 'Map set').children[0];
    const nextReady = status(detail => detail.count !== null);
    select.value = entry.id;
    select.dispatchEvent(new Event('change'));
    await nextReady;
    assert.equal(win.location.searchParams.get('color'), destinationOwnsColor ? null : 'retired');
    assert.equal(win.location.searchParams.get('other'), 'keep');
    if (destinationOwnsColor) assert.equal(locate(node => 'data-map-color' in node.attrs).value, 'class');
  });
}

test('native routes keep explicit cold defaults and a one-view host owns arbitrary mode spellings', async t => {
  const {entry, asset} = colorFixture();
  Object.assign(entry, {preserve_mode_param: true, preserve_cold_url: true, reset_to_default_view: true, history_mode: 'replace'});
  assert.throws(() => readSet(entry, asset, null, root), /single-view/);
  delete entry.view_profiles.groups;
  delete asset.layers;
  const bytes = JSON.stringify(asset);
  entry.sha256 = createHash('sha256').update(bytes).digest('hex');
  const index = {format_version: 1, default_set: entry.id, sets: [entry]};
  const mixed = {...index, sets: [entry, {...entry, id: 'second', preserve_mode_param: false}]};
  assert.throws(() => readIndex(mixed), /single-set.*mode/);
  const {host, win, locate, status} = mockBrowser(t);
  t.mock.method(globalThis, 'fetch', async url =>
    new Response(url.pathname.endsWith('index.json') ? JSON.stringify(index) : bytes));
  win.location.search = '?mode=host+value&color=class&other=keep';
  const ready = status(detail => detail.count !== null);
  mountViewer(host);
  await ready;
  assert.equal(win.location.search, '?mode=host+value&color=class&other=keep');
  const query = locate(node => node.textContent === 'Search map records').children[0];
  query.value = 'First';
  query.dispatchEvent(new Event('input'));
  assert.equal(win.location.search, '?mode=host+value&other=keep&q=First');
  win.location.search = '?mode=external&color=class';
  win.dispatchEvent(new Event('popstate'));
  assert.equal(win.location.search, '?mode=external&color=class');
  locate(node => node.textContent === 'Reset map').dispatchEvent(new Event('click'));
  assert.equal(win.location.search, '?mode=external');
});

test('each saved view can declare its own exact ordered substring fields and menu', () => {
  const {entry, asset} = layeredFilterFixture();
  const views = readSet(entry, asset, null, root).views;
  const parent = views.get('observations').points[0];
  assert.equal(parent.search, 'first a  group two group one');
  assert.deepEqual(parent.fields.get('tag'), ['red', 'blue']);
  const group = views.get('groups');
  assert.equal(group.points[0].search, 'group one g1 a b');
  assert.equal(group.filters.find(spec => spec.key === 'cited').kind, 'unavailable');
  assert.deepEqual(group.points[0].fields.get('cited'), []);
  const profile = entry.view_profiles.groups;
  profile.search_fields = ['search_terms'];
  asset.layers[0].points[0].search_terms = ['Existing', 'source terms'];
  assert.equal(readSet(entry, asset, null, root).views.get('groups').points[0].search, 'existing source terms');
  for (const fields of [['metadata.x.y'], ['label', 'label'], ['undeclared'], 'label']) {
    profile.search_fields = fields;
    assert.throws(() => readSet(entry, asset, null, root), /search fields/);
  }
  delete profile.search_fields;
  profile.filters[0] = {...profile.filters[0], value_labels: {outside: 'Outside'}};
  assert.throws(() => readSet(entry, asset, null, root), /value captions/);
  delete entry.view_profiles.groups;
  assert.throws(() => readSet(entry, asset, null, root), /view IDs/);
  entry.filters = [];
  assert.throws(() => readSet(entry, asset, null, root), /filter profile/);
});

test('route histories preserve host keys, native menu order and signed unavailable constraints', async t => {
  const {entry, asset} = layeredFilterFixture();
  entry.view_profiles.observations.search_fields = [];
  entry.view_profiles.observations.filters.push({key: 'format', label: 'Format', kind: 'unavailable'});
  const {host, win, locate, status, pushed} = mockBrowser(t);
  const bytes = JSON.stringify(asset);
  entry.sha256 = createHash('sha256').update(bytes).digest('hex');
  const index = {format_version: 1, default_set: entry.id, sets: [entry]};
  t.mock.method(globalThis, 'fetch', async url =>
    new Response(url.pathname.endsWith('index.json') ? JSON.stringify(index) : bytes));
  win.location.search = '?mode=observations&tag=red&format=retired&q=first&set=external&campaign=1';
  win.location.hash = '#map';
  const loaded = status(detail => detail.count === 0);
  mountViewer(host);
  assert.match((await loaded).text, /Unavailable in this view: Search, Format/);
  const select = key => locate(node => node.attrs['data-map-filter'] === key);
  const query = locate(node => node.tag === 'input');
  assert.equal(query.disabled, true);
  assert.deepEqual(select('tag').children.map(node => node.textContent),
    ['All tags (2)', 'red (1)', 'Blue label (2)', 'new (0)']);
  const bookmark = win.location.href;
  const reset = locate(node => node.textContent === 'Reset map');
  reset.dispatchEvent(new Event('click'));
  assert.equal(win.location.search, '?set=external&campaign=1');
  assert.equal(win.location.hash, '#map');
  assert.equal(query.disabled, false);
  assert.equal(pushed.length, 0);
  assert.equal(locate(node => node.textContent === 'Projection view').children[0].value, 'groups');
  win.location = new URL(bookmark);
  win.dispatchEvent(new Event('popstate'));
  assert.equal(select('format').value, 'retired');
  assert.equal(query.disabled, true);
  assert.match(locate(node => 'data-map-status' in node.attrs).textContent, /0 matching.*unavailable/i);
  win.location.search = '?mode=observations&tag=red&set=external';
  win.dispatchEvent(new Event('popstate'));
  assert.equal(select('format').parentElement.hidden, true);
  assert.match(locate(node => 'data-map-status' in node.attrs).textContent, /^1 matching records/);
  const other = {...entry, id: 'other'};
  assert.throws(() => readIndex({...index, sets: [entry, other]}), /single-set/);
});

test('normal reset history follows actual filter or view changes and keeps default-view controls', async t => {
  const {entry, asset} = layeredFilterFixture();
  delete entry.history_mode;
  entry.view_profiles.groups.filters = [];
  const bytes = JSON.stringify(asset);
  entry.sha256 = createHash('sha256').update(bytes).digest('hex');
  const index = {format_version: 1, default_set: entry.id, sets: [entry]};
  const {host, win, locate, pushed, status} = mockBrowser(t);
  t.mock.method(globalThis, 'fetch', async url =>
    new Response(url.pathname.endsWith('index.json') ? JSON.stringify(index) : bytes));
  win.location.search = '?q=group';
  const ready = status(detail => detail.count === 1);
  mountViewer(host);
  await ready;
  const facetGroup = locate(node => node.attrs['aria-label'] === 'Map filters');
  assert.equal(facetGroup.hidden, true);
  const originalControl = locate(node => node.attrs['data-map-filter'] === 'tag');
  const reset = locate(node => node.textContent === 'Reset map');
  reset.dispatchEvent(new Event('click'));
  assert.equal(pushed.length, 0);
  assert.equal(locate(node => node.attrs['data-map-filter'] === 'tag'), originalControl);
  const mode = locate(node => node.textContent === 'Projection view').children[0];
  mode.value = 'observations';
  mode.dispatchEvent(new Event('change'));
  assert.equal(facetGroup.hidden, false);
  reset.dispatchEvent(new Event('click'));
  assert.equal(pushed.length, 2);
  assert.equal(mode.value, 'groups');
  assert.equal(facetGroup.hidden, true);
});

test('single-view metadata distinguishes repeated, missing, unavailable and false values', () => {
  const {entry, asset} = filteredFixture();
  const {points} = readSet(entry, asset, null, root);
  assert.deepEqual([...points[0].fields], [['format', ['letter']], ['tag', ['blue', 'red']], ['cited', ['no']]]);
  assert.deepEqual([...points[1].fields], [['format', []], ['tag', ['blue']], ['cited', []]]);
  assert.ok(points[0].search.startsWith('first a alternate name'));
  delete asset.points[1].metadata;
  assert.deepEqual(readSet(entry, asset, null, root).points[1].fields.get('cited'), []);
  for (const invalid of [{cited: 'false'}, {tags: 'blue'}, {format: 3}, [], 'bad']) {
    asset.points[1].metadata = invalid;
    assert.throws(() => readSet(entry, asset, null, root), /metadata/);
  }
  asset.points[1].metadata = null;
  for (const change of [{key: 'q'}, {key: 'format'}, {kind: 'unknown'}, {field: '../path'},
    {values: ['a', 'a']}, {values: []}, {values: 'blue'}]) {
    const invalid = {...entry, filters: [entry.filters[0], {...entry.filters[1], ...change}]};
    assert.throws(() => readSet(invalid, asset, null, root), /filter/i);
  }
  assert.throws(() => readSet({...entry, search_order: 'unexpected'}, asset, null, root), /search order/);
  assert.throws(() => readSet(entry, savedFixture().asset, null, root), /single coordinate view/);
  assert.throws(() => readSet({...set, filters: entry.filters}, payload, records, root), /saved coordinates/);
});

test('a compound bookmark uses the same records for counts and links and preserves foreign keys', async t => {
  const {entry, asset} = filteredFixture();
  const {host, win, locate, status} = mockBrowser(t);
  const bytes = JSON.stringify(asset);
  entry.sha256 = createHash('sha256').update(bytes).digest('hex');
  const index = {format_version: 1, default_set: entry.id, sets: [entry]};
  t.mock.method(globalThis, 'fetch', async url =>
    new Response(url.pathname.endsWith('index.json') ? JSON.stringify(index) : bytes));
  win.location.search = '?cited=no&tag=red&format=letter&q=first+a&other=keep';
  const ready = status(detail => detail.count === 1);
  mountViewer(host);
  await ready;
  const resultIds = () => locate(node => 'data-map-results' in node.attrs).children.map(row => row.dataset.mapPoint);
  assert.deepEqual(resultIds(), ['a']);
  const tags = locate(node => node.attrs['data-map-filter'] === 'tag');
  assert.deepEqual(tags.children.map(option => option.textContent), ['All (2)', 'blue (2)', 'red (1)']);
  win.location.search = '?format=other&other=keep';
  win.dispatchEvent(new Event('popstate'));
  assert.deepEqual(resultIds(), []);
  assert.ok(locate(node => node.textContent === 'other (0)'));
  locate(node => node.textContent === 'Reset search and filters').dispatchEvent(new Event('click'));
  assert.equal(win.location.search, '?other=keep');
  assert.deepEqual(resultIds(), ['a', 'b']);
  assert.equal(locate(node => node.textContent === 'other (0)'), undefined);
  assert.ok(locate(node => node.textContent === 'report (0)'));
});

test('switching saved modes restores the bookmark and leaves the parent asset cached', async t => {
  const {entry, asset} = savedFixture();
  const {host, win, locate, status} = mockBrowser(t);
  const bytes = JSON.stringify(asset);
  entry.sha256 = createHash('sha256').update(bytes).digest('hex');
  const index = {format_version: 1, default_set: entry.id, sets: [entry]};
  const requests = [];
  t.mock.method(globalThis, 'fetch', async url => {
    requests.push(url.pathname);
    return new Response(url.pathname.endsWith('/index.json') ? JSON.stringify(index) : bytes);
  });
  const loaded = status(detail => detail.count === 1);
  win.location.searchParams.set('mode', 'invalid');
  mountViewer(host);
  await loaded;
  const label = locate(node => node.textContent === 'Projection view');
  const mode = label.children[0];
  assert.equal(label.hidden, false);
  assert.equal(mode.value, 'groups');
  assert.equal(win.location.searchParams.has('mode'), false);
  const provenance = locate(node => 'data-map-provenance' in node.attrs);
  assert.match(provenance.children[0].textContent, /mean member positions.*no original-space distance/);
  assert.match(locate(node => 'data-map-coverage' in node.attrs).textContent, /1 of 3 shown/);
  mode.value = 'observations';
  mode.dispatchEvent(new Event('change'));
  assert.equal(win.location.searchParams.get('mode'), 'observations');
  assert.match(locate(node => 'data-map-coverage' in node.attrs).textContent, /total unknown.*Population unreported/);
  assert.equal(locate(node => node.tag === 'summary').textContent, '2 linked records');
  assert.match(locate(node => node.tag === 'summary').attrs['aria-label'], /First \(a\)/);
  const multi = locate(node => 'data-map-results' in node.attrs).children[0];
  assert.deepEqual(multi.walk().filter(n => n.tag === 'a').map(n => n.textContent), ['Group two', 'Group one']);
  assert.ok(multi.walk().filter(n => n.tag === 'a').every(n => n.attrs['aria-label'].includes('First (a)')));
  assert.match(multi.walk().find(n => n.tag === 'a' && n.textContent === 'Group one').attrs['aria-label'], /primary/);
  assert.equal(multi.walk().find(n => n.textContent === ' (primary)').attrs['aria-hidden'], 'true');
  assert.match(provenance.children[0].textContent, /two-dimensional map approximate/);
  const single = locate(node => 'data-map-results' in node.attrs).children[1];
  assert.match(single.children[0].textContent, /Second \(b\)/);
  assert.equal(single.children[1].attrs['aria-hidden'], 'true');
  assert.equal(single.children[2].textContent, 'Group one');
  assert.equal(single.children[2].attrs.href, new URL('g1.html', root).href);
  assert.match(single.children[2].attrs['aria-label'], /Second \(b\)/);
  const canvas = locate(node => 'data-map-canvas' in node.attrs);
  canvas.clientWidth = 240; canvas.clientHeight = 240;
  canvas.getBoundingClientRect = () => ({left: 0, top: 0});
  const drawn = [];
  canvas.getContext = () => ({setTransform() {}, strokeRect() {}, beginPath() {}, arc(x, y) { drawn.push([x, y]); }, fill() {}});
  win.dispatchEvent(new Event('resize'));
  const click = new Event('click');
  Object.assign(click, {clientX: drawn[1][0] + canvas.clientLeft, clientY: drawn[1][1] + canvas.clientTop});
  canvas.dispatchEvent(click);
  const chosen = locate(node => 'data-map-selected' in node.attrs).children[0];
  assert.equal(chosen.children[2].textContent, 'Group one');
  assert.equal(chosen.children[2].attrs['aria-label'], single.children[2].attrs['aria-label']);
  win.location.searchParams.delete('mode');
  win.dispatchEvent(new Event('popstate'));
  assert.equal(mode.value, 'groups');
  assert.equal(locate(node => 'data-map-selected' in node.attrs).children.length, 0);
  assert.equal(requests.length, 2);
});

test('switching away from a loading set clears its bookmarked view', async t => {
  const {entry, asset} = savedFixture();
  const {host, win, locate, status} = mockBrowser(t);
  const bytes = JSON.stringify(asset);
  const otherBytes = JSON.stringify({...asset, set_id: 'other'});
  const digest = text => createHash('sha256').update(text).digest('hex');
  entry.sha256 = digest(bytes);
  const other = {...entry, id: 'other', path: 'other.json', default_view: 'observations', sha256: digest(otherBytes)};
  const index = {format_version: 1, default_set: entry.id, sets: [entry, other]};
  let started, release;
  const fetching = new Promise(resolve => { started = resolve; });
  const blocked = new Promise(resolve => { release = resolve; });
  t.mock.method(globalThis, 'fetch', async url => {
    if (url.pathname.endsWith('/index.json')) return new Response(JSON.stringify(index));
    if (url.pathname.endsWith('/other.json')) return new Response(otherBytes);
    started();
    await blocked;
    return new Response(bytes);
  });
  win.location.searchParams.set('mode', 'groups');
  mountViewer(host);
  await fetching;
  const mode = locate(node => node.textContent === 'Projection view').children[0];
  mode.dispatchEvent(new Event('change'));
  assert.equal(win.location.searchParams.get('mode'), 'groups');
  const loaded = status(detail => detail.count === 2);
  const select = locate(node => node.textContent === 'Map set').children[0];
  select.value = other.id;
  select.dispatchEvent(new Event('change'));
  release();
  await loaded;
  assert.equal(win.location.searchParams.has('mode'), false);
  assert.equal(locate(node => node.textContent === 'Projection view').children[0].value, 'observations');
});

test('single-view maps remove stale bookmarks and prior view options', async t => {
  const {entry, asset} = savedFixture();
  const {host, win, locate, status} = mockBrowser(t);
  const single = {...asset, layers: [], set_id: 'single'};
  const governed = [{identifier: 'h', label: 'One habitat', x: 0, y: 1, page: 'h.html'}];
  const counts = {total: 1, eligible: 1, embedded: 1, shown: 1};
  const data = new Map([['saved.json', asset], ['single.json', single], ['habitat.json', governed]]);
  const sets = [entry, {...entry, id: 'single', path: 'single.json', default_view: 'observations'},
    {...set, id: 'habitat', path: 'habitat.json', point_format: 'governed-text-v1', coverage: counts}];
  for (const item of sets) item.sha256 = createHash('sha256').update(JSON.stringify(data.get(item.path))).digest('hex');
  data.set('index.json', {format_version: 1, default_set: entry.id, sets});
  t.mock.method(globalThis, 'fetch', async url => new Response(JSON.stringify(data.get(url.pathname.split('/').pop()))));
  const initial = status(detail => detail.count === 1);
  mountViewer(host);
  await initial;
  const mode = locate(node => node.textContent === 'Projection view').children[0];
  assert.equal(mode.children.length, 2);
  for (const [id, count, options] of [['single', 2, 1], ['habitat', 1, 0]]) {
    win.location.searchParams.set('set', id);
    win.location.searchParams.set('mode', 'stale');
    const loaded = status(detail => detail.count === count);
    win.dispatchEvent(new Event('popstate'));
    await loaded;
    assert.equal(win.location.searchParams.has('mode'), false);
    assert.equal(mode.children.length, options);
  }
});

test('Back restores one exact record link and preserves the host history state', async t => {
  for (const selected of [false, true]) {
    await t.test(selected ? 'canvas selection' : 'second result page', async t => {
      const {entry, asset} = savedFixture();
      const {host, win, doc, locate, status} = mockBrowser(t);
      entry.default_view = 'observations';
      const extra = Array.from({length: 20}, (_, i) => ({...asset.points[1], id: 'row-' + i}));
      asset.points.unshift(...extra);
      asset.coverage.shown = asset.points.length;
      const bytes = JSON.stringify(asset);
      entry.sha256 = createHash('sha256').update(bytes).digest('hex');
      const index = {format_version: 1, default_set: entry.id, sets: [entry]};
      t.mock.method(globalThis, 'fetch', async url => new Response(url.pathname.endsWith('index.json') ? JSON.stringify(index) : bytes));
      const marker = {index: indexURL.href, pageURL: win.location.href, point: 'a', href: new URL('g2.html', root).href, selected};
      win.performance = {getEntriesByType: () => [{type: 'back_forward'}]};
      history.state = {hostValue: 7, clawMapReturn: marker};
      const loaded = status(detail => detail.count === asset.points.length);
      mountViewer(host);
      await loaded;
      const link = doc.activeElement;
      assert.equal(link.href, marker.href);
      assert.equal(link.closest('details').open, true);
      assert.equal(link.closest('[data-map-point]').dataset.mapPoint, 'a');
      assert.equal(locate(node => 'data-map-selected' in node.attrs).contains(link), selected);
      assert.deepEqual(history.state, {hostValue: 7});

      const click = new Event('click');
      Object.defineProperties(click, {target: {value: link}, button: {value: 0}});
      host.dispatchEvent(click);
      assert.deepEqual(history.state, {hostValue: 7, clawMapReturn: marker});
      const resumed = new Event('pageshow');
      Object.defineProperty(resumed, 'persisted', {value: true});
      win.dispatchEvent(resumed);
      assert.deepEqual(history.state, {hostValue: 7});
      const hostArray = ['existing state'];
      history.state = hostArray;
      host.dispatchEvent(click);
      assert.equal(history.state, hostArray);
      history.state = {hostValue: 7, clawMapReturn: marker};
      const mode = locate(node => node.textContent === 'Projection view').children[0];
      mode.value = 'groups';
      mode.dispatchEvent(new Event('change'));
      assert.deepEqual(history.state, {hostValue: 7});
    });
  }
});

test('set identity, availability, and defaults obey the v1 index contract', () => {
  const planned = {id: 'later', label: 'Future set', modality: 'text', entity_type: 'record',
    status: 'planned', reason: 'No curated cohort yet.'};
  const index = {format_version: 1, default_set: 'text', sets: [
    set, {...set, id: 'second', label: 'Second set'}, planned]};
  assert.equal(readIndex(index), index);
  assert.throws(() => readIndex({...index, sets: [set, set]}), /duplicate/i);
  assert.throws(() => readIndex({...index, default_set: 'unknown'}), /default/);
  assert.throws(() => readIndex({...index, sets: [{...set, sha256: 'not a hash'}]}), /SHA-256/);
  assert.throws(() => readIndex({...index, sets: [{...set, records: {path: 'labels.json', sha256: null}}]}), /SHA-256/);
  for (const invalid of [{modality: null}, {modality: 'UpperCase'}, {entity_type: ' '},
    {id: 'bad/id'}, {id: 'x'.repeat(81)}, {representation: ' '}, {representation: null}]) {
    assert.throws(() => readIndex({...index, sets: [{...set, ...invalid}]}), /Invalid/);
  }
  assert.throws(() => readIndex({...index, default_set: 'later'}), /ready/);
  for (const status of ['planned', 'blocked']) {
    assert.throws(() => readIndex({...index, sets: [set, {...planned, status, reason: ' '}]}), /reason/);
  }
  const allPlanned = {...index, default_set: 'later', sets: [planned]};
  assert.equal(readIndex(allPlanned), allPlanned);
});

test('named projection joins by exact ID and preserves source coordinates and co-located points', () => {
  const result = readSet(set, payload, records, root);
  assert.deepEqual(result.points.map(p => [p.id, p.x, p.y]), points);
  assert.equal(result.points[0].label, 'Second');
  assert.equal(result.points[0].href, 'https://example.org/Mech/pages/catalogue/R2.html');
  assert.equal(result.points[1].href, 'https://example.org/Mech/pages/record.html?id=1');
  assert.deepEqual(result.coverage, coverage);
  const idOnly = readSet(set, payload, null, root);
  assert.deepEqual(idOnly.points.map(p => [p.label, p.href]), [['R:2', null], ['R:1', null]]);
  assert.throws(() => readSet(set, payload, records.slice(0, 1), root), /metadata is incomplete/);
  assert.throws(() => readSet(set, payload, [records[0], records[0]], root), /duplicate record metadata/);
  assert.throws(() => readSet(set, {...payload, set_id: 'second'}, records, root), /does not match/);
  for (const field of ['modality', 'entity_type', 'representation']) {
    assert.throws(() => readSet(set, {...payload, [field]: 'different'}, records, root), /does not match/);
    assert.throws(() => readSet({...set, [field]: 'different'}, payload, records, root), /does not match/);
  }
  assert.deepEqual(readSet({...set, representation: 'definition'}, {...payload, representation: 'definition'},
    records, root).points, result.points);
  assert.throws(() => readSet(set, {...payload, points: [points[0], points[0]]}, records, root), /duplicate/);
  assert.throws(() => readSet(set, {...payload, points: [[points[0][0], Infinity, 0], points[1]]}, records, root), /point/);
  assert.throws(() => readSet(set, {...payload, coverage: {...coverage, shown: 3}}, records, root), /coverage/);
  assert.throws(() => readSet({...set, coverage: {...coverage, eligible: 4}}, payload, records, root), /coverage/);
});

test('governed point arrays retain the legacy frame, URLs, coverage and actual metadata', () => {
  const governed = {...set, point_format: 'governed-text-v1', encoder: {model: 'pinned-model'},
    projection: {implementation: 'pacmap.PaCMAP', distance: 'euclidean'}};
  const native = points.map(([identifier, x, y], i) => ({
    identifier, x, y, label: records[1 - i].label, page: records[1 - i].page}));
  const result = readSet(governed, native, null, root);
  assert.equal(result.governed, true);
  assert.deepEqual(result.points.map(p => [p.id, p.x, p.y]), points);
  assert.deepEqual(result.projection, governed.projection);
  assert.deepEqual(result.encoder, governed.encoder);
  assert.throws(() => readSet({...governed, point_format: 'guessed'}, native, null, root), /Unsupported/);
  assert.throws(() => readSet(governed, native, records, root), /Invalid record metadata/);
});

test('map assets may share a sibling directory inside the host site', () => {
  assert.equal(sitePath('../text-map-source/points.json', indexURL, root).href,
    'https://example.org/Mech/pages/text-map-source/points.json');
  for (const unsafe of ['../../other/index.json', '//another.example/path', 'javascript:alert(1)',
    'https://another.example/path', '../%2e%2e/other/file', 'file%2funsafe', 'file\\unsafe']) {
    assert.throws(() => sitePath(unsafe, indexURL, root));
  }
  assert.throws(() => readSet(set, payload, [records[0], {...records[1], page: '../outside'}], root));
});

test('fitted coordinates preserve shape, centering and native Y direction in each viewport', () => {
  const bounds = {xmin: 3, xmax: 9, ymin: -4, ymax: 8};
  for (const [width, height] of [[900, 300], [320, 600], [24, 28]]) {
    for (const yDown of [true, false]) {
      const at = fitMap(bounds, width, height, yDown);
      const mid = at({x: 6, y: 2});
      assert.deepEqual(mid, [width / 2, height / 2]);
      const dx = at({x: 7, y: 2})[0] - mid[0];
      const dy = at({x: 6, y: 3})[1] - mid[1];
      assert.ok(dx > 0 && (yDown ? dy > 0 : dy < 0));
      assert.ok(Math.abs(dx - Math.abs(dy)) < 1e-10);
      const corner = at({x: 3, y: -4});
      assert.ok(corner[0] >= 0 && corner[0] <= width && corner[1] >= 0 && corner[1] <= height);
    }
  }
  const vertical = fitMap({xmin: 4, xmax: 4, ymin: -1, ymax: 1}, 300, 200, true);
  assert.deepEqual(vertical({x: 4, y: 1}), [150, 182]);
  const horizontal = fitMap({xmin: 1, xmax: 7, ymin: 4, ymax: 4}, 300, 200, false);
  assert.deepEqual(horizontal({x: 1, y: 4}), [18, 100]);
  const single = fitMap({xmin: 6, xmax: 6, ymin: -5, ymax: -5}, 300, 200, true);
  assert.deepEqual(single({x: 6, y: -5}), [150, 100]);
  for (const extreme of [Number.MIN_VALUE, Number.MAX_VALUE]) {
    const at = fitMap({xmin: -extreme, xmax: extreme, ymin: 0, ymax: 0}, 300, 200, true);
    assert.deepEqual(at({x: extreme, y: 0}), [282, 100]);
  }
});

test('integrity checks use actual bytes for both map and metadata assets', async t => {
  const bytes = ' {"payload": true}\n';
  const digest = createHash('sha256').update(bytes).digest('hex');
  t.mock.method(globalThis, 'fetch', async () => new Response(bytes));
  assert.deepEqual(await readJSON(indexURL, digest), {payload: true});
  await assert.rejects(readJSON(indexURL, '0'.repeat(64)), /Checksum mismatch/);
  await assert.rejects(readJSON(indexURL, 'wrong'), /SHA-256/);
});

function mockBrowser(t) {
  // This DOM models controls, URLs and text. The pilot exercises actual canvas, CSS and focus in Chrome.
  class Node extends EventTarget {
    constructor(tag) { super(); this.tag = tag; this.children = []; this.attrs = {}; this.dataset = {}; this.clientWidth = 0; this.clientLeft = 0; this.clientTop = 0; }
    setAttribute(key, value) {
      this.attrs[key] = value;
      if (key === 'data-map-point') this.dataset.mapPoint = value;
      if (key === 'href') this.href = value;
      if (key === 'value') this.value = value;
    }
    append(...children) { for (const child of children) child.parentElement = this; this.children.push(...children); }
    replaceChildren(...children) { this.children = []; this.append(...children); this.textContent = ''; }
    remove() { this.parentElement.children = this.parentElement.children.filter(node => node !== this); }
    walk() { return [this, ...this.children.flatMap(child => child.walk())]; }
    querySelectorAll(tag) { return this.walk().filter(child => child.tag === tag); }
    contains(node) { return this.walk().includes(node); }
    closest(selector) {
      if ((selector === 'a[href]' && this.href) || (selector === '[data-map-point]' && this.dataset.mapPoint) ||
          selector === this.tag) return this;
      return this.parentElement?.closest(selector);
    }
    focus() { doc.activeElement = this; }
  }
  const host = new Node('section');
  host.dataset = {index: 'index.json', recordRoot: '../'};
  const doc = {createElement: tag => new Node(tag), createTextNode: text => {
    const node = new Node('text'); node.textContent = text; return node;
  }};
  const win = new EventTarget();
  win.location = new URL('https://example.org/Mech/pages/text-map/?other=keep');
  const pushed = [];
  const globals = {document: doc, window: win, history: {
    state: null, replaceState(state, _title, url) { this.state = state; win.location = new URL(url); },
    pushState(state, _title, url) { this.state = state; pushed.push(url.href); win.location = new URL(url); }
  }, getComputedStyle: () => ({getPropertyValue: () => ''}), CustomEvent: class extends Event {
    constructor(name, args) { super(name, args); this.detail = args.detail; }
  }};
  for (const [name, value] of Object.entries(globals)) {
    const previous = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, {value, configurable: true});
    t.after(() => previous ? Object.defineProperty(globalThis, name, previous) : delete globalThis[name]);
  }
  const locate = predicate => host.walk().find(predicate);
  function status(check) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { host.removeEventListener('claw-map-status', listener); reject(new Error('Missing map status')); }, 3000);
      function listener(event) {
        if (check(event.detail)) {
          clearTimeout(timer); host.removeEventListener('claw-map-status', listener); resolve(event.detail);
        }
      }
      host.addEventListener('claw-map-status', listener);
    });
  }
  return {host, doc, win, pushed, locate, status};
}

test('mounted reader fetches only the chosen set and rejects stale or corrupt results', async t => {
  const {host, doc, win, pushed, locate, status} = mockBrowser(t);
  const many = Array.from({length: 24}, (_, i) => ['ID:' + i, i, i]);
  const counts = {shown: 24, eligible: 24, embedded: 24, total: 24};
  const first = {...payload, set_id: 'first', points: many, coverage: counts,
    projection: {implementation: 'pacmap.PaCMAP', distance: 'euclidean'}};
  const second = {...payload, set_id: 'second'};
  const files = new Map();
  const calls = [];
  const checksum = body => createHash('sha256').update(body).digest('hex');
  const entries = [first, second].map(data => {
    const path = data.set_id + '.json';
    const body = JSON.stringify(data);
    files.set(path, body);
    return {...set, id: data.set_id, label: data.set_id, path, sha256: checksum(body), coverage: data.coverage};
  });
  const sidecar = {path: 'bad-records.json', sha256: checksum('null')};
  files.set(sidecar.path, 'null');
  const third = {...second, set_id: 'third'};
  const thirdBytes = JSON.stringify(third);
  files.set('third.json', thirdBytes);
  entries.push({...entries[1], id: 'third', label: 'Invalid sidecar', path: 'third.json',
    sha256: checksum(thirdBytes), records: sidecar});
  files.set('index.json', JSON.stringify({format_version: 1, default_set: 'first', sets: entries}));
  let releaseSecond;
  let secondStarted;
  const secondRequested = new Promise(resolve => { secondStarted = resolve; });
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    const filename = new URL(url).pathname.split('/').at(-1);
    assert.equal(init.redirect, 'error');
    assert.equal(init.credentials, 'same-origin');
    if (filename !== 'index.json') assert.ok(init.signal instanceof AbortSignal);
    calls.push(filename);
    if (filename === 'second.json' && !releaseSecond) {
      await new Promise(resolve => { releaseSecond = resolve; secondStarted(); });
    }
    return new Response(files.get(filename), {status: 200});
  });
  const done = status(detail => detail.count === 24);
  mountViewer(host);
  await done;
  assert.deepEqual(calls, ['index.json', 'first.json']);
  const select = locate(node => node.tag === 'select');
  const resultList = locate(node => 'data-map-results' in node.attrs);
  const provenance = locate(node => 'data-map-provenance' in node.attrs);
  assert.match(provenance.children[0].textContent, /Projection input metric is euclidean/);
  assert.match(provenance.children[0].textContent, /two-dimensional map approximate/);
  const canvas = locate(node => 'data-map-canvas' in node.attrs);
  canvas.clientWidth = 360;
  canvas.clientHeight = 120;
  canvas.getBoundingClientRect = () => ({left: 12, top: 5});
  let drawn = [];
  canvas.getContext = () => ({setTransform() {}, strokeRect() {}, beginPath() {}, arc(x, y) { drawn.push([x, y]); }, fill() {}});
  win.dispatchEvent(new Event('resize'));
  assert.deepEqual(drawn[0], [138, 102]);
  const click = new Event('click');
  Object.assign(click, {clientX: 12 + 138, clientY: 5 + 102});
  canvas.dispatchEvent(click);
  const selected = locate(node => 'data-map-selected' in node.attrs);
  assert.equal(selected.children[0].children[0].textContent, 'ID:0');
  const next = locate(node => node.textContent === 'Next');
  const previous = locate(node => node.textContent === 'Previous');
  assert.equal(resultList.children.length, 20);
  next.focus();
  next.dispatchEvent(new Event('click'));
  assert.equal(doc.activeElement, previous);
  assert.equal(resultList.children.length, 4);
  const fetched = [...calls];
  win.location.hash = 'map-search';
  win.dispatchEvent(new Event('popstate'));
  assert.equal(resultList.children.length, 4);
  assert.equal(selected.children[0].children[0].textContent, 'ID:0');
  assert.deepEqual(calls, fetched);
  previous.dispatchEvent(new Event('click'));
  assert.equal(doc.activeElement, next);
  assert.equal(resultList.children.length, 20);
  win.location.searchParams.set('q', 'ID:23');
  win.dispatchEvent(new Event('popstate'));
  assert.equal(resultList.children.length, 1);
  assert.deepEqual(calls, fetched);
  const query = locate(node => node.tag === 'input');
  query.value = 'ID:23';
  query.dispatchEvent(new Event('input'));
  assert.equal(resultList.children.length, 1);
  assert.equal(win.location.searchParams.get('q'), 'ID:23');
  locate(node => node.textContent === 'Reset search').dispatchEvent(new Event('click'));
  assert.equal(doc.activeElement, query);
  assert.equal(win.location.searchParams.get('q'), null);
  assert.equal(win.location.searchParams.get('other'), 'keep');
  select.value = 'second';
  select.dispatchEvent(new Event('change'));
  await secondRequested;
  assert.equal(new URL(pushed.at(-1)).searchParams.get('set'), 'second');
  assert.equal(resultList.children.length, 0);
  const firstAgain = status(detail => detail.count === 24);
  win.location.searchParams.delete('set');
  win.dispatchEvent(new Event('popstate'));
  await firstAgain;
  assert.equal(select.value, 'first');
  releaseSecond();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(resultList.children[0].children[0].textContent, 'ID:0');
  files.set('second.json', '{}');
  const failed = status(detail => detail.text.includes('Checksum mismatch'));
  select.value = 'second';
  select.dispatchEvent(new Event('change'));
  await failed;
  assert.equal(resultList.children.length, 0);
  assert.equal(locate(node => node.textContent === 'Retry').hidden, false);
  files.set('second.json', JSON.stringify(second));
  const recovered = status(detail => detail.count === 2);
  locate(node => node.textContent === 'Retry').dispatchEvent(new Event('click'));
  await recovered;
  assert.equal(win.location.searchParams.get('set'), 'second');
  assert.doesNotMatch(provenance.children[0].textContent, /metric|euclidean/i);
  assert.match(provenance.children[0].textContent, /two-dimensional map approximate/);
  const badMetadata = status(detail => detail.text.includes('Invalid record metadata'));
  select.value = 'third';
  select.dispatchEvent(new Event('change'));
  await badMetadata;
  assert.equal(resultList.children.length, 0);
  assert.equal(locate(node => node.textContent === 'Retry').hidden, false);
});

test('mounted reader retries the index, selects governed ties and synchronizes unavailable states', async t => {
  const {host, win, locate, status} = mockBrowser(t);
  const body = JSON.stringify([
    {identifier: 'A', x: 0, y: 0, label: 'First', page: 'one.html'},
    {identifier: 'B', x: 0, y: 0, label: 'Second', page: 'two.html'},
    {identifier: 'C', x: 0, y: 1, label: 'Third', page: 'three.html'},
  ]);
  const digest = createHash('sha256').update(body).digest('hex');
  const governed = {...set, id: 'habitats', point_format: 'governed-text-v1', path: 'points.json', sha256: digest,
    coverage: {shown: 3, embedded: 3, eligible: 3, total: 3}, provenance: {path: 'manifest.json', label: '  '}};
  const blocked = {...set, id: 'later', status: 'blocked', reason: 'Awaiting an assessed cohort.'};
  const badRoute = {...set, id: 'bad-route', path: 'unneeded.json', records: {path: '../../elsewhere.json', sha256: digest}};
  const failedPair = {...set, id: 'failed-pair', path: 'broken.json', records: {path: 'slow.json', sha256: digest}};
  const catalogue = {format_version: 1, default_set: 'habitats', sets: [governed, blocked, badRoute, failedPair]};
  const requests = [];
  let attempts = 0, siblingCanceled = false;
  t.mock.method(globalThis, 'fetch', async (url, {signal}) => {
    const name = new URL(url).pathname.split('/').at(-1);
    requests.push(name);
    if (name === 'index.json') {
      return ++attempts === 1 ? new Response(null, {status: 503}) : new Response(JSON.stringify(catalogue));
    }
    if (name === 'points.json') return new Response(body);
    if (name === 'broken.json') return new Response(null, {status: 404});
    if (name === 'slow.json') return new Promise((_, reject) => signal.addEventListener('abort', () => {
      siblingCanceled = true; reject(signal.reason);
    }));
    throw new Error('Unexpected request: ' + name);
  });
  const failed = status(detail => detail.text.includes('HTTP 503'));
  mountViewer(host);
  const label = locate(node => node.tag === 'label' && node.textContent === 'Map set');
  assert.equal(label.hidden, true);
  await failed;
  assert.equal(label.hidden, true);
  const loaded = status(detail => detail.count === 3);
  locate(node => node.textContent === 'Retry').dispatchEvent(new Event('click'));
  await loaded;
  assert.equal(label.hidden, false);
  assert.equal(locate(node => 'data-map-provenance' in node.attrs).children.at(-1).textContent, 'Projection data');
  const canvas = locate(node => 'data-map-canvas' in node.attrs);
  canvas.clientWidth = 200; canvas.clientHeight = 200; canvas.clientLeft = 1; canvas.clientTop = 1;
  canvas.getBoundingClientRect = () => ({left: 10, top: 20});
  const dots = [];
  canvas.getContext = () => ({setTransform() {}, strokeRect() {}, beginPath() {}, arc(x, y) { dots.push([x, y]); }, fill() {}});
  win.dispatchEvent(new Event('resize'));
  assert.deepEqual(dots, [[100, 18], [100, 18], [100, 182]]);
  const hover = locate(node => 'data-map-hover' in node.attrs);
  const move = new Event('pointermove');
  Object.assign(move, {clientX: 111, clientY: 39, pointerType: 'mouse'});
  canvas.dispatchEvent(move);
  assert.equal(hover.textContent, 'First (A) · 2 nearby points. Click to choose.');
  move.clientY = 203;
  canvas.dispatchEvent(move);
  assert.equal(hover.textContent, 'Third (C)');
  win.dispatchEvent(new Event('pagehide'));
  assert.equal(hover.textContent, '');
  canvas.dispatchEvent(move);
  assert.equal(hover.textContent, 'Third (C)');
  canvas.dispatchEvent(new Event('pointerleave'));
  assert.equal(hover.textContent, '');
  const click = new Event('click');
  Object.assign(click, {clientX: 111, clientY: 39});
  canvas.dispatchEvent(click);
  assert.deepEqual(locate(node => 'data-map-selected' in node.attrs).children.map(item => item.children[0].attrs.href),
    ['https://example.org/Mech/pages/one.html', 'https://example.org/Mech/pages/two.html']);
  const select = locate(node => node.tag === 'select');
  select.value = 'later';
  select.dispatchEvent(new Event('change'));
  const unavailable = status(detail => detail.count === null && detail.query === 'prefix:');
  host.dispatchEvent(new CustomEvent('claw-map-query', {detail: {query: 'prefix:'}}));
  assert.match((await unavailable).text, /Awaiting an assessed cohort/);
  const reset = status(detail => detail.count === null && detail.query === '');
  locate(node => node.textContent === 'Reset search').dispatchEvent(new Event('click'));
  assert.match((await reset).text, /blocked/);
  const before = [...requests];
  const invalid = status(detail => detail.text.includes('outside this catalogue'));
  select.value = 'bad-route'; select.dispatchEvent(new Event('change'));
  await invalid;
  assert.deepEqual(requests, before);
  const pair = status(detail => detail.text.includes('HTTP 404'));
  select.value = 'failed-pair'; select.dispatchEvent(new Event('change'));
  await pair;
  assert.equal(siblingCanceled, true);
});

for (const width of [320, 1024]) {
  test(`selection and keyboard focus mark isolated and crowded records at ${width}px`, async t => {
    const {host, doc, win, locate, status} = mockBrowser(t);
    // A and B coincide. C lies within the same hit radius even at desktop width.
    const body = JSON.stringify([0, 0, 0.01, 1].map((x, i) => ({
      identifier: 'ABCD'[i], label: 'Record ' + i, x, y: 0, page: i + '.html'
    })));
    const entry = {...set, point_format: 'governed-text-v1', sha256: createHash('sha256').update(body).digest('hex'),
      coverage: {total: 4, eligible: 4, embedded: 4, shown: 4}};
    const index = {format_version: 1, default_set: entry.id, sets: [entry]};
    t.mock.method(globalThis, 'fetch', async url =>
      new Response(url.pathname.endsWith('index.json') ? JSON.stringify(index) : body));
    const ready = status(detail => detail.count === 4);
    mountViewer(host);
    await ready;
    const canvas = locate(node => 'data-map-canvas' in node.attrs);
    const selected = locate(node => 'data-map-selected' in node.attrs);
    const results = locate(node => 'data-map-results' in node.attrs);
    canvas.clientWidth = width;
    canvas.clientHeight = 200;
    canvas.getBoundingClientRect = () => ({left: 0, top: 0});
    const marks = new Set();
    canvas.getContext = () => ({
      setTransform() { marks.clear(); }, beginPath() {}, arc() {}, fill() {},
      strokeRect(x, y, w, h) { marks.add([x + w / 2, y + h / 2].join(',')); }
    });
    win.dispatchEvent(new Event('resize'));
    const click = x => canvas.dispatchEvent(Object.assign(new Event('click'), {clientX: x, clientY: 100}));
    click(width - 18);
    assert.deepEqual([...marks], [`${width - 18},100`]);
    assert.equal(selected.children[0].dataset.mapPoint, 'D');
    click(18);
    assert.deepEqual(selected.children.map(item => item.dataset.mapPoint), ['A', 'B', 'C']);
    assert.deepEqual(selected.querySelectorAll('a').map(a => a.href), [0, 1, 2].map(i => new URL(i + '.html', root).href));
    const nearby = 18 + (width - 36) * 0.01;
    assert.deepEqual([...marks], ['18,100', `${nearby},100`]);
    const row = results.children[2];
    row.children[0].focus();
    row.dispatchEvent(new Event('focusin'));
    assert.deepEqual([...marks], [`${nearby},100`]);
    doc.activeElement = null;
    row.dispatchEvent(new Event('focusout'));
    assert.equal(marks.size, 2);
    click(width / 2);
    assert.equal(marks.size, 0);
    assert.equal(selected.children.length, 0);
  });
}
