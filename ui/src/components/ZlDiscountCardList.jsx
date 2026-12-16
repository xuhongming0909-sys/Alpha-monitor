// AI-SUMMARY: zl 折价面板组件（单表合并版）：摘要行+全市场折价排名一张表，信号/退出状态就地标注
// 对应 INDEX.md §9.3 文件摘要索引；风格延续 ConvertibleCardList/SimpleDataTable

import React from 'react';
import SimpleDataTable from './SimpleDataTable.jsx';
import {
  pickText,
  rowMatchesQuery,
  signedClass,
  toNumber,
} from './cardHelpers.jsx';

function priceText(value) {
  const num = toNumber(value);
  return num === null ? '--' : num.toFixed(2);
}

function scoreText(value) {
  const num = toNumber(value);
  if (num === null) return '--';
  const pct = num * 100;
  return `${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%`;
}

function yearsText(value) {
  const num = toNumber(value);
  return num === null ? '--' : num.toFixed(2);
}

function yiText(value) {
  const num = toNumber(value);
  return num === null ? '--' : num.toFixed(2);
}

function excludedText(row) {
  return row.indicatorExcluded ? <span className="muted" title={row.indicatorExcluded}>--</span> : null;
}

function ratioPctText(value) {
  // 比率类指标（偿债市值比 / 转债现金覆盖倍数）统一以百分数展示
  const num = toNumber(value);
  return num === null ? '--' : `${(num * 100).toFixed(2)}%`;
}

function pctText(value) {
  const num = toNumber(value);
  return num === null ? '--' : `${num.toFixed(2)}%`;
}

function renderSignal(row) {
  // 实时 Top10 口径：持仓=当前前十，调入/调出=与上一快照对比
  const parts = [];
  if (row.signalState === 'enter') {
    parts.push(<span key="h" className="ok-text">★持仓</span>);
    parts.push(<span key="b" className="ok-text">↑调入</span>);
  } else if (row.signalState === 'hold') {
    parts.push(<span key="h" className="ok-text">★持仓</span>);
  } else if (row.signalState === 'exit') {
    parts.push(<span key="s" className="is-down">↓调出</span>);
  }
  return parts.length ? <span className="zl-signal-tags">{parts.reduce((acc, p, i) => (i ? [...acc, ' ', p] : [p]), [])}</span> : <span className="muted">—</span>;
}
function renderExit(row) {
  // 退出状态一律以后端 exitStatus 为准（用户口径 2026-12-15：临近到期→到期，否则强赎），
  // 前端自算会把“已公告强赎 + 临近到期”的券（如金诚转债）误标为强赎
  const status = String(row.exitStatus || '').trim();
  const date = (status.match(/\d{4}-\d{2}-\d{2}/) || [])[0];
  if (status.startsWith('强赎')) {
    return <span className="risk-text">{date ? `强赎 · 末日 ${date.slice(5)}` : '强赎'}</span>;
  }
  if (status.startsWith('到期')) {
    return <span className="warn-text">{date ? `到期 · ${date}` : '到期'}</span>;
  }
  return <span className="muted">{status || '--'}</span>;
}

