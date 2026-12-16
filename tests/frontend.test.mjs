import assert from "node:assert/strict";
import test from "node:test";

import { createClient, request } from "../barcal/static/api.js";
import { goalProgress, portion } from "../barcal/static/nutrition.js";
import { formatMacros } from "../barcal/static/ui.js";

function setup() {
  const calls = [];
  const states = [];
  const api = createClient({
    send: (url, options) => new Promise((resolve, reject) => {
      calls.push({ url, options, resolve, reject });
    }),
    setBusy: busy => states.push(busy),
    lock: () => states.push("locked"),
  });
  api.open({ csrf: "first" });
  return { api, calls, states };
}

test("a late refresh cannot replace a saved portion", async () => {
  const { api, calls } = setup();
  const old = api.read("/api/today");
  const save = api.submit("/api/entries", { method: "POST", json: { grams: 100 } });
  assert.equal(calls[1].options.headers["X-BarCal"], "first");
  assert.equal(calls[1].options.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(calls[1].options.body), { grams: 100 });
  calls[1].resolve(Response.json({ count: 1 }));
  assert.deepEqual(await save, { count: 1 });
  calls[0].resolve(Response.json({ count: 0 }));
  assert.equal(await old, undefined);
});

test("ignore an expired response from an earlier refresh", async () => {
  const { api, calls, states } = setup();
  const old = api.read("/api/today");
  const latest = api.read("/api/today");
  calls[0].resolve(new Response(null, { status: 401 }));
  assert.equal(await old, undefined);
  assert.deepEqual(states, []);
  calls[1].resolve(Response.json({ count: 2 }));
  assert.deepEqual(await latest, { count: 2 });
});

test("a changed session or a rejected token locks the diary", async () => {
  for (const status of [401, 403]) {
    const { api, calls, states } = setup();
    const read = api.read("/api/auth/session");
    calls[0].resolve(Response.json({}, { status }));
    assert.equal(await read, undefined);
    assert.deepEqual(states, ["locked"]);
  }
  const { api, states } = setup();
  assert.equal(api.open({ csrf: "second" }), false);
  assert.deepEqual(states, ["locked"]);
});

test("skip duplicate submissions and release the form after a network error", async () => {
  const { api, calls, states } = setup();
  const save = api.submit("/api/entries", { method: "POST" });
  assert.equal(await api.submit("/api/entries", { method: "POST" }), undefined);
  assert.equal(calls.length, 1);
  calls[0].reject(new TypeError("offline"));
  await assert.rejects(save, /Проверьте подключение/);
  assert.deepEqual(states, [true, false]);
  assert.equal(api.busy, false);
});

test("an image stays binary and does not invalidate a pending diary read", async () => {
  const { api, calls } = setup();
  const read = api.read("/api/today");
  const body = new Blob(["photo"], { type: "image/png" });
  const scan = api.submit("/api/scan", { method: "POST", body });
  assert.equal(calls[1].options.body, body);
  assert.equal(calls[1].options.headers["Content-Type"], undefined);
  calls[0].resolve(Response.json({ day: "2026-06-01" }));
  calls[1].resolve(Response.json({ name: "Паста" }));
  assert.equal((await read).day, "2026-06-01");
  assert.equal((await scan).name, "Паста");
});

test("preserve conflict details and handle non-JSON gateway errors", async () => {
  await assert.rejects(request("/api/entries/x", { method: "DELETE" },
    () => Response.json({ detail: "Запись изменена" }, { status: 409 })),
    { message: "Запись изменена", status: 409 });
  await assert.rejects(request("/api/today", {}, () => new Response("Bad gateway", { status: 502 })),
    { message: "Сервер временно недоступен.", status: 502 });
});

test("scale all nutrients without changing the product", () => {
  const food = Object.freeze({ kcal: 500, protein: 8, fat: 30, carbs: 52 });
  assert.deepEqual(portion(food, 25), { kcal: 125, protein: 2, fat: 7.5, carbs: 13 });
  assert.deepEqual(portion(food, 100), food);
});

test("percent and balance agree at the displayed precision", () => {
  assert.deepEqual(goalProgress(1999.94, 2000), { percent: 99, left: 0.1 });
  assert.deepEqual(goalProgress(1999.99, 2000), { percent: 100, left: 0 });
  assert.deepEqual(goalProgress(2200, 2000), { percent: 110, left: -200 });
});

test("do not blame the network when a successful response contains HTML", async () => {
  await assert.rejects(request("/api/today", {}, () => new Response("<html>login</html>")),
    /формат ответа/);
});

test("report a timeout separately from a lost connection", async () => {
  const timeout = () => { throw new DOMException("timeout", "TimeoutError"); };
  await assert.rejects(request("/api/today", {}, timeout), /не ответил вовремя/);
});

test("keep each nutrient and its unit together on narrow screens", () => {
  const values = { protein: 9, fat: 4.5, carbs: 19.5 };
  assert.deepEqual(formatMacros(values).split(" · "), [
    "Б\u00a09\u00a0г", "Ж\u00a04,5\u00a0г", "У\u00a019,5\u00a0г",
  ]);
});
