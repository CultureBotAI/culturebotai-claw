// CLAW's browser reader for previously computed projections. Each host owns its catalogue.
const pageSize = 20;
const plotInset = 18;
const checksumPattern = /^[a-f0-9]{64}$/;
const textValue = value => typeof value === 'string' && value.trim() !== '';
const setKey = value => typeof value === 'string' && /^[a-z][a-z0-9_-]{0,79}$/.test(value);

function check(condition, message) {
  if (!condition) throw new Error(message);
}

function localPath(path, base) {
  check(textValue(path) && path === path.trim() && !/^[a-z][a-z0-9+.-]*:|^\/|[\\\u0000-\u001f\u007f]|%(?:2f|5c)/i.test(path),
    'The map contains an invalid local path.');
  const url = new URL(path, base);
  check(['https:', 'http:'].includes(url.protocol) && url.origin === base.origin, 'Map paths must stay on this site.');
  return url;
}

export function sitePath(path, base, root) {
  const url = localPath(path, base);
  check(url.pathname.startsWith(root.pathname), 'A map path points outside this catalogue.');
  return url;
}

export function readIndex(index) {
  check(index?.format_version === 1 && Array.isArray(index.sets) && index.sets.length > 0,
    'The map index has an unsupported format or no sets.');
  const ids = new Set();
  for (const set of index.sets) {
    check(setKey(set?.id) && !ids.has(set.id) && textValue(set.label) &&
      setKey(set.modality) && textValue(set.entity_type) &&
      (set.representation === undefined || setKey(set.representation)) &&
      ['ready', 'blocked', 'planned'].includes(set.status), 'Invalid or duplicate map set.');
    ids.add(set.id);
    if (set.status === 'ready') {
      check(textValue(set.path) && checksumPattern.test(set.sha256), 'A map asset lacks its path or SHA-256.');
      if (set.records !== undefined) {
        check(set.records && textValue(set.records.path) && checksumPattern.test(set.records.sha256),
          'Record metadata lacks its path or SHA-256.');
      }
    } else {
      check(textValue(set.reason), 'An unavailable map set must give a reason.');
    }
  }
  check(ids.has(index.default_set), 'The default map set is missing.');
  if (index.sets.some(set => set.status === 'ready')) {
    check(index.sets.find(set => set.id === index.default_set).status === 'ready',
      'The default map set must be ready when a ready set exists.');
  }
  return index;
}

export async function readJSON(url, sha256, signal) {
  const response = await fetch(url, {signal, redirect: 'error', credentials: 'same-origin'});
  check(response.ok, 'Could not load ' + url.pathname + ' (HTTP ' + response.status + ').');
  const bytes = await response.arrayBuffer();
  if (sha256 !== null) {
    check(checksumPattern.test(sha256), 'Missing or invalid SHA-256 for ' + url.pathname + '.');
    check(globalThis.crypto?.subtle, 'This map needs HTTPS or localhost to verify its files.');
    const digest = await crypto.subtle.digest('SHA-256', bytes);
    const actual = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
    check(actual === sha256, 'Checksum mismatch for ' + url.pathname + '.');
  }
  return JSON.parse(new TextDecoder().decode(bytes));
}

export function readSet(set, asset, records, root) {
  const governed = set.point_format === 'governed-text-v1';
  check(governed || set.point_format === undefined, 'Unsupported point format.');
  if (!governed) {
    check(asset?.format_version === 1 && asset.set_id === set.id &&
      asset.entity_type === set.entity_type && asset.modality === set.modality &&
      asset.representation === set.representation,
      'The projection does not match its map set.');
  }
  const source = governed ? asset : asset.points;
  const coverage = governed ? set.coverage : asset.coverage;
  check(Array.isArray(source) && coverage && Number.isSafeInteger(coverage.total) &&
    Number.isSafeInteger(coverage.eligible) && Number.isSafeInteger(coverage.embedded) &&
    coverage.shown === source.length && source.length <= coverage.embedded &&
    coverage.embedded <= coverage.eligible && coverage.eligible <= coverage.total,
    'The projection and its coverage counts disagree.');
  if (set.coverage) {
    for (const key of ['total', 'eligible', 'embedded', 'shown']) {
      check(coverage[key] === set.coverage[key], 'Index and projection coverage differ.');
    }
  }
  const metadata = new Map();
  if (set.records !== undefined || records !== null) {
    check(!governed && Array.isArray(records), 'Invalid record metadata.');
    for (const record of records) {
      check(textValue(record?.id) && !metadata.has(record.id) && textValue(record.label),
        'Invalid or duplicate record metadata.');
      metadata.set(record.id, record);
    }
  }
  const ids = new Set();
  const bounds = {xmin: Infinity, xmax: -Infinity, ymin: Infinity, ymax: -Infinity};
  const points = source.map(row => {
    if (!governed) check(Array.isArray(row) && row.length === 3, 'Invalid point row.');
    const [id, x, y] = governed ? [row?.identifier, row?.x, row?.y] : row;
    check(textValue(id) && !ids.has(id) && Number.isFinite(x) && Number.isFinite(y),
      'Invalid or duplicate plotted point.');
    ids.add(id);
    const record = governed ? row : metadata.get(id);
    if (governed || records !== null) check(textValue(record?.label) && textValue(record?.page),
      'Record metadata is incomplete for ' + id + '.');
    const label = record?.label || id;
    const href = record ? sitePath(record.page, root, root).href : null;
    bounds.xmin = Math.min(bounds.xmin, x);
    bounds.xmax = Math.max(bounds.xmax, x);
    bounds.ymin = Math.min(bounds.ymin, y);
    bounds.ymax = Math.max(bounds.ymax, y);
    return {id, x, y, label, href, search: (id + ' ' + label).toLowerCase()};
  });
  return {points, bounds, coverage, governed, encoder: governed ? set.encoder : asset.encoder,
    projection: governed ? set.projection : asset.projection};
}

