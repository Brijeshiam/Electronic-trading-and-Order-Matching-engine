const state = {
  symbols: [],
  symbol: "ABC",
  traderId: localStorage.getItem("pyexchange.traderId") || "trader-1",
  theme: localStorage.getItem("pyexchange.theme") || "daylight",
  side: "BUY",
  orderType: "LIMIT",
  activeTab: "OPEN",
  bookView: "BOTH",
  book: null,
  quote: null,
  trades: [],
  orders: [],
  timer: null,
  fetchSeq: 0,
  busySubmit: false,
  busySeed: false,
  busyCancelAll: false,
  chartPoints: [],
  hoverIdx: null,
};

const el = {
  symbolSwitcher: document.getElementById("symbol-switcher"),
  tickerLast: document.getElementById("ticker-last"),
  tickerBid: document.getElementById("ticker-bid"),
  tickerAsk: document.getElementById("ticker-ask"),
  tickerSpread: document.getElementById("ticker-spread"),
  tickerVolume: document.getElementById("ticker-volume"),
  themeSelect: document.getElementById("theme-select"),
  traderSelect: document.getElementById("trader-select"),
  traderCustomInput: document.getElementById("trader-custom-input"),
  seedBookBtn: document.getElementById("seed-book-btn"),
  connBadge: document.getElementById("conn-badge"),
  connText: document.getElementById("conn-text"),
  liveCheckbox: document.getElementById("live-checkbox"),
  chartTitle: document.getElementById("chart-title"),
  chartSpec: document.getElementById("chart-spec"),
  chartHoverReadout: document.getElementById("chart-hover-readout"),
  priceChart: document.getElementById("price-chart"),
  chartEmpty: document.getElementById("chart-empty"),
  chartEmptySym: document.getElementById("chart-empty-sym"),
  bookSeq: document.getElementById("book-seq"),
  bookLadderView: document.getElementById("book-ladder-view"),
  tapeView: document.getElementById("tape-view"),
  asksList: document.getElementById("asks-list"),
  bidsList: document.getElementById("bids-list"),
  midPriceLabel: document.getElementById("mid-price-label"),
  spreadBarLabel: document.getElementById("spread-bar-label"),
  tapeList: document.getElementById("tape-list"),
  btnSideBuy: document.getElementById("btn-side-buy"),
  btnSideSell: document.getElementById("btn-side-sell"),
  btnTypeLimit: document.getElementById("btn-type-limit"),
  btnTypeMarket: document.getElementById("btn-type-market"),
  tifBadge: document.getElementById("tif-badge"),
  ticketPriceGroup: document.getElementById("ticket-price-group"),
  inputPriceTicks: document.getElementById("input-price-ticks"),
  priceDecimalReadout: document.getElementById("price-decimal-readout"),
  priceMinusBtn: document.getElementById("price-minus-btn"),
  pricePlusBtn: document.getElementById("price-plus-btn"),
  qBid: document.getElementById("q-bid"),
  qMid: document.getElementById("q-mid"),
  qAsk: document.getElementById("q-ask"),
  inputQty: document.getElementById("input-qty"),
  inputIdem: document.getElementById("input-idem"),
  btnGenIdem: document.getElementById("btn-gen-idem"),
  estAvgFill: document.getElementById("est-avg-fill"),
  estImmFill: document.getElementById("est-imm-fill"),
  estRestQty: document.getElementById("est-rest-qty"),
  estNotional: document.getElementById("est-notional"),
  btnSubmitOrder: document.getElementById("btn-submit-order"),
  ticketForm: document.getElementById("ticket-form"),
  blotterTrader: document.getElementById("blotter-trader"),
  cancelAllBtn: document.getElementById("cancel-all-btn"),
  countOpen: document.getElementById("count-open"),
  countHistory: document.getElementById("count-history"),
  countTrades: document.getElementById("count-trades"),
  openOrdersTbody: document.getElementById("open-orders-tbody"),
  historyOrdersTbody: document.getElementById("history-orders-tbody"),
  execTradesTbody: document.getElementById("exec-trades-tbody"),
  toastStack: document.getElementById("toast-stack"),
};

function cfgFor(symbol = state.symbol) {
  return (
    state.symbols.find((s) => s.symbol === symbol) || {
      symbol,
      price_scale: 100,
      tick_size: 1,
    }
  );
}

function fmtTicks(ticks, scale) {
  if (ticks === null || ticks === undefined || !Number.isFinite(ticks)) return "—";
  const decimals = Math.max(0, Math.round(Math.log10(scale)));
  return (ticks / scale).toFixed(decimals);
}

function esc(val) {
  return String(val)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function toast(kind, title, message) {
  const node = document.createElement("div");
  node.className = `toast ${kind}`;
  node.innerHTML = `<div class="toast-title">${esc(title)}</div><div class="toast-msg">${esc(message)}</div>`;
  el.toastStack.appendChild(node);
  setTimeout(() => node.remove(), 4200);
}

async function api(path, options = {}) {
  const res = await fetch(path, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data?.error?.message || data?.detail || `HTTP ${res.status}`);
  }
  return data;
}

