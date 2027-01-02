// CLAW #1554, 2026-12-28. Exercise the emitted two-point page on stdin offline.
// Verify pointer, search and selection behavior independently of the shared UI.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

const html = readFileSync(0, 'utf8');
const [, payload] = html.match(/<script id="points" type="application\/json">([\s\S]+?)<\/script>/);
const [, script] = html.match(/<script>([\s\S]+?)<\/script>/);

class Element extends EventTarget {
  style = {};
  children = [];
  value = '';
  setAttribute(name, value) { this[name] = value; }
  append(child) { this.children.push(child); }
  replaceChildren() { this.children = []; }
  set textContent(value) { this.text = value; this.replaceChildren(); }
  get textContent() { return this.text; }
  emit(type, data = {}) { this.dispatchEvent(Object.assign(new Event(type), data)); }
}

const ids = new Map(['map', 'detail', 'points', 'matches', 'match-count', 'search']
  .map(id => [id, new Element()]));
const canvas = ids.get('map'), detail = ids.get('detail'), search = ids.get('search');
ids.get('points').textContent = payload;
const document = Object.assign(new Element(), {
  documentElement: {clientWidth: 360},
  getElementById: id => ids.get(id),
  createElement: () => Object.assign(new Element(), {offsetWidth: 170, offsetHeight: 50}),
});
let preview;
Object.assign(canvas, {
  clientLeft: 1, clientTop: 1, clientWidth: 320, clientHeight: 180,
  getBoundingClientRect: () => ({left: 15, top: 20}),
  getContext: () => ({clearRect() {}, beginPath() {}, arc() {}, fill() {}}),
  after(node) { preview = node; },
});
document.body = new Element();
document.activeElement = document.body;
search.focus = () => { document.activeElement = search; };
const window = new Element();
let frame;
runInNewContext(script, {devicePixelRatio: 2, document, window, innerWidth: 360, innerHeight: 220,
                        requestAnimationFrame: callback => { frame = callback; }});
assert.equal(preview?.role, 'tooltip');
assert.ok(preview.hidden);
// The canvas has a one-pixel border and a 20-device-pixel inset at each edge.
const lake = {clientX: 26, clientY: 31, pointerType: 'mouse'};
const sediment = {clientX: 326, clientY: 191, pointerType: 'mouse'};
canvas.emit('pointermove', lake);
assert.equal(preview.hidden, false);
assert.equal(preview.textContent, '<Lake & pond> (test:1)');
assert.equal(detail.children.length, 0);
canvas.emit('pointerdown', lake);
assert.ok(preview.hidden);
canvas.emit('click', lake);
const link = detail.children[0];
assert.equal(link.href, '../records/1.html');
assert.equal(link.textContent, '<Lake & pond> (test:1)');
canvas.emit('pointermove', sediment);
assert.equal(preview.hidden, false);
assert.equal(preview.textContent, 'Sediment (test:2)');
assert.ok(parseFloat(preview.style.left) + preview.offsetWidth <= 360);
assert.ok(parseFloat(preview.style.top) + preview.offsetHeight <= 220);
document.emit('keydown', {key: 'Escape'});
assert.ok(preview.hidden);
canvas.emit('pointermove', sediment);
assert.equal(preview.hidden, false);
assert.equal(detail.children[0], link, 'hover must leave the chosen record alone');
search.value = 'lake';
search.emit('input');
assert.ok(preview.hidden);
canvas.emit('pointermove', sediment);
assert.ok(preview.hidden);
assert.equal(ids.get('matches').children.length, 1);
for (const [target, type] of [[window, 'pagehide'], [window, 'resize'], [window, 'scroll'],
                             [canvas, 'pointerleave'], [canvas, 'pointercancel']]) {
  canvas.emit('pointermove', lake);
  assert.equal(preview.hidden, false);
  target.emit(type);
  assert.ok(preview.hidden);
}
canvas.emit('pointermove', {...lake, pointerType: 'touch'});
assert.ok(preview.hidden);
canvas.emit('pointermove', {...lake, buttons: 1});
assert.ok(preview.hidden);
assert.equal(detail.children.length, 0, 'a previous choice must not take the first Tab after a search');
// Browsers can restore the search field after pageshow, without an input event.
window.emit('pageshow');
search.value = 'sediment';
frame?.();
assert.deepEqual(ids.get('matches').children.map(li => li.children[0].href), ['../records/2.html']);
assert.equal(document.activeElement, search, 'Tab should continue from the restored search');
