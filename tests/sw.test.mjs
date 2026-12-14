import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const worker = readFileSync(new URL("../barcal/static/sw.js", import.meta.url), "utf8");
const origin = "https://barcal.example";

function loadWorker(fetch) {
  const events = {};
  const cached = new Map();
  runInNewContext(worker, {
    self: {
      location: { origin },
      addEventListener: (key, fn) => { events[key] = fn; },
    },
    caches: {
      open: async () => ({ add: request => cached.set(request.url, "fallback") }),
      match: async path => cached.get(new URL(path, origin).href),
    },
    Request: class extends Request {
      constructor(path, options) { super(new URL(path, origin), options); }
    },
    URL, Response, fetch,
  });
  const install = () => new Promise(resolve => events.install({ waitUntil: resolve }));
  function visit(path, method = "GET", mode = "navigate") {
    let answer;
    events.fetch({
      request: { url: new URL(path, origin).href, method, mode },
      respondWith: value => { answer = value; },
    });
    return answer;
  }
  return { install, visit, cached };
}

test("only cache the public offline screen and leave the API alone", async () => {
  const { install, visit, cached } = loadWorker(() => { throw new Error("offline"); });
  await install();
  assert.deepEqual([...cached.keys()], [origin + "/static/offline.html"]);
  assert.equal(await visit("/"), "fallback");
  assert.equal(visit("/api/today"), undefined);
  assert.equal(visit("/api/auth/session"), undefined);
  assert.equal(visit("/api/scan", "POST"), undefined);
  assert.equal(visit("/", "GET", "cors"), undefined);
  assert.equal(visit("https://example.net/"), undefined);
});

test("serve fresh data after recovery and never cache the response", async () => {
  let response = new Response(null, { status: 503 });
  const { install, visit, cached } = loadWorker(async () => response);
  await install();
  assert.equal(await visit("/"), "fallback");
  response = new Response("online");
  assert.equal(await visit("/"), response);
  assert.deepEqual([...cached.values()], ["fallback"]);
});