function renderSymbolSwitcher() {
  el.symbolSwitcher.innerHTML = "";
  for (const sym of state.symbols) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `sym-pill ${sym.symbol === state.symbol ? "active" : ""}`;
    btn.textContent = `${sym.symbol}/USD`;
    btn.addEventListener("click", () => {
      state.symbol = sym.symbol;
      const defaultPrice = sym.symbol === "DEF" ? 105000 : sym.symbol === "XYZ" ? 10505 : 10100;
      el.inputPriceTicks.value = String(defaultPrice);
      renderSymbolSwitcher();
      syncTicketUI();
      refreshAll();
    });
    el.symbolSwitcher.appendChild(btn);
  }
}

function syncTicketUI() {
  const cfg = cfgFor();
  el.chartTitle.textContent = `${cfg.symbol} / USD`;
  el.chartEmptySym.textContent = cfg.symbol;
  el.chartSpec.textContent = `Scale ${cfg.price_scale} · Tick ${fmtTicks(cfg.tick_size, cfg.price_scale)} (${cfg.tick_size} ticks)`;
  el.inputPriceTicks.min = String(cfg.tick_size);
  el.inputPriceTicks.step = String(cfg.tick_size);

  el.btnSideBuy.classList.toggle("active", state.side === "BUY");
  el.btnSideSell.classList.toggle("active", state.side === "SELL");

  el.btnTypeLimit.classList.toggle("active", state.orderType === "LIMIT");
  el.btnTypeMarket.classList.toggle("active", state.orderType === "MARKET");
  el.tifBadge.textContent = state.orderType === "LIMIT" ? "GTC" : "IOC";

  const isLimit = state.orderType === "LIMIT";
  el.ticketPriceGroup.classList.toggle("disabled", !isLimit);
  el.inputPriceTicks.required = isLimit;

  const sideClass = state.side === "BUY" ? "buy" : "sell";
  el.btnSubmitOrder.className = `place-order-btn ${sideClass}`;
  el.btnSubmitOrder.textContent = `${state.side === "BUY" ? "Buy" : "Sell"} ${cfg.symbol} (${state.orderType})`;

  updateTicketEstimate();
}

function updateTicketEstimate() {
  const cfg = cfgFor();
  const qty = Number(el.inputQty.value);
  const priceTicks = Number(el.inputPriceTicks.value);
  const validQty = Number.isInteger(qty) && qty > 0;

  if (state.orderType === "MARKET") {
    el.priceDecimalReadout.textContent = "Best Available";
    el.priceDecimalReadout.classList.remove("invalid");
  } else if (!Number.isInteger(priceTicks) || priceTicks <= 0) {
    el.priceDecimalReadout.textContent = "Invalid";
    el.priceDecimalReadout.classList.add("invalid");
  } else if (priceTicks % cfg.tick_size !== 0) {
    el.priceDecimalReadout.textContent = `${fmtTicks(priceTicks, cfg.price_scale)} (off-tick)`;
    el.priceDecimalReadout.classList.add("invalid");
  } else {
    el.priceDecimalReadout.textContent = fmtTicks(priceTicks, cfg.price_scale);
    el.priceDecimalReadout.classList.remove("invalid");
  }

  if (!validQty || !state.book) {
    el.estAvgFill.textContent = "—";
    el.estImmFill.textContent = "—";
    el.estRestQty.textContent = "—";
    el.estNotional.textContent = "—";
    return;
  }

  // Simulate immediate book impact client-side for pre-trade preview
  const oppositeLevels = state.side === "BUY" ? state.book.asks : state.book.bids;
  let remaining = qty;
  let filled = 0;
  let costTicks = 0;

  for (const lvl of oppositeLevels) {
    if (remaining <= 0) break;
    if (state.orderType === "LIMIT") {
      if (state.side === "BUY" && priceTicks < lvl.price_ticks) break;
      if (state.side === "SELL" && priceTicks > lvl.price_ticks) break;
    }
    const take = Math.min(remaining, lvl.total_quantity);
    filled += take;
    remaining -= take;
    costTicks += take * lvl.price_ticks;
  }

  el.estImmFill.textContent = `${filled} / ${qty}`;
  el.estRestQty.textContent = state.orderType === "LIMIT" ? String(remaining) : "0 (IOC)";

  if (filled > 0) {
    const avgTicks = costTicks / filled;
    el.estAvgFill.textContent = `${(avgTicks / cfg.price_scale).toFixed(Math.max(2, Math.round(Math.log10(cfg.price_scale))))}`;
  } else {
    el.estAvgFill.textContent = state.orderType === "LIMIT" ? "Rest on book" : "No liquidity";
  }

  if (state.orderType === "MARKET" && filled === 0) {
    el.estNotional.textContent = "—";
  } else {
    const notionalTicks =
      state.orderType === "LIMIT" && Number.isInteger(priceTicks) && priceTicks > 0
        ? costTicks + remaining * priceTicks
        : costTicks;
    const notionalDec = notionalTicks / cfg.price_scale;
    el.estNotional.textContent = notionalDec.toLocaleString(undefined, {
      minimumFractionDigits: 2,
      maximumFractionDigits: 3,
    });
  }
}