function updateTimeText(value) {
  const date = new Date(value);
  if (!value || Number.isNaN(date.getTime())) return '';
  return date.toLocaleString('zh-CN', {
    timeZone: 'Asia/Shanghai',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}

function renderBuyable(row) {
  const label = pickText(row.buyableLabel, '');
  if (!label) return <span className="muted">--</span>;
  return <span className={row.buyableLevel === 4 ? 'ok-text' : 'muted'}>{label}</span>;
}

const SEARCH_FIELDS = ['bondName', 'code', 'stockName', 'stockCode'];

function zlColumns(signalSets) {
  return [
    { key: 'seq', label: '序号', numeric: true, render: (row, index) => index + 1 },
    { key: 'bondName', label: '转债', render: (row) => pickText(row.bondName) },
    { key: 'code', label: '代码', render: (row) => <span className="mono">{pickText(row.code)}</span> },
    { key: 'rating', label: '评级', render: (row) => pickText(row.rating, '--') },
    { key: 'price', label: '转债价', numeric: true, render: (row) => priceText(row.price) },
    { key: 'changePercent', label: '涨跌', numeric: true, className: (row) => signedClass(row.changePercent), render: (row) => (toNumber(row.changePercent) === null ? '--' : `${row.changePercent >= 0 ? '+' : ''}${row.changePercent.toFixed(2)}%`) },
    { key: 'stockName', label: '正股', render: (row) => pickText(row.stockName) },
    { key: 'stockPrice', label: '正股价', numeric: true, render: (row) => priceText(row.stockPrice) },
    { key: 'convertPrice', label: '转股价', numeric: true, render: (row) => priceText(row.convertPrice) },
    { key: 'theoryPrice', label: '理论价', numeric: true, render: (row) => priceText(row.theoryPrice) },
    { key: 'discountScore', label: '折价率', numeric: true, className: (row) => signedClass(toNumber(row.discountScore) ?? 0), render: (row) => scoreText(row.discountScore) },
    { key: 'remainingYears', label: '剩余年限', numeric: true, render: (row) => yearsText(row.remainingYears) },
    { key: 'remainingSizeYi', label: '剩余规模(亿)', numeric: true, render: (row) => yiText(row.remainingSizeYi) },
    { key: 'stockDebtRatio', label: '资产负债率', numeric: true, render: (row) => pctText(row.stockDebtRatio) },
    { key: 'stockBroadCashYi', label: '总现金(亿)', numeric: true, render: (row) => yiText(row.stockBroadCashYi) },
    { key: 'stockRepayCashYi', label: '偿债现金(亿)', numeric: true,
      title: '总现金 − 应付职工薪酬 − max(应付账款 − 应收账款, 0)',
      render: (row) => yiText(row.stockRepayCashYi) },
    { key: 'stockNetCashAfterDebtYi', label: '清偿后现金(亿)', numeric: true,
      title: '偿债现金 − 有息负债（含一年内到期非流动负债、永续债/优先股）',
      render: (row) => yiText(row.stockNetCashAfterDebtYi) },
    { key: 'stockInterestBearingDebtYi', label: '有息负债(亿)', numeric: true, render: (row) => yiText(row.stockInterestBearingDebtYi) },
    { key: 'stockStaffSalaryPayableYi', label: '应付职工薪酬(亿)', numeric: true, render: (row) => yiText(row.stockStaffSalaryPayableYi) },
    { key: 'netCashToMarketCap', label: '清偿市值比', numeric: true,
      title: '清偿后现金 ÷ 正股总市值（市值取腾讯实时，财务为最新报告期），以百分数展示',
      render: (row) => excludedText(row) || ratioPctText(row.netCashToMarketCap) },
    { key: 'cbCashCoverage', label: '转债现金覆盖倍数', numeric: true,
      title: '偿债现金 ÷ 可转债剩余规模（每 1 元转债面值对应多少可动用现金），以百分数展示',
      render: (row) => excludedText(row) || ratioPctText(row.cbCashCoverage) },
    { key: 'combinedPercentile', label: '现金保障综合分位', numeric: true,
      title: '(清偿市值比名次+转债现金覆盖倍数名次)/2/当日正常上市可转债总数×100%，越小越靠前；前 30% 红色、后 30% 绿色',
      render: (row) => {
        if (row.indicatorExcluded) return excludedText(row);
        const value = toNumber(row.combinedPercentile);
        if (value === null) return '--';
        const cls = value <= 30 ? 'pct-top' : value >= 70 ? 'pct-bottom' : '';
        return <span className={cls}>{value.toFixed(1)}%</span>;
      } },
    { key: 'signal', label: '信号', render: (row) => renderSignal(row) },
    { key: 'exitStatus', label: '退出状态', render: renderExit },
    { key: 'buyable', label: '可买否', render: renderBuyable },
  ];
}

export default function ZlDiscountCardList({ rows = [], signals = {}, events = [], updateTime = '', searchQuery = '', loadError = '' }) {
  const visibleRows = rows.filter((row) => rowMatchesQuery(row, searchQuery, SEARCH_FIELDS));
  const signalSets = {
    buy: new Set((Array.isArray(signals?.buy) ? signals.buy : []).map((x) => String(x.symbol ?? x))),
    sell: new Set((Array.isArray(signals?.sell) ? signals.sell : []).map((x) => String(x.symbol ?? x))),
  };
  const eventsCount = Array.isArray(events) ? events.length : 0;

  if (loadError) {
    return (
      <section className="terminal-panel loading-panel">
        <p className="eyebrow">ZL DISCOUNT</p>
        <p className="muted">数据加载失败：{loadError}</p>
      </section>
    );
  }

  return (
    <>
    <section className="terminal-panel main-table-panel">
      <div className="panel-head compact-head">
        <div>
          <p className="eyebrow">ZL DISCOUNT</p>
          <h2>zl 折价（{visibleRows.length} 只）</h2>
        </div>
        <div className="zl-signals-bar compact">
          {eventsCount > 0 && <span className="risk-text">风险事件 {eventsCount}</span>}
          <span className="mono muted">{updateTimeText(updateTime)}</span>
        </div>
      </div>
      <SimpleDataTable
        bare
        columns={zlColumns(signalSets)}
        rows={visibleRows}
        emptyText="暂无数据"
      />
    </section>
    <p className="muted zl-footnote">
        口径：总现金=货币资金+流动/非流动金融资产；偿债现金=总现金−应付职工薪酬−max(应付账款−应收账款,0)；清偿后现金=偿债现金−有息负债；清偿市值比=清偿后现金÷正股总市值；转债现金覆盖倍数=偿债现金÷可转债剩余规模；现金保障综合分位=(两项名次相加)/2/当日正常上市可转债总数×100%（越小越靠前，前 30% 红、后 30% 绿）；已公告强赎券理论价值=max(转股价值,强赎价)；金融行业（银行/保险/证券等）不适用已剔除（财务为最新报告期，市值/规模为实时）
    </p>
    </>
  );
}
