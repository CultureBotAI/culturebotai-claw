// CLAW's browser reader for previously computed projections. Each host owns its catalogue.
const pageSize = 20;
const plotInset = 18;
const categoryPalette = ['#0f766e', '#2563eb', '#d97706', '#9333ea', '#dc2626',
  '#059669', '#4f46e5', '#db2777', '#0284c7', '#65a30d'];
const overflowColor = '#64748b';
const checksumPattern = /^[a-f0-9]{64}$/;
const checksum = value => typeof value === 'string' && checksumPattern.test(value);
const textValue = value => typeof value === 'string' && value.trim() !== '';
const setKey = value => typeof value === 'string' && /^[a-z][a-z0-9_-]{0,79}$/.test(value);
const plainHistoryState = value => value !== null && typeof value === 'object' &&
  Object.getPrototypeOf(value) === Object.prototype;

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
    savedProfiles(set);
    check(set.preserve_set_param !== true || index.sets.length === 1, 'Only a single-set entry can preserve the host set parameter.');
    check(set.preserve_mode_param !== true || index.sets.length === 1, 'Only a single-set entry can preserve the host mode parameter.');
    if (set.status === 'ready') {
      check(textValue(set.path) && checksum(set.sha256), 'A map asset lacks its path or SHA-256.');
      if (set.records !== undefined) {
        check(set.records && textValue(set.records.path) && checksum(set.records.sha256),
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
    check(checksum(sha256), 'Missing or invalid SHA-256 for ' + url.pathname + '.');
    check(globalThis.crypto?.subtle, 'This map needs HTTPS or localhost to verify its files.');
    const digest = await crypto.subtle.digest('SHA-256', bytes);
    const actual = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
    check(actual === sha256, 'Checksum mismatch for ' + url.pathname + '.');
  }
  return JSON.parse(new TextDecoder().decode(bytes));
}

function savedCoverage(coverage, size, derived) {
  check(coverage && Number.isSafeInteger(coverage.shown) && coverage.shown === size,
    'Saved coordinate coverage differs from the plotted population.');
  let lower = size;
  for (const key of derived ? ['total'] : ['embedded', 'eligible', 'total']) {
    const count = coverage[key];
    if (count === null) {
      check(textValue(coverage.reasons?.[key]), 'Unknown ' + key + ' coverage needs a reason.');
    } else {
      check(Number.isSafeInteger(count) && count >= lower, 'Invalid saved coordinate coverage for ' + key + '.');
      lower = count;
    }
  }
  if (derived) check(coverage.embedded === undefined && coverage.eligible === undefined,
    'A derived layer counts plotted entities and its catalogue population.');
  return coverage;
}

function validateFilters(filters) {
  check(Array.isArray(filters), 'Map filters must be a list.');
  const keys = new Set(['q', 'set', 'mode', 'color']);
  for (const spec of filters) {
    check(setKey(spec?.key) && !keys.has(spec.key) && textValue(spec.label) &&
      (spec.kind === 'unavailable' ? spec.field === undefined && spec.values === undefined :
        setKey(spec.field) && ['text', 'terms', 'boolean'].includes(spec.kind)), 'Invalid or duplicate map filter.');
    check(spec.all_label === undefined || textValue(spec.all_label), 'Invalid map filter caption.');
    if (spec.values !== undefined) {
      check(Array.isArray(spec.values) && spec.values.length && spec.values.every(textValue) &&
        new Set(spec.values).size === spec.values.length &&
        (spec.kind !== 'boolean' || spec.values.every(value => ['yes', 'no'].includes(value))),
        'Invalid choices for filter ' + spec.key + '.');
    }
    if (spec.value_labels !== undefined) {
      check(plainHistoryState(spec.value_labels) && Object.entries(spec.value_labels).every(
        ([value, label]) => spec.values?.includes(value) && textValue(label)), 'Invalid map filter value captions.');
    }
    keys.add(spec.key);
  }
}

function savedProfiles(set) {
  const profiles = new Map();
  const legacy = set.filters !== undefined || set.search_order !== undefined;
  if (!legacy && set.view_profiles === undefined && set.reset_to_default_view === undefined &&
      set.preserve_set_param === undefined && set.preserve_mode_param === undefined &&
      set.preserve_cold_url === undefined && set.history_mode === undefined) return profiles;
  check(set.status === 'ready' && set.point_format === 'saved-coordinates-v1', 'Map profiles require ready saved coordinates.');
  check(set.reset_to_default_view === undefined || typeof set.reset_to_default_view === 'boolean',
    'Invalid map reset preference.');
  for (const key of ['preserve_set_param', 'preserve_mode_param', 'preserve_cold_url']) {
    check(set[key] === undefined || typeof set[key] === 'boolean', 'Invalid map entry URL preference.');
  }
  check(set.history_mode === undefined || set.history_mode === 'replace', 'Invalid map history preference.');
  if (legacy) {
    check(set.view_profiles === undefined && Array.isArray(set.filters) && set.filters.length,
      'Use one saved view filter profile or explicit view profiles.');
    check(set.search_order === undefined || set.search_order === 'label-id-terms', 'Invalid search order for the map filter profile.');
    validateFilters(set.filters);
  }
  if (set.view_profiles === undefined) return profiles;
  check(plainHistoryState(set.view_profiles) && Object.keys(set.view_profiles).length, 'Invalid map view profiles.');
  const known = new Map();
  for (const [id, profile] of Object.entries(set.view_profiles)) {
    check(setKey(id) && plainHistoryState(profile), 'Invalid map view profile.');
    const filters = profile.filters === undefined ? [] : profile.filters;
    validateFilters(filters);
    validateColors(profile.colors);
    for (const filter of filters) known.set(filter.key, filter.label);
    const fields = profile.search_fields;
    check(fields === undefined || (Array.isArray(fields) && new Set(fields).size === fields.length &&
      fields.every(field => typeof field === 'string' && (['id', 'label', 'members', 'link_labels', 'search_terms'].includes(field) ||
        (field.startsWith('metadata.') && setKey(field.slice(9)))))), 'Invalid map search fields.');
    profiles.set(id, {filters: [...filters], searchFields: fields});
  }
  for (const profile of profiles.values()) {
    for (const [key, label] of known) if (!profile.filters.some(filter => filter.key === key))
      profile.filters.push({key, label, kind: 'unavailable'});
  }
  return profiles;
}

function valuesFor(metadata, spec) {
  if (spec.kind === 'unavailable') return [];
  const value = metadata && Object.hasOwn(metadata, spec.field) ? metadata[spec.field] : null;
  if (value == null) return [];
  if (spec.kind === 'boolean' && typeof value === 'boolean') return [value ? 'yes' : 'no'];
  if (spec.kind === 'text' && textValue(value)) return [value];
  if (spec.kind === 'terms' && Array.isArray(value) && value.every(textValue)) return [...new Set(value)];
  throw new Error('Invalid record metadata for filter ' + spec.key + '.');
}

function savedSearch(row, links, terms, profile) {
  if (profile.searchFields !== undefined) {
    return profile.searchFields.map(field => {
      let value;
      if (field === 'link_labels') value = links.map(link => link.label);
      else if (field === 'search_terms') value = terms;
      else if (field.startsWith('metadata.')) {
        const key = field.slice(9);
        value = row.metadata && Object.hasOwn(row.metadata, key) ? row.metadata[key] : null;
      } else value = row[field];
      if (value == null) return '';
      if (typeof value === 'string') return value;
      check(Array.isArray(value) && value.every(item => typeof item === 'string'), 'Invalid saved search field ' + field + '.');
      return value.join(' ');
    }).join(' ').toLowerCase();
  }
  const identity = profile.labelFirst ? [row.label, row.id] : [row.id, row.label];
  return [...identity, ...terms, ...links.map(link => link.label)].join(' ').toLowerCase();
}

function savedPoints(rows, root, frame, profile) {
  const {filters} = profile;
  check(Array.isArray(rows), 'Saved coordinates require a point array.');
  const ids = new Set();
  return rows.map(row => {
    check(textValue(row?.id) && !ids.has(row.id) && textValue(row.label) &&
      Number.isFinite(row.x) && Number.isFinite(row.y) &&
      row.x >= frame.xmin && row.x <= frame.xmax && row.y >= frame.ymin && row.y <= frame.ymax,
      'Invalid, duplicate or out-of-frame saved point.');
    ids.add(row.id);
    const href = sitePath(row.page, root, root).href;
    check(row.links === undefined || (Array.isArray(row.links) && row.links.length > 0),
      'Invalid record destinations for ' + row.id + '.');
    const links = (row.links || []).map(link => {
      check(textValue(link?.label), 'A record destination needs a label.');
      return {label: link.label, href: sitePath(link.page, root, root).href};
    });
    if (links.length) {
      const urls = new Set(links.map(link => link.href));
      check(urls.size === links.length && urls.has(href),
        'Record destinations must be distinct and include the primary page.');
    }
    const searchTerms = row.search_terms === undefined ? [] : row.search_terms;
    check(Array.isArray(searchTerms) && searchTerms.every(textValue), 'Invalid point search terms.');
    check((!filters.length && profile.searchFields === undefined) || row.metadata == null || plainHistoryState(row.metadata),
      'Invalid saved point metadata.');
    const fields = filters.length ? new Map(filters.map(spec => {
      const values = valuesFor(row.metadata, spec);
      return [spec.key, spec.values ? values.filter(value => spec.values.includes(value)) : values];
    })) : null;
    return {id: row.id, label: row.label, x: row.x, y: row.y, href, links, fields,
      search: savedSearch(row, links, searchTerms, profile)};
  });
}

// Compare the decimal values on a common integer scale. Clearing the denominator
// keeps the half-unit rounding boundary exact even if the sum would overflow.
function agreesWithMemberMean(position, members, decimals) {
  const terms = [position, ...members].map(value => {
    const [mantissa, exponent = '0'] = String(value).split('e');
    const [whole, fraction = ''] = mantissa.split('.');
    return {coefficient: BigInt(whole + fraction), places: fraction.length - Number(exponent)};
  });
  const places = terms.reduce((maximum, term) => Math.max(maximum, term.places), decimals);
  const scaled = terms.map(term => term.coefficient * 10n ** BigInt(places - term.places));
  const count = BigInt(members.length);
  let difference = scaled[0] * count;
  for (let i = 1; i < scaled.length; i++) difference -= scaled[i];
  const tolerance = count * 10n ** BigInt(places - decimals);
  return 2n * difference <= tolerance && -2n * difference <= tolerance;
}

function validateColors(specs) {
  if (specs === undefined) return;
  check(Array.isArray(specs) && specs.length > 0, 'Color modes must be a nonempty list.');
  const keys = new Set();
  for (const spec of specs) {
    check(setKey(spec?.key) && !keys.has(spec.key) && textValue(spec.label) && textValue(spec.missing) &&
      Array.isArray(spec.fields) && spec.fields.length && spec.fields.every(setKey) &&
      new Set(spec.fields).size === spec.fields.length, 'Invalid or repeated color mode.');
    const bool = spec.boolean_labels;
    check(bool === undefined || (bool && typeof bool === 'object' && !Array.isArray(bool) &&
      textValue(bool.true) && textValue(bool.false) && bool.true !== bool.false), 'Invalid boolean color labels.');
    keys.add(spec.key);
  }
}

function setUsesColor(set) {
  return Object.values(set?.view_profiles || {}).some(profile => profile.colors !== undefined);
}

function readColorModes(rows, specs) {
  if (specs === undefined) return null;
  const modes = new Map();
  for (const spec of specs) {
    const bool = spec.boolean_labels;
    const groups = new Map(), counts = new Map();
    for (const row of rows) {
      const metadata = row.metadata;
      check(metadata == null || (typeof metadata === 'object' && !Array.isArray(metadata)),
        'Invalid saved color metadata.');
      let group = spec.missing;
      for (const field of spec.fields) {
        const value = metadata && Object.hasOwn(metadata, field) ? metadata[field] : null;
        if (value == null || (typeof value === 'string' && value.trim() === '')) continue;
        check(bool ? typeof value === 'boolean' : textValue(value), 'Invalid color field ' + field + '.');
        group = bool ? bool[String(value)] : value.trim();
        break;
      }
      groups.set(row.id, group);
      counts.set(group, (counts.get(group) || 0) + 1);
    }
    // Map insertion order breaks frequency ties the same way as the original point order.
    const ranked = [...counts.entries()].sort((a, b) => b[1] - a[1]);
    const legend = new Map(ranked.slice(0, categoryPalette.length).map(([group, count], index) =>
      [group, {count, color: categoryPalette[index]}]));
    const overflowCount = rows.length - [...legend.values()].reduce((sum, entry) => sum + entry.count, 0);
    modes.set(spec.key, {label: spec.label, groups, legend, overflowCount});
  }
  return modes;
}

function readSavedCoordinates(set, asset, records, root) {
  check(records === null && set.records === undefined && asset?.format_version === 1 &&
    asset.set_id === set.id && asset.entity_type === set.entity_type && asset.modality === set.modality &&
    asset.representation === set.representation, 'The saved coordinates do not match their set.');
  check(textValue(asset.source?.revision) && checksum(asset.source.sha256),
    'Saved coordinates need a source release and SHA-256.');
  if (asset.encoder !== undefined) {
    const encoder = asset.encoder;
    check(textValue(encoder) || (encoder && typeof encoder === 'object' && !Array.isArray(encoder) &&
      ['name', 'model'].every(k => encoder[k] === undefined || textValue(encoder[k])) && textValue(shortName(encoder))),
      'Invalid saved encoder.');
  }
  if (asset.projection !== undefined) {
    const projection = asset.projection;
    check(projection && typeof projection === 'object' && !Array.isArray(projection) &&
      textValue(projection.implementation || projection.method) &&
      ['implementation', 'method', 'distance'].every(k => projection[k] === undefined || textValue(projection[k])),
      'Invalid saved projection.');
  }
  const frame = asset.frame;
  check(frame && ['xmin', 'xmax', 'ymin', 'ymax'].every(key => Number.isFinite(frame[key])) &&
    frame.xmin < frame.xmax && frame.ymin < frame.ymax && ['up', 'down'].includes(frame.y_direction),
    'Invalid saved coordinate frame.');
  const profiles = savedProfiles(set);
  const legacy = {filters: set.filters || [], labelFirst: set.search_order === 'label-id-terms'};
  check(!legacy.filters.length || !asset.layers?.length, 'Set-level map filters require a single coordinate view.');
  const profile = profiles.get(asset.view_id) || legacy;
  const points = savedPoints(asset.points, root, frame, profile);
  const coverage = savedCoverage(asset.coverage, points.length, false);
  if (set.coverage !== undefined) {
    savedCoverage(set.coverage, points.length, false);
    for (const key of ['shown', 'embedded', 'eligible', 'total']) {
      check(set.coverage[key] === coverage[key], 'Index and saved coverage differ.');
      if (coverage[key] === null) check(set.coverage.reasons[key] === coverage.reasons[key],
        'Index and saved coverage reasons differ.');
    }
  }
  const views = new Map();
  check(setKey(asset.view_id) && textValue(asset.view_label), 'The saved projection needs a view ID and label.');
  views.set(asset.view_id, {points, coverage, label: asset.view_label, entity: set.entity_type,
    filters: profile.filters, queryAvailable: profile.searchFields?.length !== 0});
  const parents = new Map(points.map(point => [point.id, point]));
  check(asset.layers === undefined || Array.isArray(asset.layers), 'Invalid projection layers.');
  for (const layer of asset.layers || []) {
    check(setKey(layer?.id) && !views.has(layer.id) && textValue(layer.label) && textValue(layer.entity_type) &&
      layer.parent_sha256 === asset.source.sha256 && layer.aggregation === 'mean-projected-coordinates' &&
      Number.isInteger(layer.coordinate_decimals) && layer.coordinate_decimals >= 0 && layer.coordinate_decimals <= 12,
      'Invalid derived layer or parent reference.');
    const layerProfile = profiles.get(layer.id) || legacy;
    const layerPoints = savedPoints(layer.points, root, frame, layerProfile);
    for (const row of layer.points) {
      check(Array.isArray(row.members) && row.members.length && new Set(row.members).size === row.members.length &&
        row.members.every(id => parents.has(id)), 'Invalid parent membership for ' + row.id + '.');
      for (const axis of ['x', 'y']) {
        const coordinates = row.members.map(member => parents.get(member)[axis]);
        check(agreesWithMemberMean(row[axis], coordinates, layer.coordinate_decimals),
          'Derived position differs from its members for ' + row.id + '.');
      }
    }
    views.set(layer.id, {points: layerPoints, coverage: savedCoverage(layer.coverage, layerPoints.length, true),
      label: layer.label, entity: layer.entity_type, derived: true, filters: layerProfile.filters,
      queryAvailable: layerProfile.searchFields?.length !== 0});
  }
  const defaultView = set.default_view === undefined ? asset.view_id : set.default_view;
  check(!profiles.size || (profiles.size === views.size && [...profiles.keys()].every(id => views.has(id))),
    'Map profiles must match all saved view IDs.');
  for (const [id, rows] of [[asset.view_id, asset.points], ...(asset.layers || []).map(layer => [layer.id, layer.points])]) {
    views.get(id).colors = readColorModes(rows, set.view_profiles?.[id]?.colors);
  }
  check(views.has(defaultView), 'The default coordinate view is missing.');
  check(!set.preserve_mode_param || views.size === 1, 'Only a single-view map can preserve the host mode parameter.');
  return {...views.get(defaultView), views, defaultView, bounds: frame, yDown: frame.y_direction === 'down',
    encoder: asset.encoder, projection: asset.projection, source: asset.source};
}

export function readSet(set, asset, records, root) {
  if (set.point_format === 'saved-coordinates-v1') return readSavedCoordinates(set, asset, records, root);
  savedProfiles(set);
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

function appendRecordLinks(container, point) {
  const identity = point.label === point.id ? point.id : point.label + ' (' + point.id + ')';
  if (!point.links?.length || (point.links.length === 1 && point.links[0].label === point.label)) {
    container.append(point.href ? element('a', identity, {href: point.href}) : element('span', identity));
    return;
  }
  function destinationLink(link) {
    const primary = point.links.length > 1 && link.href === point.href ? ' (primary)' : '';
    return element('a', link.label, {href: link.href, 'aria-label': link.label + ' for ' + identity + primary});
  }
  container.append(element('span', identity));
  if (point.links.length === 1) {
    container.append(element('span', ' → ', {'aria-hidden': 'true'}), destinationLink(point.links[0]));
    return;
  }
  const details = element('details', null);
  const summary = point.links.length + ' linked records';
  details.append(element('summary', summary, {'aria-label': summary + ' for ' + identity}));
  const list = element('ul', null);
  for (const link of point.links) {
    const item = element('li', null);
    item.append(destinationLink(link));
    if (link.href === point.href) item.append(element('span', ' (primary)', {'aria-hidden': 'true'}));
    list.append(item);
  }
  details.append(list);
  container.append(details);
}

function makeUI(host) {
  const controls = element('div', null, {class: 'claw-map-controls'});
  const selectLabel = element('label', 'Map set');
  selectLabel.hidden = true;
  const select = element('select', null);
  selectLabel.append(select);
  const viewLabel = element('label', 'Projection view');
  viewLabel.hidden = true;
  const view = element('select', null);
  viewLabel.append(view);
  const queryLabel = element('label', 'Search map records');
  const query = element('input', null, {type: 'search', autocomplete: 'off'});
  queryLabel.append(query);
  const clearSearch = element('button', 'Clear unavailable search', {type: 'button'});
  clearSearch.hidden = true;
  const reset = element('button', 'Reset search', {type: 'button'});
  const facets = element('div', null, {class: 'claw-map-controls', role: 'group', 'aria-label': 'Map filters'});
  facets.hidden = true;
  const colorLabel = element('label', 'Color by');
  const color = element('select', null, {'data-map-color': ''});
  colorLabel.append(color);
  colorLabel.hidden = true;
  controls.append(selectLabel, viewLabel, queryLabel, clearSearch, facets, colorLabel, reset);
  const legend = element('div', null, {'data-map-legend': ''});
  legend.hidden = true;
  const coverage = element('p', null, {'data-map-coverage': ''});
  const status = element('p', null, {role: 'status', 'data-map-status': ''});
  const retry = element('button', 'Retry', {type: 'button'});
  retry.hidden = true;
  const canvas = element('canvas', 'Use the matching records below to explore this map.',
    {'data-map-canvas': '', role: 'img', 'aria-label': 'Projection of records in the selected map set'});
  const hover = element('p', null, {'data-map-hover': '', 'aria-hidden': 'true'});
  const selected = element('div', null, {'data-map-selected': '', 'aria-live': 'polite'});
  const list = element('ul', null, {'data-map-results': '', 'aria-label': 'Matching map records'});
  const nav = element('nav', null, {'aria-label': 'Map result pages'});
  const previous = element('button', 'Previous', {type: 'button'});
  const next = element('button', 'Next', {type: 'button'});
  nav.append(previous, next);
  const provenance = element('p', null, {'data-map-provenance': ''});
  host.replaceChildren(controls, coverage, status, legend, retry, canvas, hover, selected, list, nav, provenance);
  return {selectLabel, select, viewLabel, view, query, clearSearch, facets, colorLabel, color, legend, reset, coverage, status, retry, canvas, selected, list, nav,
    previous, next, provenance, hover};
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

function canvasPosition(canvas, event) {
  const box = canvas.getBoundingClientRect();
  return [event.clientX - box.left - canvas.clientLeft, event.clientY - box.top - canvas.clientTop];
}

// Use CSS pixels for pointer, drawing, and hit testing; keep offsets relative to
// the viewport so zoom does not jump when a responsive canvas changes size.
function createViewport(canvas, draw, hover) {
  const controls = element('div', null, {class: 'claw-map-controls', role: 'group', 'aria-label': 'Map viewport'});
  const scaleLabel = element('span', null, {'data-map-zoom': ''});
  const feedback = element('span', null, {role: 'status', 'data-map-viewport-status': ''});
  canvas.before(controls);
  let enabled = false, zoom = 1, offsetX = 0, offsetY = 0;
  let drag = null, suppressedPointer = null;

  function updateScale() {
    scaleLabel.textContent = 'Zoom ' + Math.round(zoom * 100) + '%';
    zoomIn.setAttribute('aria-disabled', String(zoom === 8));
    zoomOut.setAttribute('aria-disabled', String(zoom === 0.5));
  }
  function announcePosition() {
    const horizontal = Math.round(Math.abs(offsetX) * 100), vertical = Math.round(Math.abs(offsetY) * 100);
    const x = horizontal + '% ' + (offsetX > 0 ? 'left' : 'right');
    const y = vertical + '% ' + (offsetY > 0 ? 'up' : 'down');
    feedback.textContent = 'View center ' + ([horizontal && x, vertical && y].filter(Boolean).join(', ') || 'at origin') + '.';
  }
  function reset() {
    zoom = 1;
    offsetX = offsetY = 0;
    hover.textContent = '';
    feedback.textContent = '';
    updateScale();
  }
  function zoomBy(factor, x = canvas.clientWidth / 2, y = canvas.clientHeight / 2, announce = true) {
    const next = Math.min(8, Math.max(0.5, zoom * factor));
    if (next === zoom || !canvas.clientWidth || !canvas.clientHeight) return;
    const ratio = next / zoom;
    offsetX = offsetX * ratio + (x / canvas.clientWidth - 0.5) * (1 - ratio);
    offsetY = offsetY * ratio + (y / canvas.clientHeight - 0.5) * (1 - ratio);
    zoom = next;
    hover.textContent = '';
    updateScale();
    feedback.textContent = announce ? scaleLabel.textContent +
      (zoom === 8 ? '. Maximum zoom.' : zoom === 0.5 ? '. Minimum zoom.' : '.') : '';
    draw();
  }
  function button(label, action) {
    const node = element('button', label, {type: 'button'});
    node.addEventListener('click', action);
    controls.append(node);
    return node;
  }
  const zoomIn = button('Zoom in', () => zoomBy(1.5));
  const zoomOut = button('Zoom out', () => zoomBy(1 / 1.5));
  for (const [label, dx, dy] of [['left', -1, 0], ['right', 1, 0], ['up', 0, -1], ['down', 0, 1]]) {
    button('Pan ' + label, () => {
      // Direction names describe movement of the viewport over the map.
      offsetX -= dx / 5;
      offsetY -= dy / 5;
      hover.textContent = '';
      announcePosition();
      draw();
    });
  }
  button('Reset viewport', () => { reset(); feedback.textContent = 'Viewport centered. Zoom 100%.'; draw(); });
  controls.append(scaleLabel, feedback);
  canvas.addEventListener('wheel', event => {
    if (!enabled || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey ||
        !event.deltaY || !event.cancelable) return;
    event.preventDefault();
    // Normalize device units before scaling. Splitting one trackpad gesture
    // into many small pixel deltas leaves its total zoom unchanged.
    const unit = event.deltaMode === 1 ? parseFloat(getComputedStyle(canvas).fontSize) || 16 :
      event.deltaMode === 2 ? canvas.clientHeight : 1;
    const pixels = Math.min(2000, Math.max(-2000, event.deltaY * unit));
    zoomBy(1.15 ** (-pixels / 60), ...canvasPosition(canvas, event), false);
  }, {passive: false});
  function finishDrag() {
    const previous = drag;
    drag = null;
    if (previous && canvas.hasPointerCapture(previous.id)) canvas.releasePointerCapture(previous.id);
  }
  canvas.addEventListener('pointerdown', event => {
    if (!enabled || event.pointerType !== 'mouse' || event.button !== 0 || !event.isPrimary) return;
    event.preventDefault();
    suppressedPointer = null;
    drag = {id: event.pointerId, x: event.clientX, y: event.clientY, moved: false};
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener('pointermove', event => {
    if (!enabled || event.pointerType !== 'mouse') return;
    if (drag && drag.id === event.pointerId) {
      if (!(event.buttons & 1) || !canvas.clientWidth || !canvas.clientHeight) {
        if (drag.moved) announcePosition();
        finishDrag();
        return;
      }
      const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
      if (!drag.moved && Math.hypot(dx, dy) < 5) return;
      drag.moved = true;
      suppressedPointer = drag.id;
      offsetX += dx / canvas.clientWidth;
      offsetY += dy / canvas.clientHeight;
      drag.x = event.clientX;
      drag.y = event.clientY;
      hover.textContent = '';
      draw();
    }
  });
  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
    canvas.addEventListener(type, event => {
      if (drag?.id !== event.pointerId) return;
      if (type !== 'pointerup') suppressedPointer = null;
      if (drag.moved) announcePosition();
      finishDrag();
    });
  }
  window.addEventListener('pagehide', () => {
    suppressedPointer = null;
    finishDrag();
  });
  controls.hidden = true;
  return {
    get enabled() { return enabled; },
    enable(value) {
      enabled = value;
      controls.hidden = !enabled;
      canvas.toggleAttribute('data-map-pannable', enabled);
      finishDrag();
      suppressedPointer = null;
      reset();
    },
    reset,
    allowClick(event) {
      if (suppressedPointer === null ||
          !(event.pointerId === suppressedPointer || (event.pointerId == null && event.detail > 0))) return true;
      suppressedPointer = null;
      return false;
    },
    project(x, y, w, h) {
      return [(x - w / 2) * zoom + (0.5 + offsetX) * w, (y - h / 2) * zoom + (0.5 + offsetY) * h];
    },
    snapshot() { return {zoom, offsetX, offsetY}; },
    restore(state) {
      if (!state || !Number.isFinite(state.zoom) || state.zoom < 0.5 || state.zoom > 8 ||
          !Number.isFinite(state.offsetX) || !Number.isFinite(state.offsetY)) return;
      ({zoom, offsetX, offsetY} = state);
      updateScale();
      draw();
    }
  };
}

export function mountViewer(host) {
  const ui = makeUI(host);
  const pageURL = new URL(window.location.href);
  let root, indexURL, index, dataset, request, retryLoad, activeSet;
  let collection, provenanceURL;
  const facetControls = new Map();
  let activeColor = null, unknownColor = null;
  let returningLink = window.performance?.getEntriesByType?.('navigation')?.[0]?.type === 'back_forward'
    ? history.state?.clawMapReturn : null;
  const forcedColors = window.matchMedia?.('(forced-colors: active)');
  let matches = [], hits = [], page = 0;
  const viewport = host.dataset.mapViewport === 'pan-zoom' ? createViewport(ui.canvas, draw, ui.hover) : null;
  ui.query.value = pageURL.searchParams.get('q') || '';

  function sendStatus(message, count) {
    host.dispatchEvent(new CustomEvent('claw-map-status', {bubbles: true,
      detail: {query: ui.query.value, count, text: message}}));
  }

  function announce(message, count = null) {
    ui.status.textContent = message;
    sendStatus(message, count);
  }

  function withoutReturn(state) {
    if (!plainHistoryState(state) || !state.clawMapReturn || state.clawMapReturn.index !== indexURL?.href) return state;
    const next = {...state};
    delete next.clawMapReturn;
    return next;
  }

  function consumeReturn() {
    const state = history.state;
    const next = withoutReturn(state);
    if (next !== state) {
      try { history.replaceState(next, '', window.location.href); }
      catch { /* Some hosts disable optional history writes. */ }
    }
  }

  function remember(push = false, clearMode = false, resetFilters = false) {
    const url = new URL(window.location.href);
    const selectedSet = index?.sets.find(item => item.id === ui.select.value);
    const switchingSet = activeSet && activeSet !== ui.select.value;
    if (switchingSet && setUsesColor(selectedSet)) {
      url.searchParams.delete('color');
    }
    if (index && activeSet && (resetFilters || activeSet !== ui.select.value)) {
      const set = index.sets.find(item => item.id === activeSet);
      for (const spec of set.filters || []) url.searchParams.delete(spec.key);
      for (const profile of Object.values(set.view_profiles || {})) {
        for (const spec of profile.filters || []) url.searchParams.delete(spec.key);
        if (profile.colors !== undefined) url.searchParams.delete('color');
      }
    }
    for (const [key, {control}] of facetControls) {
      if (activeSet === ui.select.value && control.value) url.searchParams.set(key, control.value);
      else url.searchParams.delete(key);
    }
    if (dataset?.colors) {
      const defaultColor = dataset.colors.keys().next().value;
      if (activeSet === ui.select.value && !resetFilters && ui.color.value !== defaultColor) {
        url.searchParams.set('color', ui.color.value);
      } else url.searchParams.delete('color');
    }
    if (ui.query.value) url.searchParams.set('q', ui.query.value);
    else url.searchParams.delete('q');
    if (index && !selectedSet?.preserve_set_param) {
      if (ui.select.value !== index.default_set) url.searchParams.set('set', ui.select.value);
      else url.searchParams.delete('set');
    }
    if (!selectedSet?.preserve_mode_param) {
      if (clearMode || switchingSet) url.searchParams.delete('mode');
      else if (collection?.views?.size > 1 && ui.view.value !== collection.defaultView) {
        url.searchParams.set('mode', ui.view.value);
      } else if (collection) url.searchParams.delete('mode');
    }
    if (url.href === window.location.href) return;
    if (push && selectedSet?.history_mode !== 'replace') history.pushState(withoutReturn(history.state), '', url);
    else history.replaceState(withoutReturn(history.state), '', url);
  }

  function clear() {
    ui.hover.textContent = '';
    viewport?.enable(false);
    dataset = null;
    collection = null;
    ui.viewLabel.hidden = true;
    ui.view.replaceChildren();
    facetControls.clear();
    ui.facets.replaceChildren();
    ui.facets.hidden = true;
    ui.query.disabled = false;
    ui.query.setAttribute('aria-label', 'Search map records');
    ui.clearSearch.hidden = true;
    activeColor = unknownColor = null;
    ui.colorLabel.hidden = ui.legend.hidden = true;
    ui.color.replaceChildren();
    ui.legend.replaceChildren();
    ui.reset.textContent = 'Reset search';
    matches = [];
    hits = [];
    page = 0;
    ui.canvas.hidden = true;
    ui.nav.hidden = true;
    ui.retry.hidden = true;
    for (const node of [ui.coverage, ui.selected, ui.list, ui.provenance]) node.replaceChildren();
  }

  function draw() {
    ui.hover.textContent = '';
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
    const position = fitMap(dataset.bounds, w, h, dataset.yDown ?? dataset.governed);
    const matching = new Set(matches);
    // CSS system colors resolve to the user's palette on the canvas element.
    const palette = getComputedStyle(forcedColors?.matches ? c : host);
    const active = forcedColors?.matches ? palette.color : palette.getPropertyValue('--claw-map-point').trim() || '#106879';
    const muted = forcedColors?.matches ? palette.borderTopColor : palette.getPropertyValue('--claw-map-muted-point').trim() || '#b7c6cc';
    function dot(point, hit) {
      let [x, y] = position(point);
      if (viewport?.enabled) {
        [x, y] = viewport.project(x, y, w, h);
        if (x < 0 || x > w || y < 0 || y > h) return;
      }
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
    for (const point of matches) {
      if (activeColor && !forcedColors?.matches) {
        ctx.fillStyle = activeColor.legend.get(activeColor.groups.get(point.id))?.color || overflowColor;
      }
      dot(point, true);
    }
    // Draw last so overlapping points cannot cover the selection.
    const focused = document.activeElement?.closest?.('[data-map-point]');
    const rows = focused && host.contains(focused) ? [focused] : ui.selected.children;
    if (!rows.length) return;
    const marked = new Set(Array.from(rows, row => row.dataset.mapPoint));
    for (const {point, x, y} of hits) {
      if (!marked.has(point.id)) continue;
      ctx.lineWidth = 2;
      ctx.strokeStyle = forcedColors?.matches ? palette.backgroundColor : '#fff';
      ctx.strokeRect(x - 6, y - 6, 12, 12);
      ctx.strokeStyle = forcedColors?.matches ? palette.color : '#111';
      ctx.strokeRect(x - 8, y - 8, 16, 16);
    }
  }

  function updateResetLabel() {
    const active = index.sets.find(item => item.id === activeSet);
    ui.reset.textContent = active.reset_to_default_view || !ui.legend.hidden ? 'Reset map' :
      ui.facets.hidden ? 'Reset search' : 'Reset search and filters';
  }

  function syncColor(requested) {
    if (!dataset) return;
    if (!dataset.colors) {
      const ownsColor = setUsesColor(index.sets.find(item => item.id === activeSet));
      ui.legend.replaceChildren();
      ui.legend.hidden = !(ownsColor && requested);
      updateResetLabel();
      if (!ui.legend.hidden) {
        ui.legend.append(element('p', 'Color choice “' + requested + '” is unavailable in this view. Points share one color.'));
      }
      return;
    }
    const colors = dataset.colors;
    const key = requested || colors.keys().next().value;
    activeColor = colors.get(key) || null;
    unknownColor?.remove();
    unknownColor = null;
    ui.legend.replaceChildren();
    if (!activeColor) {
      unknownColor = element('option', 'Unavailable: ' + key, {value: key});
      ui.color.append(unknownColor);
      ui.legend.append(element('p', 'This color choice is unavailable. Points are shown in one color.'));
    } else {
      const swatch = color => element('span', null, {class: 'claw-map-swatch', 'aria-hidden': 'true',
        style: 'background-color:' + color});
      const list = element('ul', null, {role: 'list', 'aria-label': activeColor.label + ' across the whole view'});
      for (const [group, entry] of activeColor.legend) {
        const item = element('li', null);
        item.append(swatch(entry.color), document.createTextNode(group + ' (' + entry.count.toLocaleString() + ')'));
        list.append(item);
      }
      ui.legend.append(element('p', 'Categories across all ' + dataset.points.length.toLocaleString() + ' plotted records'), list);
      if (activeColor.overflowCount) {
        const overflow = element('p', null, {'data-map-overflow': ''});
        overflow.append(swatch(overflowColor), document.createTextNode('Remaining categories (' + activeColor.overflowCount.toLocaleString() + ')'));
        ui.legend.append(overflow);
      }
      ui.legend.append(element('p', 'In high contrast, matching points share one color. Each record lists its category.',
        {class: 'claw-map-high-contrast-note'}));
    }
    ui.color.value = key;
  }

  function prepareColors(params) {
    ui.color.replaceChildren();
    ui.legend.replaceChildren();
    unknownColor = activeColor = null;
    ui.colorLabel.hidden = ui.legend.hidden = !dataset.colors;
    if (dataset.colors) {
      for (const [key, choice] of dataset.colors) ui.color.append(element('option', choice.label, {value: key}));
    }
    syncColor(params.get('color'));
  }

  function recordLabel(item, point) {
    appendRecordLinks(item, point);
    if (!point.href && !point.links?.length) item.tabIndex = 0;
    item.addEventListener('focusin', draw);
    item.addEventListener('focusout', draw);
    if (activeColor) item.append(element('span', ' · ' + activeColor.label + ': ' + activeColor.groups.get(point.id)));
  }

  function showPage() {
    const start = page * pageSize;
    ui.list.replaceChildren();
    for (const point of matches.slice(start, start + pageSize)) {
      const item = element('li', null, {'data-map-point': point.id});
      recordLabel(item, point);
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
    const unavailable = [];
    if (ui.query.value.trim() && dataset.queryAvailable === false) unavailable.push('Search');
    for (const {control, spec} of facetControls.values()) {
      if (control.value && spec.kind === 'unavailable') unavailable.push(spec.label);
    }
    const notice = unavailable.length ? ' Unavailable in this view: ' + unavailable.join(', ') + '. Clear the selection to see records.' : '';
    announce(matches.length.toLocaleString() + ' matching records.' + range + notice, matches.length);
  }

  function filter() {
    ui.hover.textContent = '';
    if (!dataset) {
      sendStatus(ui.status.textContent, null);
      return;
    }
    const query = ui.query.value.toLowerCase().trim();
    const constraints = [...facetControls].filter(([, {control}]) => control.value);
    const unavailableQuery = dataset.queryAvailable === false && Boolean(query);
    if (!unavailableQuery && document.activeElement === ui.clearSearch) (ui.viewLabel.hidden ? ui.reset : ui.view).focus();
    ui.clearSearch.hidden = !unavailableQuery;
    ui.facets.hidden = ![...facetControls.values()].some(({spec, control}) => spec.kind !== 'unavailable' || control.value);
    updateResetLabel();
    matches = unavailableQuery ? [] : dataset.points.filter(point => point.search.includes(query) &&
      constraints.every(([key, {control}]) => point.fields.get(key).includes(control.value)));
    page = 0;
    ui.selected.replaceChildren();
    showPage();
    draw();
  }

  function selectPoint(point) {
    const item = element(point.links?.length > 1 ? 'div' : 'p', null, {'data-map-point': point.id});
    recordLabel(item, point);
    ui.selected.append(item);
  }

  function restoreLink() {
    const target = returningLink;
    returningLink = null;
    if (!target || target.index !== indexURL.href) return;
    consumeReturn();
    if (target.pageURL !== window.location.href ||
        (document.activeElement && document.activeElement !== document.body)) return;
    if (viewport?.enabled) viewport.restore(target.viewport);
    if (target.selected) {
      const point = dataset.points.find(item => item.id === target.point);
      if (point) selectPoint(point);
    } else {
      const i = matches.findIndex(point => point.id === target.point);
      if (i < 0) return;
      if (page !== Math.floor(i / pageSize)) {
        page = Math.floor(i / pageSize);
        showPage();
      }
    }
    const container = target.selected ? ui.selected : ui.list;
    const row = [...container.children].find(item => item.dataset.mapPoint === target.point);
    const link = row && [...row.querySelectorAll('a')].find(item => item.href === target.href);
    if (link) {
      const details = link.closest('details');
      if (details) details.open = true;
      link.focus();
    }
  }

  function failure(error) {
    clear();
    announce('Map unavailable. ' + error.message);
    ui.retry.hidden = false;
  }

  function prepareFilters(params) {
    ui.facets.replaceChildren();
    facetControls.clear();
    for (const spec of dataset.filters || []) {
      const unavailable = spec.kind === 'unavailable';
      const label = element('label', unavailable ? spec.label + ' (unavailable in this view)' : spec.label);
      const control = element('select', null, {'data-map-filter': spec.key});
      const choices = spec.values || (spec.kind === 'boolean' ? ['no', 'yes'] : []);
      const counts = new Map(choices.map(value => [value, 0]));
      for (const point of dataset.points) {
        for (const value of point.fields.get(spec.key)) counts.set(value, (counts.get(value) || 0) + 1);
      }
      const all = (spec.all_label || 'All') + ' (' + dataset.points.length.toLocaleString() + ')';
      control.append(element('option', unavailable ? 'Clear unavailable filter' : all, {value: ''}));
      for (const value of spec.values || [...counts.keys()].sort()) {
        const title = spec.value_labels && Object.hasOwn(spec.value_labels, value) ? spec.value_labels[value] :
          spec.kind === 'boolean' ? (value === 'yes' ? 'Yes' : 'No') : value;
        control.append(element('option', title + ' (' + counts.get(value).toLocaleString() + ')', {value}));
      }
      let temporary;
      function setValue(value) {
        if (temporary && temporary.value !== value) {
          temporary.remove();
          temporary = null;
        }
        if (value && !counts.has(value) && !temporary) {
          temporary = element('option', value + (unavailable ? ' (unavailable)' : ' (0)'), {value});
          control.append(temporary);
        }
        control.value = value;
        if (unavailable) {
          if (!value && document.activeElement === control) ui.reset.focus();
          label.hidden = !value;
        }
      }
      setValue(params.get(spec.key) || '');
      control.addEventListener('change', () => { setValue(control.value); remember(true); filter(); });
      label.append(control);
      ui.facets.append(label);
      facetControls.set(spec.key, {control, spec, setValue});
    }
    ui.query.disabled = dataset.queryAvailable === false;
    ui.query.setAttribute('aria-label', ui.query.disabled ? 'Search map records (unavailable in this view)' : 'Search map records');
  }

  function showView(id) {
    if (!collection) return;
    const set = index.sets.find(item => item.id === activeSet);
    if (collection.views) {
      ui.view.value = collection.views.has(id) ? id : collection.defaultView;
      const selected = collection.views.get(ui.view.value);
      dataset = {...collection, ...selected, derived: Boolean(selected.derived)};
    } else dataset = collection;
    viewport?.enable(set.point_format === 'saved-coordinates-v1');
    prepareFilters(new URL(window.location.href).searchParams);
    prepareColors(new URL(window.location.href).searchParams);
    const {coverage, projection, encoder} = dataset;
    const format = number => number.toLocaleString();
    const counts = [coverage.total === null ? format(coverage.shown) + ' shown' :
      format(coverage.shown) + ' of ' + format(coverage.total) + ' shown'];
    if (coverage.total === null) counts.push('total unknown (' + coverage.reasons.total + ')');
    if (!dataset.derived) {
      for (const key of ['eligible', 'embedded']) counts.push(coverage[key] === null
        ? key + ' unknown (' + coverage.reasons[key] + ')' : format(coverage[key]) + ' ' + key);
    }
    ui.coverage.textContent = counts.join(' · ') + '.';
    const fields = [dataset.label || set.label, dataset.entity || set.entity_type, set.modality, set.representation,
      shortName(encoder), dataset.derived ? 'Mean of member positions in the parent projection' : '',
      projection?.implementation || projection?.method].filter(Boolean);
    const metricName = dataset.derived ? ' Parent projection input metric is ' : ' Projection input metric is ';
    const metric = textValue(projection?.distance) ? metricName + projection.distance + '.' : '';
    const source = collection.source ? ' Source release ' + collection.source.revision + '.' : '';
    const distances = dataset.derived
      ? ' Distances compare mean member positions in the parent map. This view supplies no original-space distance or nearest-neighbour index for the groups. '
      : ' Distances in this two-dimensional map approximate relationships in the source data. ';
    ui.provenance.replaceChildren(document.createTextNode(fields.join(' · ') + '.' + metric + source + distances));
    const label = textValue(set.provenance?.label) ? set.provenance.label : 'Projection data';
    ui.provenance.append(element('a', label, {href: provenanceURL.href}));
    ui.canvas.hidden = false;
    filter();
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
      remember(false, true);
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
      collection = readSet(set, asset, records, root);
      provenanceURL = provenance;
      if (collection.views) {
        for (const [id, view] of collection.views) ui.view.append(element('option', view.label, {value: id}));
        ui.viewLabel.hidden = collection.views.size < 2;
      }
      showView(set.preserve_mode_param ? null : new URL(window.location.href).searchParams.get('mode'));
      if (!set.preserve_cold_url) remember();
      restoreLink();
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
    const set = index.sets.find(item => item.id === id) || index.sets.find(item => item.id === index.default_set);
    const nextSet = set.id;
    const query = params.get('q') || '';
    if (nextSet === activeSet) {
      if (collection?.views) {
        const mode = !set.preserve_mode_param && collection.views.has(params.get('mode')) ? params.get('mode') : collection.defaultView;
        if (ui.view.value !== mode) {
          ui.query.value = query;
          showView(mode);
          if (!set.preserve_cold_url) remember();
          return;
        }
      }
      let filtersChanged = false;
      for (const [key, {control, setValue}] of facetControls) {
        const value = params.get(key) || '';
        if (control.value !== value) {
          setValue(value);
          filtersChanged = true;
        }
      }
      const newColor = dataset?.colors && (params.get('color') || dataset.colors.keys().next().value);
      const colorChanged = newColor && newColor !== ui.color.value;
      if (colorChanged) syncColor(newColor);
      else if (dataset && !dataset.colors) syncColor(params.get('color'));
      if (ui.query.value !== query || filtersChanged || colorChanged) {
        ui.query.value = query;
        filter();
      }
      if (collection && !set.preserve_cold_url) remember();
      return;
    }
    ui.select.value = nextSet;
    ui.query.value = query;
    loadSet();
  }

  function pointsAt(event, preview = false) {
    const [x, y] = canvasPosition(ui.canvas, event);
    let nearest = Infinity, nearestIndex = 0;
    const selected = [];
    for (const hit of hits) {
      const distance = (hit.x - x) ** 2 + (hit.y - y) ** 2;
      if (distance > 12 * 12) continue;
      if (preview && distance < nearest) {
        nearest = distance;
        nearestIndex = selected.length;
      }
      selected.push(hit.point);
    }
    // Only the preview prioritizes distance. Click choices stay in source order.
    if (preview && nearestIndex) selected.unshift(selected.splice(nearestIndex, 1)[0]);
    return selected;
  }
  ui.canvas.addEventListener('pointermove', event => {
    if (event.pointerType === 'touch' || event.buttons || ui.canvas.hidden) return;
    const points = pointsAt(event, true);
    const point = points[0];
    const label = !point ? '' : point.label === point.id ? point.id : point.label + ' (' + point.id + ')';
    ui.hover.textContent = points.length > 1
      ? label + ' · ' + points.length + ' nearby points. Click to choose.' : label;
  });
  for (const type of ['pointerleave', 'pointercancel', 'pointerdown']) {
    ui.canvas.addEventListener(type, () => { ui.hover.textContent = ''; });
  }
  window.addEventListener('pagehide', () => { ui.hover.textContent = ''; });
  ui.canvas.addEventListener('click', event => {
    if (viewport?.enabled && !viewport.allowClick(event)) return;
    const selected = pointsAt(event);
    ui.selected.replaceChildren();
    for (const point of selected) selectPoint(point);
    draw();
    if (viewport?.enabled && selected.length === 1 && !(selected[0].links?.length > 1) &&
        !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey && !event.defaultPrevented) {
      const link = ui.selected.querySelector('a');
      if (link) { link.focus({preventScroll: true}); link.click(); }
    }
  });
  host.addEventListener('click', event => {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const link = event.target.closest?.('a[href]');
    const row = link?.closest('[data-map-point]');
    if (!row || !indexURL) return;
    const prior = history.state;
    if (prior !== null && !plainHistoryState(prior)) return;
    const target = {pageURL: window.location.href, index: indexURL.href, point: row.dataset.mapPoint,
      href: link.href, selected: ui.selected.contains(row)};
    if (viewport?.enabled) target.viewport = viewport.snapshot();
    try { history.replaceState({...prior, clawMapReturn: target}, '', window.location.href); }
    catch { /* The record link still works when browser history writes are unavailable. */ }
  });
  ui.query.addEventListener('input', () => { remember(); filter(); });
  ui.clearSearch.addEventListener('click', () => {
    ui.query.value = '';
    remember();
    filter();
    (ui.viewLabel.hidden ? ui.reset : ui.view).focus();
  });
  ui.color.addEventListener('change', () => {
    syncColor(ui.color.value);
    remember();
    ui.selected.replaceChildren();
    showPage();
    draw();
  });
  ui.reset.addEventListener('click', () => {
    viewport?.reset();
    ui.query.value = '';
    syncColor(null);
    const hadFilter = [...facetControls.values()].some(({control}) => control.value);
    for (const facet of facetControls.values()) facet.setValue('');
    const set = index?.sets.find(item => item.id === activeSet);
    const resetView = set?.reset_to_default_view === true;
    const changeView = resetView && collection?.views && ui.view.value !== collection.defaultView;
    if (changeView) ui.view.value = collection.defaultView;
    remember(Boolean(hadFilter || changeView), resetView, true);
    if (changeView) showView(collection.defaultView);
    else filter();
    (ui.query.disabled ? ui.reset : ui.query).focus();
  });
  host.addEventListener('claw-map-query', event => {
    if (typeof event.detail?.query !== 'string') return;
    ui.query.value = event.detail.query;
    remember();
    filter();
  });
  ui.select.addEventListener('change', () => { remember(true); loadSet(); });
  ui.view.addEventListener('change', () => {
    if (!collection?.views?.has(ui.view.value)) return;
    remember(true);
    showView(ui.view.value);
  });
  ui.previous.addEventListener('click', () => { if (page > 0) { page--; showPage(); } });
  ui.next.addEventListener('click', () => { if ((page + 1) * pageSize < matches.length) { page++; showPage(); } });
  ui.retry.addEventListener('click', () => retryLoad());
  window.addEventListener('popstate', restore);
  window.addEventListener('pageshow', event => { if (event.persisted) consumeReturn(); });
  forcedColors?.addEventListener('change', draw);
  if (typeof ResizeObserver !== 'undefined') new ResizeObserver(draw).observe(ui.canvas);
  else window.addEventListener('resize', draw);
  loadIndex();
}

if (typeof document !== 'undefined') {
  for (const host of document.querySelectorAll('[data-claw-map]')) mountViewer(host);
}