function renderOrderBook() {
  const book = state.book;
  const cfg = cfgFor();
  if (!book) return;

  el.bookSeq.textContent = `Seq #${book.sequence_number}`;

  // Asks: show up to 12 levels closest to spread, ordered high -> low so best ask is at bottom
  const rawAsks = [...book.asks].slice(0, 12);
  let cumAsk = 0;
  const asksWithCum = rawAsks.map((lvl) => {
    cumAsk += lvl.total_quantity;
    return { ...lvl, cum: cumAsk };
  });
  const asksDisplay = asksWithCum.reverse();
  const maxAskCum = Math.max(1, cumAsk);

  const rawBids = [...book.bids].slice(0, 12);
  let cumBid = 0;
  const bidsDisplay = rawBids.map((lvl) => {
    cumBid += lvl.total_quantity;
    return { ...lvl, cum: cumBid };
  });
  const maxBidCum = Math.max(1, cumBid);

  el.asksList.innerHTML = asksDisplay.length
    ? asksDisplay
        .map((lvl) => {
          const pct = Math.max(5, Math.round((lvl.cum / maxAskCum) * 100));
          return `
            <div class="book-row ask mono" data-ticks="${lvl.price_ticks}">
              <div class="depth-fill" style="width:${pct}%"></div>
              <span class="down">${esc(lvl.price)}</span>
              <span class="num">${lvl.total_quantity}</span>
              <span class="num">${lvl.cum}</span>
              <span class="num ord-cnt">${lvl.order_count}</span>
            </div>
          `;
        })
        .join("")
    : '<div class="book-empty">No resting asks</div>';

  el.bidsList.innerHTML = bidsDisplay.length
    ? bidsDisplay
        .map((lvl) => {
          const pct = Math.max(5, Math.round((lvl.cum / maxBidCum) * 100));
          return `
            <div class="book-row bid mono" data-ticks="${lvl.price_ticks}">
              <div class="depth-fill" style="width:${pct}%"></div>
              <span class="up">${esc(lvl.price)}</span>
              <span class="num">${lvl.total_quantity}</span>
              <span class="num">${lvl.cum}</span>
              <span class="num ord-cnt">${lvl.order_count}</span>
            </div>
          `;
        })
        .join("")
    : '<div class="book-empty">No resting bids</div>';

  document.querySelectorAll(".book-row").forEach((row) => {
    row.addEventListener("click", () => {
      const t = row.getAttribute("data-ticks");
      if (t) {
        state.orderType = "LIMIT";
        el.inputPriceTicks.value = t;
        syncTicketUI();
      }
    });
  });

  if (book.best_bid_ticks !== null && book.best_ask_ticks !== null) {
    const mid = ((book.best_bid_ticks + book.best_ask_ticks) / 2 / cfg.price_scale).toFixed(
      Math.max(2, Math.round(Math.log10(cfg.price_scale))),
    );
    el.midPriceLabel.textContent = `Mid ${mid}`;
    el.spreadBarLabel.textContent = `Spread ${fmtTicks(book.spread_ticks, cfg.price_scale)} (${book.spread_ticks}t)`;
  } else {
    el.midPriceLabel.textContent = "Mid —";
    el.spreadBarLabel.textContent = "One-sided / Empty";
  }
}

function renderTape() {
  const trades = state.trades || [];
  if (!trades.length) {
    el.tapeList.innerHTML = '<div class="book-empty">No executions yet</div>';
    return;
  }

  el.tapeList.innerHTML = trades
    .map((t, idx) => {
      const prev = trades[idx + 1];
      const cls = !prev || t.price_ticks >= prev.price_ticks ? "up" : "down";
      const time = new Date(t.executed_at).toISOString().slice(11, 19);
      return `
        <div class="tape-row mono">
          <span class="${cls}">${esc(t.price)}</span>
          <span class="num">${t.quantity}</span>
          <span class="num">${time}</span>
        </div>
      `;
    })
    .join("");
}

function renderTicker() {
  const quote = state.quote;
  const trades = state.trades || [];
  if (quote) {
    el.tickerBid.textContent = quote.best_bid ?? "—";
    el.tickerAsk.textContent = quote.best_ask ?? "—";
    el.tickerSpread.textContent =
      quote.spread !== null ? `${quote.spread} (${quote.spread_ticks}t)` : "—";
  }
  if (trades.length > 0) {
    el.tickerLast.textContent = trades[0].price;
    const totalVol = trades.reduce((acc, t) => acc + t.quantity, 0);
    el.tickerVolume.textContent = totalVol.toLocaleString();
  } else {
    el.tickerLast.textContent = "—";
    el.tickerVolume.textContent = "0";
  }
}

