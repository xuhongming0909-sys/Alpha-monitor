// AI-SUMMARY: zl 折价 Node 适配器：Python 计算结果整形为 API 响应
// 对应 INDEX.md §9.3 文件摘要索引

"use strict";

/**
 * zl_discount Node 适配器。
 * 业务计算全部在 strategy/zl_discount/service.py（Python）完成，
 * 本层只做结果整形与缺省值兜底，不重复计算。
 */

function toNum(value) {
  return Number.isFinite(Number(value)) ? Number(value) : null;
}

function normalizeZlDiscountPayload(result) {
  if (!result || typeof result !== "object") {
    return { rows: [], signals: {}, events: [], meta: {}, updateTime: null, success: false, error: "invalid_payload" };
  }
  const data = result.data && typeof result.data === "object" ? result.data : {};
  return {
    rows: Array.isArray(data.rows) ? data.rows : [],
    signals: data.signals && typeof data.signals === "object" ? data.signals : {},
    events: Array.isArray(data.events) ? data.events : [],
    meta: data.meta && typeof data.meta === "object" ? data.meta : {},
    updateTime: result.updateTime || null,
    source: result.source || null,
    tradeDate: result.tradeDate || null,
    success: result.success !== false,
    error: result.error || null,
  };
}

/** 信号区块摘要（推送与 UI 头部共用）：目标持仓数/调入/调出/事件数。 */
function buildZlSignalsSummary(payload) {
  const panel = normalizeZlDiscountPayload(payload);
  const signals = panel.signals || {};
  return {
    isRebalanceDay: signals.isRebalanceDay === true,
    nextRebalanceDate: signals.nextRebalanceDate || null,
    targetCount: Array.isArray(signals.target) ? signals.target.length : 0,
    buyCount: Array.isArray(signals.buy) ? signals.buy.length : 0,
    sellCount: Array.isArray(signals.sell) ? signals.sell.length : 0,
    eventCount: panel.events.length,
    cashYuan: toNum(signals.cashYuan),
  };
}

module.exports = {
  normalizeZlDiscountPayload,
  buildZlSignalsSummary,
};
