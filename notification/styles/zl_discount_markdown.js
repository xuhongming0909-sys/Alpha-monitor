// AI-SUMMARY: zl 折价推送 Markdown 格式：调仓建议与监控事件排版
// 对应 INDEX.md §9.3 文件摘要索引

"use strict";

/**
 * zl_discount 推送 Markdown 构建（照 notification/styles/* 形态，纯函数）。
 */

function toNum(value) {
  return Number.isFinite(Number(value)) ? Number(value) : null;
}

function pctText(value, digits = 2) {
  const num = toNum(value);
  return num === null ? "--" : `${(num * 100).toFixed(digits)}%`;
}

function priceText(value) {
  const num = toNum(value);
  return num === null ? "--" : num.toFixed(2);
}

function pickText(value, fallback = "--") {
  const text = String(value ?? "").trim();
  return text || fallback;
}

function buildZlDiscountMarkdown(payload, options = {}) {
  const data = payload?.data && typeof payload.data === "object" ? payload.data : payload || {};
  const signals = data.signals || {};
  const events = Array.isArray(data.events) ? data.events : [];
  const meta = data.meta || {};
  const mode = options.mode === "event" ? "监控事件" : "月频调仓";
  const lines = [];

  lines.push(`**【zl 折价 · ${mode}】**`);
  lines.push(`时间：${pickText(payload?.updateTime, new Date().toISOString()).slice(0, 16).replace("T", " ")}`);
  lines.push(`调仓日：${signals.isRebalanceDay ? "是" : "否"}｜下次：${pickText(signals.nextRebalanceDate)}`);

  const target = Array.isArray(signals.target) ? signals.target : [];
  if (target.length) {
    lines.push("");
    lines.push(`**目标持仓 Top${target.length}**`);
    for (const row of target) {
      lines.push(
        `${pickText(row.symbol)} ${pickText(row.bondName)}｜价 ${priceText(row.price)}｜评分 ${pctText(row.score)}｜${toNum(row.qty) ?? "--"} 张`
      );
    }
  }

  const buy = Array.isArray(signals.buy) ? signals.buy : [];
  if (buy.length) {
    lines.push("");
    lines.push(`**调入（${buy.length}）**`);
    for (const row of buy) {
      lines.push(`＋${pickText(row.symbol)} ${toNum(row.qty) ?? "--"} 张 @ ${priceText(row.price)}`);
    }
  }

  const sell = Array.isArray(signals.sell) ? signals.sell : [];
  if (sell.length) {
    lines.push("");
    lines.push(`**调出（${sell.length}）**`);
    for (const row of sell) {
      lines.push(`－${pickText(row.symbol)} ${toNum(row.qty) ?? "--"} 张 @ ${priceText(row.price)}`);
    }
  }

  if (events.length) {
    lines.push("");
    lines.push(`**监控事件（${events.length}）**`);
    for (const event of events.slice(0, 20)) {
      const tag = event.type === "redeem_sell" ? "强赎卖出" : event.type === "redeem_buy_ban" ? "强赎禁买" : "到期临近";
      lines.push(`[${tag}] ${pickText(event.code)} ${pickText(event.bondName)}：${pickText(event.note, "")}`);
    }
  }

  if (Array.isArray(meta.sourceNotes) && meta.sourceNotes.length) {
    lines.push("");
    lines.push(`口径：${meta.sourceNotes[0]}`);
  }
  lines.push(`实时面板：${pickText(options.pushHtmlUrl, "")}`);
  return lines.join("\n");
}

module.exports = {
  buildZlDiscountMarkdown,
};