function renderChart() {
  const canvas = el.priceChart;
  const stage = canvas.parentElement;
  const width = stage.clientWidth;
  const height = stage.clientHeight;
  if (width <= 0 || height <= 0) return;

  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.floor(width * dpr);
  canvas.height = Math.floor(height * dpr);
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, width, height);

  const cfg = cfgFor();
  const points = [...state.trades].reverse(); // chronological oldest -> newest
  state.chartPoints = points;

  const hasBookRef =
    state.quote && (state.quote.best_bid_ticks !== null || state.quote.best_ask_ticks !== null);

  el.chartEmpty.classList.toggle("hidden", points.length > 0 || hasBookRef);

  const pad = { top: 18, right: 80, bottom: 28, left: 16 };
  const plotW = Math.max(40, width - pad.left - pad.right);
  const plotH = Math.max(40, height - pad.top - pad.bottom);

  const priceValues = points.map((p) => p.price_ticks);
  if (state.quote?.best_bid_ticks) priceValues.push(state.quote.best_bid_ticks);
  if (state.quote?.best_ask_ticks) priceValues.push(state.quote.best_ask_ticks);

  if (priceValues.length === 0) return;

  let minP = Math.min(...priceValues);
  let maxP = Math.max(...priceValues);
  if (minP === maxP) {
    minP -= cfg.tick_size * 5;
    maxP += cfg.tick_size * 5;
  } else {
    const span = maxP - minP;
    minP -= Math.max(cfg.tick_size, Math.round(span * 0.12));
    maxP += Math.max(cfg.tick_size, Math.round(span * 0.12));
  }

  const yFor = (ticks) => pad.top + ((maxP - ticks) / (maxP - minP)) * plotH;

  const cs = getComputedStyle(document.documentElement);
  const cGrid = cs.getPropertyValue("--chart-grid").trim() || "#e5ebf3";
  const cAxis = cs.getPropertyValue("--chart-axis").trim() || "#64748b";
  const cLine = cs.getPropertyValue("--chart-line").trim() || "#2563eb";
  const cArea = cs.getPropertyValue("--chart-area").trim() || "rgba(37, 99, 235, 0.16)";
  const cDotHover = cs.getPropertyValue("--chart-dot-hover").trim() || "#0f172a";
  const cBuy = cs.getPropertyValue("--buy").trim() || "#059669";
  const cSell = cs.getPropertyValue("--sell").trim() || "#dc2626";
  const cBgPane = cs.getPropertyValue("--bg-pane").trim() || "#ffffff";

  // Horizontal grid lines + price axis
  ctx.strokeStyle = cGrid;
  ctx.fillStyle = cAxis;
  ctx.font = '11.5px "JetBrains Mono", Consolas, monospace';
  ctx.textAlign = "left";
  const gridSteps = 5;
  for (let i = 0; i <= gridSteps; i++) {
    const y = pad.top + (plotH * i) / gridSteps;
    const ticks = Math.round(maxP - ((maxP - minP) * i) / gridSteps);
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(pad.left + plotW, y);
    ctx.stroke();
    ctx.fillText(fmtTicks(ticks, cfg.price_scale), pad.left + plotW + 6, y + 3);
  }

  // Reference Best Bid & Best Ask dashed lines
  const drawRefLine = (ticks, color, label) => {
    if (ticks === null || ticks === undefined) return;
    const y = yFor(ticks);
    ctx.save();
    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = color;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(pad.left + plotW, y);
    ctx.stroke();
    ctx.restore();

    ctx.fillStyle = color;
    ctx.fillRect(pad.left + plotW + 2, y - 9, 74, 18);
    ctx.fillStyle = cBgPane;
    ctx.font = 'bold 11.5px "JetBrains Mono", Consolas, monospace';
    ctx.fillText(fmtTicks(ticks, cfg.price_scale), pad.left + plotW + 6, y + 4);
    ctx.fillStyle = color;
    ctx.font = '11.5px "JetBrains Mono", Consolas, monospace';
    ctx.fillText(label, pad.left + 6, y - 5);
  };

  drawRefLine(state.quote?.best_ask_ticks, cSell, "ASK");
  drawRefLine(state.quote?.best_bid_ticks, cBuy, "BID");

  if (points.length === 0) return;

  // Volume bars along bottom 22% of plot
  const maxQty = Math.max(1, ...points.map((p) => p.quantity));
  const maxBarH = plotH * 0.22;
  const xFor = (i) =>
    points.length === 1
      ? pad.left + plotW * 0.5
      : pad.left + (i / (points.length - 1)) * (plotW - 16) + 8;

  const barW = Math.max(4, Math.min(18, plotW / Math.max(points.length * 1.8, 6)));
  points.forEach((pt, i) => {
    const x = xFor(i);
    const bh = (pt.quantity / maxQty) * maxBarH;
    const prev = points[i - 1];
    ctx.fillStyle =
      !prev || pt.price_ticks >= prev.price_ticks
        ? "rgba(5, 150, 105, 0.25)"
        : "rgba(220, 38, 38, 0.25)";
    ctx.fillRect(x - barW / 2, pad.top + plotH - bh, barW, bh);
  });

  // Area fill + Execution price line
  ctx.beginPath();
  points.forEach((pt, i) => {
    const x = xFor(i);
    const y = yFor(pt.price_ticks);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = cLine;
  ctx.lineWidth = 2;
  ctx.stroke();

  if (points.length > 1) {
    ctx.lineTo(xFor(points.length - 1), pad.top + plotH);
    ctx.lineTo(xFor(0), pad.top + plotH);
    ctx.closePath();
    const grad = ctx.createLinearGradient(0, pad.top, 0, pad.top + plotH);
    grad.addColorStop(0, cArea);
    grad.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = grad;
    ctx.fill();
  }

  // Trade markers
  points.forEach((pt, i) => {
    const x = xFor(i);
    const y = yFor(pt.price_ticks);
    ctx.beginPath();
    ctx.arc(x, y, i === state.hoverIdx ? 5 : 3, 0, Math.PI * 2);
    ctx.fillStyle = i === state.hoverIdx ? cDotHover : cLine;
    ctx.fill();
  });

  // Hover crosshair
  if (state.hoverIdx !== null && points[state.hoverIdx]) {
    const pt = points[state.hoverIdx];
    const x = xFor(state.hoverIdx);
    ctx.save();
    ctx.setLineDash([3, 3]);
    ctx.strokeStyle = cAxis;
    ctx.beginPath();
    ctx.moveTo(x, pad.top);
    ctx.lineTo(x, pad.top + plotH);
    ctx.stroke();
    ctx.restore();
    el.chartHoverReadout.textContent = `${pt.price} × ${pt.quantity} (${new Date(pt.executed_at).toISOString().slice(11, 19)})`;
  } else {
    el.chartHoverReadout.textContent = "";
  }
}

function renderBlotter() {
  const all = state.orders || [];
  const openOrders = all.filter((o) => o.status === "OPEN" || o.status === "PARTIALLY_FILLED");
  const trades = state.trades || [];

  el.countOpen.textContent = String(openOrders.length);
  el.countHistory.textContent = String(all.length);
  el.countTrades.textContent = String(trades.length);
  el.blotterTrader.textContent = state.traderId;

  el.openOrdersTbody.innerHTML = openOrders.length
    ? openOrders
        .map((o) => {
          const sideCls = o.side === "BUY" ? "up" : "down";
          return `
            <tr class="mono">
              <td>#${o.sequence_number}</td>
              <td title="${esc(o.order_id)}">${esc(o.order_id.slice(0, 12))}</td>
              <td>${esc(o.symbol)}</td>
              <td class="${sideCls}">${esc(o.side)}</td>
              <td>${esc(o.order_type)}</td>
              <td class="num">${esc(o.limit_price ?? "MKT")}</td>
              <td class="num">${o.executed_quantity} / ${o.quantity}</td>
              <td class="num">${o.remaining_quantity}</td>
              <td><span class="status-tag status-${esc(o.status)}">${esc(o.status)}</span></td>
              <td class="num"><button type="button" class="row-cancel-btn" data-cancel="${esc(o.order_id)}">Cancel</button></td>
            </tr>
          `;
        })
        .join("")
    : '<tr><td colspan="10" class="empty-row">No open orders for this account.</td></tr>';

  el.historyOrdersTbody.innerHTML = all.length
    ? all
        .map((o) => {
          const sideCls = o.side === "BUY" ? "up" : "down";
          const ts = new Date(o.updated_at).toISOString().slice(11, 19);
          return `
            <tr class="mono">
              <td>#${o.sequence_number}</td>
              <td title="${esc(o.order_id)}">${esc(o.order_id.slice(0, 12))}</td>
              <td>${esc(o.symbol)}</td>
              <td class="${sideCls}">${esc(o.side)}</td>
              <td>${esc(o.order_type)}</td>
              <td class="num">${esc(o.limit_price ?? "MKT")}</td>
              <td class="num">${o.executed_quantity} / ${o.quantity}</td>
              <td><span class="status-tag status-${esc(o.status)}">${esc(o.status)}</span></td>
              <td class="num">${ts}</td>
            </tr>
          `;
        })
        .join("")
    : '<tr><td colspan="9" class="empty-row">No order history for this account.</td></tr>';

  el.execTradesTbody.innerHTML = trades.length
    ? trades
        .map((t) => {
          const ts = new Date(t.executed_at).toISOString().slice(11, 19);
          return `
            <tr class="mono">
              <td>#${t.sequence_number}</td>
              <td title="${esc(t.trade_id)}">${esc(t.trade_id.slice(0, 12))}</td>
              <td>${esc(t.symbol)}</td>
              <td class="num">${esc(t.price)}</td>
              <td class="num">${t.price_ticks}</td>
              <td class="num">${t.quantity}</td>
              <td title="${esc(t.buy_order_id)}">${esc(t.buy_order_id.slice(0, 10))}</td>
              <td title="${esc(t.sell_order_id)}">${esc(t.sell_order_id.slice(0, 10))}</td>
              <td class="num">${ts}</td>
            </tr>
          `;
        })
        .join("")
    : '<tr><td colspan="9" class="empty-row">No executions recorded for this symbol.</td></tr>';

  document.querySelectorAll("[data-cancel]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-cancel");
      if (!id) return;
      try {
        const res = await api(`/api/v1/orders/${encodeURIComponent(id)}`, {
          method: "DELETE",
          headers: { "X-Trader-ID": state.traderId },
        });
        toast("ok", "Order Cancelled", `Cancelled ${res.cancelled_quantity} remaining units.`);
        await refreshAll();
      } catch (err) {
        toast("err", "Cancel Failed", err.message);
      }
    });
  });
}

