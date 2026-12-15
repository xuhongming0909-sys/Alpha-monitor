// AI-SUMMARY: zl 折价面板组件：策略信号区块与全市场折价排名表格
// 对应 INDEX.md §9.3 文件摘要索引

import React from 'react';
import SimpleDataTable from './SimpleDataTable.jsx';
import {
  EmptyState,
  SectionPanel,
  formatDate,
  formatNumber,
  formatPercent,
  pickText,
  rowMatchesQuery,
  signedClass,
  toNumber,
} from './cardHelpers.jsx';

function pctFromScore(value) {
  const num = toNumber(value);
  return num === null ? null : num * 100;
}

function renderScore(row) {
  const pct = pctFromScore(row.discountScore);
  return pct === null ? '--' : `${pct.toFixed(2)}%`;
}

function renderBuyable(row) {
  if (row.buyable) return <span className="ok-text">可买</span>;
  return <span className="muted">{pickText(row.buyableReason, '不可买')}</span>;
}

function renderRedeemStatus(row) {
  if (row.redeemActive) return <span className="warn-text">已公告强赎</span>;
  return pickText(row.forceRedeemStatus, '未触发');
}

const SEARCH_FIELDS = ['bondName', 'code', 'stockName', 'stockCode'];

function marketColumns() {
  return [
    { key: 'rank', label: '排名', numeric: true, render: (row) => row.rank ?? '--' },
    { key: 'bondName', label: '转债', render: (row) => pickText(row.bondName) },
    { key: 'code', label: '代码', render: (row) => <span className="mono">{pickText(row.code)}</span> },
    { key: 'price', label: '转债价', numeric: true, render: (row) => formatNumber(row.price) },
    { key: 'changePercent', label: '涨跌', numeric: true, className: (row) => signedClass(row.changePercent), render: (row) => formatPercent(row.changePercent) },
    { key: 'stockName', label: '正股', render: (row) => pickText(row.stockName) },
    { key: 'stockPrice', label: '正股价', numeric: true, render: (row) => formatNumber(row.stockPrice) },
    { key: 'convertPrice', label: '转股价', numeric: true, render: (row) => formatNumber(row.convertPrice) },
    { key: 'theoryPrice', label: '理论价', numeric: true, render: (row) => formatNumber(row.theoryPrice) },
    { key: 'discountScore', label: '折价率(评分)', numeric: true, className: (row) => signedClass(pctFromScore(row.discountScore)), render: (row) => renderScore(row) },
    { key: 'forceRedeemStatus', label: '强赎状态', render: (row) => renderRedeemStatus(row) },
    { key: 'maturityDate', label: '到期日', render: (row) => formatDate(row.maturityDate) },
    { key: 'buyable', label: '可买否', render: (row) => renderBuyable(row) },
  ];
}

function targetColumns() {
  return [
    { key: 'symbol', label: '代码', render: (row) => <span className="mono">{pickText(row.symbol)}</span> },
    { key: 'bondName', label: '转债', render: (row) => pickText(row.bondName) },
    { key: 'price', label: '现价', numeric: true, render: (row) => formatNumber(row.price) },
    { key: 'score', label: '评分', numeric: true, className: (row) => signedClass(pctFromScore(row.score)), render: (row) => {
      const pct = pctFromScore(row.score);
      return pct === null ? '--' : `${pct.toFixed(2)}%`;
    } },
    { key: 'qty', label: '建议张数', numeric: true, render: (row) => formatNumber(row.qty) },
    { key: 'budgetYuan', label: '格预算(元)', numeric: true, render: (row) => formatNumber(row.budgetYuan) },
  ];
}

function buildSideText(items, prefix) {
  if (!items.length) return '无';
  return items.map((item) => `${prefix}${pickText(item.symbol)}${item.qty ? `×${item.qty}` : ''}`).join('、');
}

function SignalsPanel({ signals, events, meta, updateTime }) {
  const target = Array.isArray(signals?.target) ? signals.target : [];
  const buy = Array.isArray(signals?.buy) ? signals.buy : [];
  const sell = Array.isArray(signals?.sell) ? signals.sell : [];
  const eventList = Array.isArray(events) ? events : [];

  return (
    <SectionPanel
      eyebrow="ZL STRATEGY"
      title="月频调仓信号"
      count={`${pickText(signals?.nextRebalanceDate, '--')} 前有效`}
    >
      <div className="zl-signals-bar">
        <span>调仓日：<strong>{signals?.isRebalanceDay ? '是' : '否'}</strong></span>
        <span>调入：{buildSideText(buy, '＋')}</span>
        <span>调出：{buildSideText(sell, '－')}</span>
        <span className="mono muted">现金 {formatNumber(signals?.cashYuan)} 元</span>
        <span className="mono muted">数据 {pickText(updateTime, '--')}</span>
      </div>
      {target.length ? (
        <SimpleDataTable
          eyebrow="TARGET TOP10"
          title="目标持仓"
          columns={targetColumns()}
          rows={target}
          count={`${target.length} 只`}
        />
      ) : (
        <EmptyState text="暂无目标持仓（等待评分数据）" />
      )}
      {eventList.length ? (
        <div className="zl-events-block">
          <p className="eyebrow">MONITOR EVENTS</p>
          <h3>监控事件（{eventList.length}）</h3>
          {eventList.slice(0, 20).map((event) => (
            <div key={`${event.type}-${event.code}`} className="best-item">
              <span className={`today-stage ${event.type === 'redeem_sell' ? 'is-down' : event.type === 'redeem_buy_ban' ? 'is-up' : 'is-flat'}`}>
                {event.type === 'redeem_sell' ? '强赎卖出' : event.type === 'redeem_buy_ban' ? '强赎禁买' : '到期临近'}
              </span>
              <span className="best-name">{pickText(event.bondName)} <span className="mono muted">{pickText(event.code)}</span></span>
              <span className="best-metric mono">{formatDate(event.date)}</span>
              <span className="best-value">{pickText(event.note, '')}</span>
            </div>
          ))}
        </div>
      ) : (
        <EmptyState text="暂无强赎/到期监控事件" />
      )}
      {meta?.sourceNotes?.length ? (
        <p className="zl-source-note muted">口径：{meta.sourceNotes.join('；')}</p>
      ) : null}
    </SectionPanel>
  );
}

export default function ZlDiscountCardList({ rows = [], signals = {}, events = [], meta = {}, updateTime = '', searchQuery = '', loadError = '' }) {
  const visibleRows = rows.filter((row) => rowMatchesQuery(row, searchQuery, SEARCH_FIELDS));
  if (loadError) {
    return (
      <section className="terminal-panel loading-panel">
        <p className="eyebrow">ZL DISCOUNT</p>
        <h2>数据加载失败</h2>
        <p className="error-strip">zl 折价接口异常：{loadError}。可能是大包传输中断或抓取失败，请点击右上角「刷新」重试；持续失败请查看服务日志。</p>
      </section>
    );
  }
  return (
    <div>
      <SignalsPanel signals={signals} events={events} meta={meta} updateTime={updateTime} />
      <SimpleDataTable
        eyebrow="ZL DISCOUNT MARKET"
        title="全市场 zl 折价面板"
        columns={marketColumns()}
        rows={visibleRows}
        count={`${visibleRows.length} 只`}
        emptyText="暂无数据（评分数据未就绪或抓取失败，请点刷新重试）"
      />
    </div>
  );
}
