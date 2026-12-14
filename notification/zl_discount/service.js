// AI-SUMMARY: zl 折价推送：调仓与事件推送独立逻辑
// 对应 INDEX.md §9.3 文件摘要索引

"use strict";

/**
 * zl_discount 推送服务（照 notification/cb_arbitrage/service.js 形态，依赖注入）。
 * 仅负责推送时机判断与发送，不计算策略、不抓数据。
 */

function readRootPayload(result) {
  if (!result || typeof result !== "object") return {};
  return result.data && typeof result.data === "object" ? result.data : result;
}

function createZlDiscountPushService(options = {}) {
  const getConfig = typeof options.getConfig === "function" ? options.getConfig : () => ({ enabled: false, times: [] });
  const runtimeStore = options.runtimeStore;
  const getDataset = options.getDataset;
  const sendMarkdown = options.sendMarkdown;
  const buildMarkdown = options.buildMarkdown;
  const getShanghaiParts = options.getShanghaiParts;
  const parsePushMinutes = options.parsePushMinutes;
  const isTradingWeekday = typeof options.isTradingWeekday === "function" ? options.isTradingWeekday : () => true;
  const isDeliveryAvailable = typeof options.isDeliveryAvailable === "function" ? options.isDeliveryAvailable : () => true;
  const nowIso = typeof options.nowIso === "function" ? options.nowIso : () => new Date().toISOString();
  const logInfo = options.logInfo || ((message) => console.info(message));
  const logError = options.logError || ((scope, error) => console.error(scope, error));

  async function readPayload() {
    const result = await getDataset("zlDiscount");
    if (!result || result.success === false) {
      throw new Error(result?.error || "zl_discount_dataset_unavailable");
    }
    const payload = readRootPayload(result);
    return {
      data: payload,
      updateTime: result?.updateTime || payload?.updateTime || null,
    };
  }

  async function pushNow() {
    const payload = await readPayload();
    const signals = payload.data?.signals || {};
    const events = Array.isArray(payload.data?.events) ? payload.data.events : [];
    const hasContent = (signals.target || []).length || (signals.buy || []).length
      || (signals.sell || []).length || events.length;
    if (!hasContent) {
      return { success: false, skipped: true, reason: "empty_zl_discount_signals" };
    }
    if (!isDeliveryAvailable()) {
      return { success: true, skipped: true, reason: "delivery_not_configured" };
    }

    const attemptAt = nowIso();
    runtimeStore.setAttempt(attemptAt);
    runtimeStore.save();
    try {
      const markdown = buildMarkdown(payload, { mode: "scheduled" });
      await sendMarkdown(markdown);
      runtimeStore.setSuccess(attemptAt);
      runtimeStore.save();
      return { success: true, skipped: false, attemptAt };
    } catch (error) {
      runtimeStore.setError(attemptAt, error?.message || error);
      runtimeStore.save();
      throw error;
    }
  }

  async function runIfNeeded() {
    const config = getConfig();
    if (!config.enabled) return;
    if (config.tradingDaysOnly !== false && !isTradingWeekday()) return;

    const sh = getShanghaiParts();
    const scheduleTimes = runtimeStore.normalizePushTimes(config.times);
    if (!scheduleTimes.length) return;

    const sanitized = runtimeStore.sanitizeScheduledPushRecord(sh.date, scheduleTimes);
    const sentTimes = sanitized.times.slice();
    const nowMinutes = sh.hour * 60 + sh.minute;
    if (sanitized.changed) {
      runtimeStore.save();
      logInfo(`[push][zl_discount] sanitized dirty records date=${sh.date} kept=${sentTimes.join(",") || "none"}`);
    }

    for (const timeText of scheduleTimes) {
      const targetMinutes = parsePushMinutes(timeText);
      if (targetMinutes === null) continue;
      if (nowMinutes < targetMinutes) {
        logInfo(`[push][zl_discount] slot=${timeText} date=${sh.date} skipped=not_due_yet`);
        continue;
      }
      if (sentTimes.includes(timeText)) {
        logInfo(`[push][zl_discount] slot=${timeText} date=${sh.date} skipped=already_sent`);
        continue;
      }

      logInfo(`[push][zl_discount] slot=${timeText} date=${sh.date} action=attempt`);
      try {
        const result = await pushNow();
        if (result?.skipped) {
          logInfo(`[push][zl_discount] slot=${timeText} date=${sh.date} skipped=${result.reason || "empty"}`);
          continue;
        }
        sentTimes.push(timeText);
        runtimeStore.setPushRecord(sh.date, sentTimes);
        runtimeStore.save();
        logInfo(`[push][zl_discount] slot=${timeText} date=${sh.date} action=success`);
      } catch (error) {
        logInfo(`[push][zl_discount] slot=${timeText} date=${sh.date} action=failed error=${error?.message || error}`);
        logError("[push][zl_discount] schedule failed:", error?.message || error);
      }
    }
  }

  return {
    readPayload,
    pushNow,
    runIfNeeded,
  };
}

module.exports = {
  createZlDiscountPushService,
};