async function refreshHealth() {
  try {
    const h = await api("/health");
    el.connBadge.className = "conn-badge ok";
    el.connText.textContent = `PostgreSQL ${h.database}`;
  } catch {
    el.connBadge.className = "conn-badge err";
    el.connText.textContent = "Offline";
  }
}

async function refreshAll() {
  const seq = ++state.fetchSeq;
  const sym = encodeURIComponent(state.symbol);
  const reqTrader = state.traderId;
  try {
    const [book, quote, tradesData, ordersData] = await Promise.all([
      api(`/api/v1/orderbook/${sym}?depth=20`),
      api(`/api/v1/market/quote/${sym}`),
      api(`/api/v1/trades/${sym}?limit=60`),
      api(`/api/v1/orders?limit=60`, { headers: { "X-Trader-ID": reqTrader } }),
    ]);
    if (seq !== state.fetchSeq) return;
    state.book = book;
    state.quote = quote;
    state.trades = tradesData.items || [];
    state.orders = ordersData.items || [];

    renderTicker();
    renderOrderBook();
    renderTape();
    renderChart();
    renderBlotter();
    updateTicketEstimate();
  } catch (err) {
    if (seq === state.fetchSeq) {
      toast("err", "Sync Error", err.message);
    }
  }
}

async function handleSubmitOrder(event) {
  event.preventDefault();
  if (state.busySubmit) return;

  const cfg = cfgFor();
  const quantity = Number(el.inputQty.value);
  if (!Number.isInteger(quantity) || quantity <= 0) {
    toast("err", "Invalid Quantity", "Quantity must be a positive integer.");
    return;
  }

  const payload = {
    symbol: state.symbol,
    side: state.side,
    order_type: state.orderType,
    quantity,
    time_in_force: state.orderType === "LIMIT" ? "GTC" : "IOC",
  };

  if (state.orderType === "LIMIT") {
    const ticks = Number(el.inputPriceTicks.value);
    if (!Number.isInteger(ticks) || ticks <= 0) {
      toast("err", "Invalid Price", "Limit price ticks must be a positive integer.");
      return;
    }
    if (ticks % cfg.tick_size !== 0) {
      toast(
        "err",
        "Off-Tick Price",
        `Price ${ticks} for ${cfg.symbol} must be a multiple of tick_size=${cfg.tick_size}.`,
      );
      return;
    }
    payload.limit_price_ticks = ticks;
  }

  const traderId = state.traderId.trim();
  if (!traderId || traderId.length > 64) {
    toast("err", "Invalid Trader ID", "Trader ID must be 1–64 non-blank characters.");
    return;
  }

  const headers = {
    "Content-Type": "application/json",
    "X-Trader-ID": traderId,
  };
  const idem = el.inputIdem.value.trim();
  if (idem) headers["Idempotency-Key"] = idem;

  state.busySubmit = true;
  el.btnSubmitOrder.disabled = true;
  try {
    const res = await api("/api/v1/orders", {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    });
    const ord = res.order;
    const tradeCount = res.trades.length;
    toast(
      "ok",
      `${ord.side} ${ord.symbol} — ${ord.status}`,
      `Executed ${ord.executed_quantity}/${ord.quantity} (${tradeCount} trade${tradeCount === 1 ? "" : "s"}).`,
    );
    el.inputIdem.value = "";
    await refreshAll();
  } catch (err) {
    toast("err", "Order Rejected", err.message);
  } finally {
    state.busySubmit = false;
    el.btnSubmitOrder.disabled = false;
  }
}

