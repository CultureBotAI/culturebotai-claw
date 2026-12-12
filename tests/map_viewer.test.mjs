import assert from 'node:assert/strict';
import {createHash, webcrypto} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import {test} from 'node:test';

// The deployed .js file is a browser ES module. Import it with identical semantics on Node 18+.
const location = new URL('../src/kg_microbe_embeddings/viewer/viewer.js', import.meta.url);
const source = await readFile(location);
const {mountViewer, readIndex, readSet, readJSON, sitePath} = await import('data:text/javascript;base64,' + source.toString('base64'));
const root = new URL('https://example.org/Mech/pages/');
const indexURL = new URL('text-map/index.json', root);
const coverage = {total: 4, eligible: 3, embedded: 3, shown: 2};
const points = [['R:2', 0.25, -4], ['R:1', 0.25, -4]];
const set = {id: 'text', label: 'Record text', status: 'ready', modality: 'text', entity_type: 'record',
  path: 'sets/text.json', sha256: 'e'.repeat(64), coverage};
const payload = {format_version: 1, set_id: 'text', modality: 'text', entity_type: 'record', coverage, points};
const records = [{id: 'R:1', label: 'First', page: 'record.html?id=1'},
  {id: 'R:2', label: 'Second', page: 'catalogue/R2.html'}];

test('two independent sets and a blocked entry obey the v1 index contract', () => {
  const index = {format_version: 1, default_set: 'text', sets: [
    set, {...set, id: 'second', label: 'Second set'},
    {id: 'later', label: 'Future set', status: 'planned', reason: 'No curated cohort yet.'}]};
  assert.equal(readIndex(index), index);
  assert.throws(() => readIndex({...index, sets: [set, set]}), /duplicate/i);
  assert.throws(() => readIndex({...index, default_set: 'unknown'}), /default/);
  assert.throws(() => readIndex({...index, sets: [{...set, sha256: 'not a hash'}]}), /SHA-256/);
  assert.throws(() => readIndex({...index, sets: [{...set, records: {path: 'labels.json', sha256: null}}]}), /SHA-256/);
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

test('integrity checks use actual bytes for both map and metadata assets', async t => {
  const bytes = ' {"payload": true}\n';
  const digest = createHash('sha256').update(bytes).digest('hex');
  if (!globalThis.crypto?.subtle) Object.defineProperty(globalThis, 'crypto', {value: webcrypto, configurable: true});
  t.mock.method(globalThis, 'fetch', async () => new Response(bytes));
  assert.deepEqual(await readJSON(indexURL, digest), {payload: true});
  await assert.rejects(readJSON(indexURL, '0'.repeat(64)), /Checksum mismatch/);
  await assert.rejects(readJSON(indexURL, 'wrong'), /SHA-256/);
});

test('mounted reader fetches only the chosen set and rejects stale or corrupt results', async t => {
  // This DOM models controls, URLs and text. The pilot exercises actual canvas, CSS and focus in Chrome.
  class Node extends EventTarget {
    constructor(tag) { super(); this.tag = tag; this.children = []; this.attrs = {}; this.clientWidth = 0; }
    setAttribute(key, value) { this.attrs[key] = value; }
    append(...children) { this.children.push(...children); }
    replaceChildren(...children) { this.children = children; this.textContent = ''; }
    walk() { return [this, ...this.children.flatMap(child => child.walk())]; }
    focus() { doc.activeElement = this; }
  }
  const host = new Node('section');
  host.dataset = {index: 'index.json', recordRoot: '../'};
  const doc = {createElement: tag => new Node(tag), createTextNode: text => {
    const node = new Node('text'); node.textContent = text; return node;
  }};
  const win = new EventTarget();
  win.location = new URL('https://example.org/Mech/pages/text-map/?other=keep');
  const globals = {document: doc, window: win, history: {
    state: null, replaceState(_state, _title, url) { win.location = new URL(url); }
  }, CustomEvent: class extends Event {
    constructor(name, args) { super(name, args); this.detail = args.detail; }
  }};
  for (const [name, value] of Object.entries(globals)) {
    const previous = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, {value, configurable: true});
    t.after(() => previous ? Object.defineProperty(globalThis, name, previous) : delete globalThis[name]);
  }
  const many = Array.from({length: 24}, (_, i) => ['ID:' + i, i, i]);
  const counts = {shown: 24, eligible: 24, embedded: 24, total: 24};
  const first = {...payload, set_id: 'first', points: many, coverage: counts};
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
  files.set('index.json', JSON.stringify({format_version: 1, default_set: 'first', sets: entries}));
  let releaseSecond;
  let secondStarted;
  const secondRequested = new Promise(resolve => { secondStarted = resolve; });
  t.mock.method(globalThis, 'fetch', async url => {
    const filename = new URL(url).pathname.split('/').at(-1);
    calls.push(filename);
    if (filename === 'second.json' && !releaseSecond) {
      await new Promise(resolve => { releaseSecond = resolve; secondStarted(); });
    }
    return new Response(files.get(filename), {status: 200});
  });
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
  const done = status(detail => detail.count === 24);
  mountViewer(host);
  await done;
  assert.deepEqual(calls, ['index.json', 'first.json']);
  const locate = predicate => host.walk().find(predicate);
  const select = locate(node => node.tag === 'select');
  const resultList = locate(node => 'data-map-results' in node.attrs);
  const next = locate(node => node.textContent === 'Next');
  assert.equal(resultList.children.length, 20);
  next.dispatchEvent(new Event('click'));
  assert.equal(resultList.children.length, 4);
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
  assert.equal(resultList.children.length, 0);
  const firstAgain = status(detail => detail.count === 24);
  select.value = 'first';
  select.dispatchEvent(new Event('change'));
  await firstAgain;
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
});
