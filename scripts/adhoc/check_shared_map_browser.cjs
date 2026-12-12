// Exercise the shared viewer in the real 3,220-point HabitatMech pilot (#1427,
// 2026-12-12). Inputs: HabitatMech's built pages/ and phone|desktop. Output:
// Chrome history, focus, palette and touch results with exact file/transfer hashes.
// Uses the CLAW checkout's viewer JS/CSS and HabitatMech's unchanged local site.
"use strict";
const assert = require("node:assert/strict");
const {createHash} = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const assetDirectory = path.resolve(__dirname, "../../src/kg_microbe_embeddings/viewer");
const prefix = "/HabitatMech/pages/";
const digest = bytes => createHash("sha256").update(bytes).digest("hex");
const types = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json"};

async function run() {
  const [pages, device] = process.argv.slice(2);
  assert.ok(pages && ["desktop", "phone"].includes(device), "Supply HabitatMech pages/ and phone|desktop");
  const root = path.resolve(pages);
  const assets = JSON.parse(fs.readFileSync(path.join(assetDirectory, "release.json"))).files;
  for (const [name, hash] of Object.entries(assets)) {
    assert.equal(digest(fs.readFileSync(path.join(assetDirectory, name))), hash);
  }
  const points = fs.readFileSync(path.join(root, "text-map-source/points.json"));
  const index = JSON.parse(fs.readFileSync(path.join(root, "text-map/index.json")));
  const pointHash = digest(points);
  assert.equal(JSON.parse(points).length, 3220);
  assert.equal(index.sets.find(set => set.id === index.default_set).sha256, pointHash);
  let pointRequests = 0;
  const server = http.createServer((req, res) => {
    const pathname = decodeURIComponent(new URL(req.url, "http://localhost").pathname);
    if (!pathname.startsWith(prefix)) return res.writeHead(404).end();
    let relative = pathname.slice(prefix.length);
    if (relative.endsWith("/")) relative += "index.html";
    const file = path.resolve(root, relative);
    if (!file.startsWith(root + path.sep)) return res.writeHead(404).end();
    const name = relative.slice("text-map/".length);
    const source = relative.startsWith("text-map/") && Object.hasOwn(assets, name) ? path.join(assetDirectory, name) : file;
    if (!fs.existsSync(source) || !fs.statSync(source).isFile()) return res.writeHead(404).end();
    if (relative === "text-map-source/points.json") pointRequests++;
    res.writeHead(200, {"Content-Type": types[path.extname(source)] || "application/octet-stream", "Cache-Control": "no-store"});
    fs.createReadStream(source).pipe(res);
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  let browser;
  try {
    browser = await chromium.launch({executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined});
    const phone = device === "phone";
    const page = await browser.newPage({viewport: phone ? {width: 390, height: 844} : {width: 1280, height: 850},
      isMobile: phone, hasTouch: phone, serviceWorkers: "block", colorScheme: "dark"});
    await page.addInitScript(() => {
      const original = crypto.subtle.digest.bind(crypto.subtle);
      window.mapDigestSizes = [];
      crypto.subtle.digest = (algorithm, bytes) => {
        window.mapDigestSizes.push(bytes.byteLength);
        return original(algorithm, bytes);
      };
      const fill = CanvasRenderingContext2D.prototype.fill;
      window.mapFillColors = new Set();
      CanvasRenderingContext2D.prototype.fill = function (...args) {
        if (this.canvas.hasAttribute("data-map-canvas")) window.mapFillColors.add(this.fillStyle);
        return fill.apply(this, args);
      };
    });
    await page.goto("http://127.0.0.1:" + server.address().port + prefix + "text-map/");
    const status = page.locator("[data-map-status]");
    await status.filter({hasText: "3,220 matching records"}).waitFor();
    assert.equal(pointRequests, 1);
    const digests = () => page.evaluate(size => window.mapDigestSizes.filter(value => value === size).length, points.length);
    assert.equal(await digests(), 1);
    const search = page.getByRole("searchbox", {name: "Search map records"});
    await search.fill("lake");
    await status.filter({hasText: "38 matching records"}).waitFor();
    const next = page.getByRole("button", {name: "Next", exact: true});
    const previous = page.getByRole("button", {name: "Previous", exact: true});
    await next.focus(); await page.keyboard.press("Enter");
    assert.equal(await previous.evaluate(el => document.activeElement === el), true);
    await previous.press("Enter");
    assert.equal(await next.evaluate(el => document.activeElement === el), true);
    await next.press("Enter");
    await status.filter({hasText: "Showing 21–38"}).waitFor();
    await page.getByRole("link", {name: "Search this map"}).click();
    await page.waitForURL(url => url.hash === "#map-search");
    await page.goBack();
    await page.goForward();
    await status.filter({hasText: "Showing 21–38"}).waitFor();
    assert.equal(pointRequests, 1);
    assert.equal(await digests(), 1);
    const canvas = page.locator("[data-map-canvas]");
    assert.equal(await canvas.evaluate(el => getComputedStyle(el).touchAction), "auto");
    let scale = 1;
    if (phone) {
      await canvas.scrollIntoViewIfNeeded();
      const box = await canvas.boundingBox();
      const session = await page.context().newCDPSession(page);
      await session.send("Input.synthesizePinchGesture", {x: box.x + box.width / 2, y: box.y + box.height / 2,
        scaleFactor: 1.5, gestureSourceType: "touch"});
      await page.waitForFunction(() => visualViewport.scale > 1.1);
      scale = await page.evaluate(() => visualViewport.scale);
    }
    await page.evaluate(() => window.mapFillColors.clear());
    await page.emulateMedia({forcedColors: "active", colorScheme: "dark"});
    await page.waitForFunction(() => window.mapFillColors.size >= 2);
    const colors = await canvas.evaluate(el => {
      const css = getComputedStyle(el);
      const ctx = document.createElement("canvas").getContext("2d");
      function normalized(color) {ctx.fillStyle = color; return ctx.fillStyle;}
      return {active: normalized(css.color), muted: normalized(css.borderTopColor), shadow: css.boxShadow,
        drawn: [...window.mapFillColors]};
    });
    assert.notEqual(colors.active, colors.muted);
    assert.equal(colors.shadow, "none");
    assert.deepEqual(new Set(colors.drawn), new Set([colors.active, colors.muted]));
    console.log(JSON.stringify({device, browser: browser.version(), points: 3220, pointHash, assets, pointRequests,
      pointDigestCalls: await digests(), hashNavigationRetained: "21–38 of 38", scale, ...colors}));
  } finally {
    try { await browser?.close(); }
    finally { await new Promise(resolve => server.close(resolve)); }
  }
}
run().catch(error => {console.error(error); process.exitCode = 1;});