async function populateDepth() {
  if (state.busySeed) return;
  state.busySeed = true;
  el.seedBookBtn.disabled = true;
  const cfg = cfgFor();
  const base = cfg.symbol === "DEF" ? 105000 : cfg.symbol === "XYZ" ? 10500 : 10080;
  const step = cfg.symbol === "ABC" ? 10 : cfg.tick_size;
  const ladder = [
    { trader: "mm-1", side: "BUY", qty: 18, ticks: base - step * 3 },
    { trader: "mm-1", side: "BUY", qty: 12, ticks: base - step * 2 },
    { trader: "trader-1", side: "BUY", qty: 9, ticks: base - step },
    { trader: "trader-2", side: "SELL", qty: 8, ticks: base + step },
    { trader: "mm-1", side: "SELL", qty: 14, ticks: base + step * 2 },
    { trader: "mm-1", side: "SELL", qty: 22, ticks: base + step * 3 },
  ];

  try {
    for (const item of ladder) {
      await api("/api/v1/orders", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Trader-ID": item.trader,
        },
        body: JSON.stringify({
          symbol: cfg.symbol,
          side: item.side,
          order_type: "LIMIT",
          quantity: item.qty,
          limit_price_ticks: item.ticks,
          time_in_force: "GTC",
        }),
      });
    }
    toast("ok", "Depth Populated", `Added sample bids & asks to ${cfg.symbol} book.`);
    await refreshAll();
  } catch (err) {
    toast("err", "Populate Failed", err.message);
  } finally {
    state.busySeed = false;
    el.seedBookBtn.disabled = false;
  }
}

