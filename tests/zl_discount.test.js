// AI-SUMMARY: zl 折价测试：Node 适配器、推送 Markdown 与推送服务调度
// 对应 INDEX.md §9.8 测试索引

const test = require("node:test");
const assert = require("node:assert/strict");
const {
  normalizeZlDiscountPayload,
  buildZlSignalsSummary,
} = require("../strategy/zl_discount/service");
const {
  buildZlDiscountMarkdown,
} = require("../notification/styles/zl_discount_markdown");
const {
  createZlDiscountPushService,
} = require("../notification/zl_discount/service");

function makePayload(overrides = {}) {
  return {
    success: true,
    updateTime: "2026-12-15T14:55:00+08:00",
    source: "test",
    tradeDate: "2026-12-15",
    data: {
      rows: [
        { code: "110001", bondName: "测试转债", price: 105, theoryPrice: 110, discountScore: 0.0476, rank: 1, buyable: true },
      ],
      signals: {
        isRebalanceDay: true,
        nextRebalanceDate: "2026-12-31",
        target: [{ symbol: "110001", bondName: "测试转债", price: 105, score: 0.0476, qty: 90, budgetYuan: 9950 }],
        buy: [{ symbol: "110001", qty: 90, price: 105 }],
        sell: [],
        skipped: [],
        cashYuan: 616.79,
      },
      events: [
        { type: "redeem_sell", code: "123090", bondName: "三诺转债", date: "2026-12-15", note: "强赎卖出窗" },
      ],
      meta: { model: "zl_mc_paper", sourceNotes: ["理论价=GBM 蒙特卡洛"] },
      ...overrides,
    },
  };
}

test("normalizeZlDiscountPayload shapes rows/signals/events/meta", () => {
  const panel = normalizeZlDiscountPayload(makePayload());
  assert.equal(panel.rows.length, 1);
  assert.equal(panel.signals.isRebalanceDay, true);
  assert.equal(panel.events.length, 1);
  assert.equal(panel.meta.model, "zl_mc_paper");
  assert.equal(panel.tradeDate, "2026-12-15");
});

test("normalizeZlDiscountPayload survives invalid input", () => {
  const panel = normalizeZlDiscountPayload(null);
  assert.deepEqual(panel.rows, []);
  assert.equal(panel.success, false);
});

test("buildZlSignalsSummary counts target/buy/sell/events", () => {
  const summary = buildZlSignalsSummary(makePayload());
  assert.equal(summary.targetCount, 1);
  assert.equal(summary.buyCount, 1);
  assert.equal(summary.sellCount, 0);
  assert.equal(summary.eventCount, 1);
  assert.equal(summary.isRebalanceDay, true);
});

test("buildZlDiscountMarkdown renders target, buy and events", () => {
  const markdown = buildZlDiscountMarkdown(makePayload(), { pushHtmlUrl: "http://example.com" });
  assert.match(markdown, /zl 折价/);
  assert.match(markdown, /目标持仓 Top1/);
  assert.match(markdown, /110001/);
  assert.match(markdown, /调入（1）/);
  assert.match(markdown, /强赎卖出/);
  assert.match(markdown, /实时面板：http:\/\/example\.com/);
});

function makeRuntimeStore() {
  const records = {};
  return {
    normalizePushTimes: (times) => (Array.isArray(times) ? times.map((t) => String(t)) : []),
    sanitizeScheduledPushRecord: (dateText, scheduleTimes) => ({ times: records[dateText] || [], changed: false }),
    setPushRecord: (dateText, times) => { records[dateText] = [...times]; },
    setAttempt: () => {},
    setSuccess: () => {},
    setError: () => {},
    save: () => {},
  };
}

test("push service sends markdown on scheduled slot", async () => {
  const sent = [];
  const service = createZlDiscountPushService({
    getConfig: () => ({ enabled: true, times: ["14:55"], tradingDaysOnly: true }),
    runtimeStore: makeRuntimeStore(),
    getDataset: async () => makePayload(),
    sendMarkdown: async (markdown) => { sent.push(markdown); },
    buildMarkdown: (payload) => buildZlDiscountMarkdown(payload, {}),
    getShanghaiParts: () => ({ date: "2026-12-15", hour: 15, minute: 0 }),
    parsePushMinutes: (text) => {
      const [h, m] = String(text).split(":").map(Number);
      return h * 60 + m;
    },
    isTradingWeekday: () => true,
    isDeliveryAvailable: () => true,
    nowIso: () => "2026-12-15T15:00:00+08:00",
  });
  await service.runIfNeeded();
  assert.equal(sent.length, 1);
  assert.match(sent[0], /目标持仓/);
});

test("push service skips when disabled", async () => {
  const sent = [];
  const service = createZlDiscountPushService({
    getConfig: () => ({ enabled: false, times: ["14:55"], tradingDaysOnly: true }),
    runtimeStore: makeRuntimeStore(),
    getDataset: async () => makePayload(),
    sendMarkdown: async (markdown) => { sent.push(markdown); },
    buildMarkdown: (payload) => buildZlDiscountMarkdown(payload, {}),
    getShanghaiParts: () => ({ date: "2026-12-15", hour: 15, minute: 0 }),
    parsePushMinutes: () => 895,
    isTradingWeekday: () => true,
    isDeliveryAvailable: () => true,
    nowIso: () => "2026-12-15T15:00:00+08:00",
  });
  await service.runIfNeeded();
  assert.equal(sent.length, 0);
});

test("push service skips empty signals", async () => {
  const emptyPayload = makePayload({
    signals: { isRebalanceDay: false, target: [], buy: [], sell: [], skipped: [] },
    events: [],
  });
  const service = createZlDiscountPushService({
    getConfig: () => ({ enabled: true, times: ["14:55"], tradingDaysOnly: true }),
    runtimeStore: makeRuntimeStore(),
    getDataset: async () => emptyPayload,
    sendMarkdown: async () => { throw new Error("should not send"); },
    buildMarkdown: (payload) => buildZlDiscountMarkdown(payload, {}),
    getShanghaiParts: () => ({ date: "2026-12-15", hour: 15, minute: 0 }),
    parsePushMinutes: () => 895,
    isTradingWeekday: () => true,
    isDeliveryAvailable: () => true,
    nowIso: () => "2026-12-15T15:00:00+08:00",
  });
  const result = await service.pushNow();
  assert.equal(result.skipped, true);
  assert.equal(result.reason, "empty_zl_discount_signals");
});