function element(tag, text, attrs = {}) {
  const node = document.createElement(tag);
  if (text !== null) node.textContent = text;
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

function recordLink(point) {
  const text = point.label === point.id ? point.id : point.label + ' (' + point.id + ')';
  return point.href ? element('a', text, {href: point.href}) : element('span', text);
}

function makeUI(host) {
  const controls = element('div', null, {class: 'claw-map-controls'});
  const selectLabel = element('label', 'Map set');
  selectLabel.hidden = true;
  const select = element('select', null);
  selectLabel.append(select);
  const queryLabel = element('label', 'Search map records');
  const query = element('input', null, {type: 'search', autocomplete: 'off'});
  queryLabel.append(query);
  const reset = element('button', 'Reset search', {type: 'button'});
  controls.append(selectLabel, queryLabel, reset);
  const coverage = element('p', null, {'data-map-coverage': ''});
  const status = element('p', null, {role: 'status', 'data-map-status': ''});
  const retry = element('button', 'Retry', {type: 'button'});
  retry.hidden = true;
  const canvas = element('canvas', 'Use the matching records below to explore this map.',
    {'data-map-canvas': '', role: 'img', 'aria-label': 'Projection of records in the selected map set'});
  const selected = element('div', null, {'data-map-selected': '', 'aria-live': 'polite'});
  const list = element('ul', null, {'data-map-results': '', 'aria-label': 'Matching map records'});
  const nav = element('nav', null, {'aria-label': 'Map result pages'});
  const previous = element('button', 'Previous', {type: 'button'});
  const next = element('button', 'Next', {type: 'button'});
  nav.append(previous, next);
  const provenance = element('p', null, {'data-map-provenance': ''});
  host.replaceChildren(controls, coverage, status, retry, canvas, selected, list, nav, provenance);
  return {selectLabel, select, query, reset, coverage, status, retry, canvas, selected, list, nav,
    previous, next, provenance};
}

function shortName(profile) {
  if (typeof profile === 'string') return profile;
  return profile?.model || profile?.name || '';
}

export function fitMap(bounds, width, height, yDown) {
  const {xmin, xmax, ymin, ymax} = bounds;
  // Halve only when the distance between two finite extrema would overflow.
  const divisor = Number.isFinite(xmax - xmin) && Number.isFinite(ymax - ymin) ? 1 : 2;
  const delta = (end, start) => end / divisor - start / divisor;
  const spanX = delta(xmax, xmin), spanY = delta(ymax, ymin);
  const longest = Math.max(spanX, spanY);
  if (!(longest > 0)) return () => [width / 2, height / 2];
  // A common world unit preserves angles even when a viewport is very narrow.
  const unitsX = spanX / longest, unitsY = spanY / longest;
  const inset = Math.min(plotInset, width / 4, height / 4);
  const scale = Math.min(unitsX ? (width - 2 * inset) / unitsX : Infinity,
    unitsY ? (height - 2 * inset) / unitsY : Infinity);
  const left = (width - unitsX * scale) / 2, top = (height - unitsY * scale) / 2;
  return point => [left + delta(point.x, xmin) / longest * scale,
    top + (yDown ? delta(point.y, ymin) : delta(ymax, point.y)) / longest * scale];
}

export function mountViewer(host) {
  const ui = makeUI(host);
  const pageURL = new URL(window.location.href);
  let root, indexURL, index, dataset, request, retryLoad, activeSet;
  const forcedColors = window.matchMedia?.('(forced-colors: active)');
  let matches = [], hits = [], page = 0;
  ui.query.value = pageURL.searchParams.get('q') || '';

  function sendStatus(message, count) {
    host.dispatchEvent(new CustomEvent('claw-map-status', {bubbles: true,
      detail: {query: ui.query.value, count, text: message}}));
  }

  function announce(message, count = null) {
    ui.status.textContent = message;
    sendStatus(message, count);
  }

  function remember(push = false) {
    const url = new URL(window.location.href);
    if (ui.query.value) url.searchParams.set('q', ui.query.value);
    else url.searchParams.delete('q');
    if (index && ui.select.value !== index.default_set) url.searchParams.set('set', ui.select.value);
    else if (index) url.searchParams.delete('set');
    if (url.href === window.location.href) return;
    if (push) history.pushState(history.state, '', url);
    else history.replaceState(history.state, '', url);
  }

  function clear() {
    dataset = null;
    matches = [];
    hits = [];
    page = 0;
    ui.canvas.hidden = true;
    ui.nav.hidden = true;
    ui.retry.hidden = true;
    for (const node of [ui.coverage, ui.selected, ui.list, ui.provenance]) node.replaceChildren();
  }

  function draw() {
    hits = [];
    if (!dataset || ui.canvas.hidden) return;
    const c = ui.canvas;
    const w = c.clientWidth, h = c.clientHeight;
    if (!w || !h) return;
    const dpr = window.devicePixelRatio || 1;
    c.width = Math.round(w * dpr);
    c.height = Math.round(h * dpr);
    const ctx = c.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(c.width / w, 0, 0, c.height / h, 0, 0);
    const position = fitMap(dataset.bounds, w, h, dataset.governed);
    const matching = new Set(matches);
    // CSS system colors resolve to the user's palette on the canvas element.
    const palette = getComputedStyle(forcedColors?.matches ? c : host);
    const active = forcedColors?.matches ? palette.color : palette.getPropertyValue('--claw-map-point').trim() || '#106879';
    const muted = forcedColors?.matches ? palette.borderTopColor : palette.getPropertyValue('--claw-map-muted-point').trim() || '#b7c6cc';
    function dot(point, hit) {
      const [x, y] = position(point);
      ctx.beginPath();
      ctx.arc(x, y, hit ? 3 : 1.5, 0, 2 * Math.PI);
      ctx.fill();
      if (hit) hits.push({x, y, point});
    }
    ctx.fillStyle = muted;
    if (matches.length < dataset.points.length) {
      for (const point of dataset.points) if (!matching.has(point)) dot(point, false);
    }
    ctx.fillStyle = active;
    for (const point of matches) dot(point, true);
  }

  function showPage() {
    const start = page * pageSize;
    ui.list.replaceChildren();
    for (const point of matches.slice(start, start + pageSize)) {
      const item = element('li', null);
      item.append(recordLink(point));
      ui.list.append(item);
    }
    const focused = document.activeElement;
    ui.previous.disabled = page === 0;
    ui.next.disabled = start + pageSize >= matches.length;
    ui.nav.hidden = matches.length <= pageSize;
    if (!ui.nav.hidden) {
      if (focused === ui.next && ui.next.disabled) ui.previous.focus();
      if (focused === ui.previous && ui.previous.disabled) ui.next.focus();
    }
    const range = matches.length > pageSize
      ? ' Showing ' + (start + 1).toLocaleString() + '–' + Math.min(start + pageSize, matches.length).toLocaleString() + '.'
      : '';
    announce(matches.length.toLocaleString() + ' matching records.' + range, matches.length);
  }

  function filter() {
    if (!dataset) {
      sendStatus(ui.status.textContent, null);
      return;
    }
    const query = ui.query.value.toLowerCase().trim();
    matches = dataset.points.filter(point => point.search.includes(query));
    page = 0;
    ui.selected.replaceChildren();
    showPage();
    draw();
  }

  function failure(error) {
    clear();
    announce('Map unavailable. ' + error.message);
    ui.retry.hidden = false;
  }

  async function loadSet() {
    request?.abort();
    const controller = new AbortController();
    request = controller;
    const set = index.sets.find(item => item.id === ui.select.value);
    activeSet = set.id;
    clear();
    retryLoad = loadSet;
    if (set.status !== 'ready') {
      announce(set.label + ' is ' + set.status + '.' + (set.reason ? ' ' + set.reason : ''));
      return;
    }
    announce('Loading ' + set.label + '…');
    try {
      const assetURL = sitePath(set.path, indexURL, root);
      const recordsURL = set.records ? sitePath(set.records.path, indexURL, root) : null;
      const provenance = set.provenance ? sitePath(set.provenance.path, indexURL, root) : assetURL;
      const [asset, records] = await Promise.all([
        readJSON(assetURL, set.sha256, controller.signal),
        recordsURL ? readJSON(recordsURL, set.records.sha256, controller.signal) : null,
      ]);
      if (request !== controller) return;
      dataset = readSet(set, asset, records, root);
      const {coverage, projection, encoder} = dataset;
      const c = number => number.toLocaleString();
      ui.coverage.textContent = c(coverage.shown) + ' of ' + c(coverage.total) + ' shown · ' +
        c(coverage.eligible) + ' eligible · ' + c(coverage.embedded) + ' embedded.';
      const fields = [set.label, set.entity_type, set.modality, set.representation, shortName(encoder),
        projection?.implementation || projection?.method].filter(Boolean);
      const metric = textValue(projection?.distance) ? ' Projection input metric is ' + projection.distance + '.' : '';
      ui.provenance.append(document.createTextNode(fields.join(' · ') + '.' + metric +
        ' Distances in this two-dimensional map approximate relationships in the source data. '));
      const linkLabel = textValue(set.provenance?.label) ? set.provenance.label : 'Projection data';
      ui.provenance.append(element('a', linkLabel, {href: provenance.href}));
      ui.canvas.hidden = false;
      filter();
    } catch (error) {
      if (request === controller) {
        controller.abort();
        failure(error);
      }
    }
  }

  async function loadIndex() {
    clear();
    retryLoad = loadIndex;
    announce('Loading map catalogue…');
    try {
      root = localPath(host.dataset.recordRoot || './', pageURL);
      check(root.pathname.endsWith('/') && !root.search && !root.hash, 'Invalid record root.');
      indexURL = sitePath(host.dataset.index, pageURL, root);
      index = readIndex(await readJSON(indexURL, null));
      ui.select.replaceChildren();
      for (const item of index.sets) ui.select.append(element('option', item.label, {value: item.id}));
      ui.selectLabel.hidden = index.sets.length === 1;
      restore();
    } catch (error) {
      failure(error);
    }
  }

  function restore() {
    if (!index) return;
    const params = new URL(window.location.href).searchParams;
    const id = params.get('set');
    const nextSet = index.sets.some(item => item.id === id) ? id : index.default_set;
    const query = params.get('q') || '';
    if (nextSet === activeSet) {
      if (ui.query.value !== query) {
        ui.query.value = query;
        filter();
      }
      return;
    }
    ui.select.value = nextSet;
    ui.query.value = query;
    loadSet();
  }

  ui.canvas.addEventListener('click', event => {
    const box = ui.canvas.getBoundingClientRect();
    const x = event.clientX - box.left - ui.canvas.clientLeft, y = event.clientY - box.top - ui.canvas.clientTop;
    let best = 12 * 12;
    let selected = [];
    for (const hit of hits) {
      const distance = (hit.x - x) ** 2 + (hit.y - y) ** 2;
      if (distance < best) { best = distance; selected = [hit.point]; }
      else if (distance === best) selected.push(hit.point);
    }
    ui.selected.replaceChildren();
    for (const point of selected) {
      const item = element('p', null);
      item.append(recordLink(point));
      ui.selected.append(item);
    }
  });
  ui.query.addEventListener('input', () => { remember(); filter(); });
  ui.reset.addEventListener('click', () => {
    ui.query.value = '';
    remember();
    filter();
    ui.query.focus();
  });
  host.addEventListener('claw-map-query', event => {
    if (typeof event.detail?.query !== 'string') return;
    ui.query.value = event.detail.query;
    remember();
    filter();
  });
  ui.select.addEventListener('change', () => { remember(true); loadSet(); });
  ui.previous.addEventListener('click', () => { if (page > 0) { page--; showPage(); } });
  ui.next.addEventListener('click', () => { if ((page + 1) * pageSize < matches.length) { page++; showPage(); } });
  ui.retry.addEventListener('click', () => retryLoad());
  window.addEventListener('popstate', restore);
  forcedColors?.addEventListener('change', draw);
  if (typeof ResizeObserver !== 'undefined') new ResizeObserver(draw).observe(ui.canvas);
  else window.addEventListener('resize', draw);
  loadIndex();
}

if (typeof document !== 'undefined') {
  for (const host of document.querySelectorAll('[data-claw-map]')) mountViewer(host);
}