async function cancelAllOpen() {
  if (state.busyCancelAll) return;
  const openOrders = state.orders.filter(
    (o) => o.status === "OPEN" || o.status === "PARTIALLY_FILLED",
  );
  if (!openOrders.length) {
    toast("ok", "Nothing to Cancel", `No active orders for ${state.traderId}.`);
    return;
  }
  state.busyCancelAll = true;
  el.cancelAllBtn.disabled = true;
  let cancelledCount = 0;
  let failedCount = 0;
  try {
    for (const ord of openOrders) {
      try {
        await api(`/api/v1/orders/${encodeURIComponent(ord.order_id)}`, {
          method: "DELETE",
          headers: { "X-Trader-ID": state.traderId },
        });
        cancelledCount += 1;
      } catch {
        failedCount += 1;
      }
    }
    const suffix = failedCount ? ` (${failedCount} skipped/ineligible)` : "";
    toast(
      "ok",
      "Batch Cancel",
      `Cancelled ${cancelledCount} active order(s) for ${state.traderId}${suffix}.`,
    );
    await refreshAll();
  } finally {
    state.busyCancelAll = false;
    el.cancelAllBtn.disabled = false;
  }
}

function applyTheme(theme) {
  state.theme = theme;
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("pyexchange.theme", theme);
  if (el.themeSelect) el.themeSelect.value = theme;
  renderChart();
}

