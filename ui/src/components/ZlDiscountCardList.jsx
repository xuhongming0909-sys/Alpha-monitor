// AI-SUMMARY: zl 折价面板组件（单表合并版）：摘要行+全市场折价排名一张表，信号/退出状态就地标注
// 对应 INDEX.md §9.3 文件摘要索引；风格延续 ConvertibleCardList/SimpleDataTable

import React from 'react';
import SimpleDataTable from './SimpleDataTable.jsx';
import {
  formatDate,
  formatNumber,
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

function renderSignal(row, signalSets) {
  const parts = [];
  if (row.heldQty > 0) parts.push(<span key="h" className="ok-text">★持仓</span>);
  else if (row.inTarget) parts.push(<span key="t" className="ok-text">★Top10</span>);
  if (signalSets.buy.has(String(row.code))) parts.push(<span key="b" className="ok-text">↑调入</span>);
  if (signalSets.sell.has(String(row.code))) parts.push(<span key="s" className="is-down">↓调出</span>);
  return parts.length ? <span className="zl-signal-tags">{parts.reduce((acc, p, i) => (i ? [...acc, ' ', p] : [p]), [])}</span> : <span className="muted">—</span>;
}

function renderExit(row) {
  const redeemActive = row.redeemActive || String(row.forceRedeemStatus || '').startsWith('已公告强赎');
  if (redeemActive) {
    const lastTrade = pickText(row.redeemLastTradeDate, '');
    return <span className="risk-text">强赎{lastTrade ? ` · 末日 ${lastTrade.slice(5)}` : ''}</span>;
  }
  const days = toNumber(row.remainingDays);
  if (days !== null && days <= 30) {
    return <span className="warn-text">到期 · {formatDate(row.maturityDate)}</span>;
  }
  return <span className="muted">正常</span>;
}

function renderBuyable(row) {
  if (row.buyable) return <span className="ok-text">可买</span>;
  return <span className="muted">{pickText(row.buyableReason, '否')}</span>;
}

const SEARCH_FIELDS = ['bondName', 'code', 'stockName', 'stockCode'];

function zlColumns(signalSets) {
  return [
    { key: 'rank', label: '排名', numeric: true, render: (row) => row.rank ?? '--' },
    { key: 'bondName', label: '转债', render: (row) => pickText(row.bondName) },
    { key: 'code', label: '代码', render: (row) => <span className="mono">{pickText(row.code)}</span> },
    { key: 'price', label: '转债价', numeric: true, render: (row) => priceText(row.price) },
    { key: 'changePercent', label: '涨跌', numeric: true, className: (row) => signedClass(row.changePercent), render: (row) => (toNumber(row.changePercent) === null ? '--' : `${row.changePercent >= 0 ? '+' : ''}${row.changePercent.toFixed(2)}%`) },
    { key: 'stockName', label: '正股', render: (row) => pickText(row.stockName) },
    { key: 'stockPrice', label: '正股价', numeric: true, render: (row) => priceText(row.stockPrice) },
    { key: 'convertPrice', label: '转股价', numeric: true, render: (row) => priceText(row.convertPrice) },
    { key: 'theoryPrice', label: '理论价', numeric: true, render: (row) => priceText(row.theoryPrice) },
    { key: 'discountScore', label: '折价率', numeric: true, className: (row) => signedClass(toNumber(row.discountScore) ?? 0), render: (row) => scoreText(row.discountScore) },
    { key: 'signal', label: '信号', render: (row) => renderSignal(row, signalSets) },
    { key: 'exitStatus', label: '退出状态', render: renderExit },
    { key: 'buyable', label: '可买否', render: renderBuyable },
  ];
}

export default function ZlDiscountCardList({ rows = [], signals = {}, updateTime = '', searchQuery = '', loadError = '' }) {
  const visibleRows = rows.filter((row) => rowMatchesQuery(row, searchQuery, SEARCH_FIELDS));
  const signalSets = {
    buy: new Set((Array.isArray(signals?.buy) ? signals.buy : []).map((x) => String(x.symbol ?? x))),
    sell: new Set((Array.isArray(signals?.sell) ? signals.sell : []).map((x) => String(x.symbol ?? x))),
  };
  const eventsCount = rows.filter((r) => r.redeemActive || (toNumber(r.remainingDays) !== null && toNumber(r.remainingDays) <= 30)).length;

  if (loadError) {
    return (
      <section className="terminal-panel loading-panel">
        <p className="eyebrow">ZL DISCOUNT</p>
        <p className="muted">数据加载失败：{loadError}</p>
      </section>
    );
  }

  return (
    <section className="terminal-panel main-table-panel">
      <div className="panel-head compact-head">
        <div>
          <p className="eyebrow">ZL DISCOUNT</p>
          <h2>zl 折价（{visibleRows.length} 只）</h2>
        </div>
        <div className="zl-signals-bar compact">
          <span>调仓日：<strong>{signals?.isRebalanceDay ? '是' : '否'}</strong></span>
          <span>下次：<strong>{pickText(signals?.nextRebalanceDate, '--')}</strong></span>
          <span>现金：<strong className="mono">{formatNumber(signals?.cashYuan)}</strong> 元</span>
          {eventsCount > 0 && <span className="risk-text">风险事件 {eventsCount}</span>}
          <span className="mono muted">{updateTime ? updateTime.slice(5, 16).replace('T', ' ') : ''}</span>
        </div>
      </div>
      <SimpleDataTable
        columns={zlColumns(signalSets)}
        rows={visibleRows}
        emptyText="暂无数据"
      />
    </section>
  );
}