function wireEvents() {
  applyTheme(state.theme);
  el.themeSelect.addEventListener("change", () => {
    applyTheme(el.themeSelect.value);
  });

  // Trader account sync
  const knownPresets = ["trader-1", "trader-2", "mm-1"];
  if (knownPresets.includes(state.traderId)) {
    el.traderSelect.value = state.traderId;
  } else {
    el.traderSelect.value = "custom";
    el.traderCustomInput.classList.remove("hidden");
    el.traderCustomInput.value = state.traderId;
  }

  el.traderSelect.addEventListener("change", () => {
    if (el.traderSelect.value === "custom") {
      el.traderCustomInput.classList.remove("hidden");
      el.traderCustomInput.focus();
    } else {
      el.traderCustomInput.classList.add("hidden");
      state.traderId = el.traderSelect.value;
      localStorage.setItem("pyexchange.traderId", state.traderId);
      refreshAll();
    }
  });

  let customTraderTimer = null;
  el.traderCustomInput.addEventListener("input", () => {
    const val = el.traderCustomInput.value.trim();
    if (!val) return;
    state.traderId = val;
    localStorage.setItem("pyexchange.traderId", val);
    el.blotterTrader.textContent = val;
    clearTimeout(customTraderTimer);
    customTraderTimer = setTimeout(() => refreshAll(), 300);
  });

  el.traderCustomInput.addEventListener("change", () => {
    const val = el.traderCustomInput.value.trim();
    if (val) {
      state.traderId = val;
      localStorage.setItem("pyexchange.traderId", val);
      refreshAll();
    }
  });

  el.btnSideBuy.addEventListener("click", () => {
    state.side = "BUY";
    syncTicketUI();
  });
  el.btnSideSell.addEventListener("click", () => {
    state.side = "SELL";
    syncTicketUI();
  });
  el.btnTypeLimit.addEventListener("click", () => {
    state.orderType = "LIMIT";
    syncTicketUI();
  });
  el.btnTypeMarket.addEventListener("click", () => {
    state.orderType = "MARKET";
    syncTicketUI();
  });

  el.priceMinusBtn.addEventListener("click", () => {
    const cfg = cfgFor();
    const cur = Number(el.inputPriceTicks.value) || cfg.tick_size;
    el.inputPriceTicks.value = String(Math.max(cfg.tick_size, cur - cfg.tick_size));
    updateTicketEstimate();
  });
  el.pricePlusBtn.addEventListener("click", () => {
    const cfg = cfgFor();
    const cur = Number(el.inputPriceTicks.value) || 0;
    el.inputPriceTicks.value = String(cur + cfg.tick_size);
    updateTicketEstimate();
  });

  el.inputPriceTicks.addEventListener("input", updateTicketEstimate);
  el.inputQty.addEventListener("input", updateTicketEstimate);

  document.querySelectorAll(".qty-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      el.inputQty.value = btn.getAttribute("data-qty") || "10";
      updateTicketEstimate();
    });
  });

  el.qBid.addEventListener("click", () => {
    if (state.quote?.best_bid_ticks) {
      state.orderType = "LIMIT";
      el.inputPriceTicks.value = String(state.quote.best_bid_ticks);
      syncTicketUI();
    }
  });
  el.qAsk.addEventListener("click", () => {
    if (state.quote?.best_ask_ticks) {
      state.orderType = "LIMIT";
      el.inputPriceTicks.value = String(state.quote.best_ask_ticks);
      syncTicketUI();
    }
  });
  el.qMid.addEventListener("click", () => {
    if (state.quote?.best_bid_ticks && state.quote?.best_ask_ticks) {
      const cfg = cfgFor();
      const rawMid = Math.round((state.quote.best_bid_ticks + state.quote.best_ask_ticks) / 2);
      const aligned = Math.max(cfg.tick_size, Math.round(rawMid / cfg.tick_size) * cfg.tick_size);
      state.orderType = "LIMIT";
      el.inputPriceTicks.value = String(aligned);
      syncTicketUI();
    }
  });

  el.btnGenIdem.addEventListener("click", () => {
    el.inputIdem.value = `px-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  });

  document.querySelectorAll("[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.getAttribute("data-tab");
      state.activeTab = tab;
      document.querySelectorAll("[data-tab]").forEach((b) => b.classList.toggle("active", b === btn));
      document.getElementById("panel-open").classList.toggle("active", tab === "OPEN");
      document.getElementById("panel-history").classList.toggle("active", tab === "HISTORY");
      document.getElementById("panel-trades").classList.toggle("active", tab === "TRADES");
    });
  });

  document.querySelectorAll("[data-bookview]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const view = btn.getAttribute("data-bookview");
      state.bookView = view;
      document
        .querySelectorAll("[data-bookview]")
        .forEach((b) => b.classList.toggle("active", b === btn));
      el.bookLadderView.classList.toggle("hidden", view !== "BOTH");
      el.tapeView.classList.toggle("hidden", view !== "TRADES");
    });
  });

  el.ticketForm.addEventListener("submit", handleSubmitOrder);
  el.seedBookBtn.addEventListener("click", populateDepth);
  el.cancelAllBtn.addEventListener("click", cancelAllOpen);

  el.priceChart.addEventListener("mousemove", (evt) => {
    if (!state.chartPoints.length) return;
    const rect = el.priceChart.getBoundingClientRect();
    const relX = evt.clientX - rect.left;
    const plotW = Math.max(40, rect.width - 96);
    const ratio = Math.max(0, Math.min(1, (relX - 16) / plotW));
    const idx = Math.round(ratio * (state.chartPoints.length - 1));
    if (idx !== state.hoverIdx) {
      state.hoverIdx = idx;
      renderChart();
    }
  });

  el.priceChart.addEventListener("mouseleave", () => {
    state.hoverIdx = null;
    renderChart();
  });

  window.addEventListener("resize", renderChart);

  document.addEventListener("keydown", (evt) => {
    if (["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName || "")) return;
    const k = evt.key.toLowerCase();
    if (k === "b") {
      state.side = "BUY";
      syncTicketUI();
    } else if (k === "s") {
      state.side = "SELL";
      syncTicketUI();
    } else if (k === "r") {
      refreshHealth();
      refreshAll();
    }
  });

  el.liveCheckbox.addEventListener("change", () => {
    if (el.liveCheckbox.checked) startPolling();
    else if (state.timer) {
      clearInterval(state.timer);
      state.timer = null;
    }
  });
}

function startPolling() {
  if (state.timer) clearInterval(state.timer);
  state.timer = setInterval(() => {
    if (el.liveCheckbox.checked) {
      refreshHealth();
      refreshAll();
    }
  }, 1500);
}

async function boot() {
  wireEvents();
  try {
    state.symbols = await api("/api/v1/market/symbols");
    if (state.symbols.length && !state.symbols.some((s) => s.symbol === state.symbol)) {
      state.symbol = state.symbols[0].symbol;
    }
  } catch {
    state.symbols = [{ symbol: "ABC", price_scale: 100, tick_size: 1 }];
  }
  renderSymbolSwitcher();
  syncTicketUI();
  await Promise.all([refreshHealth(), refreshAll()]);
  startPolling();
}

boot();
