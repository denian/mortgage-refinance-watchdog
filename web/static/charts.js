// Timeline charts for the main page: plain SVG, no libraries.
// Data comes from web/app.py:_timeline_data() as window.TIMELINE.
(function () {
  const TL = window.TIMELINE;
  if (!TL) return;

  const SVG_NS = 'http://www.w3.org/2000/svg';
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  // Colours come from style.css; the fallbacks keep the lines visible if it's missing or stale.
  const css = (name, fallback) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;

  // Dates are ISO strings; work in UTC so a date never shifts a day.
  const t = iso => Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10));
  const fmtDay = ms => { const d = new Date(ms); return `${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}, ${d.getUTCFullYear()}`; };
  const fmtMonth = ms => { const d = new Date(ms); return `${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`; };
  const fmtMoney = n => '$' + Math.round(n).toLocaleString('en-US');
  const fmtShort = n => {
    const a = Math.abs(n);
    if (a >= 1e6) return '$' + (n / 1e6).toFixed(a >= 1e7 ? 1 : 2).replace(/\.?0+$/, '') + 'M';
    if (a >= 1e3) return '$' + Math.round(n / 1e3) + 'k';
    return '$' + Math.round(n);
  };

  function el(tag, attrs, parent) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
    if (parent) parent.appendChild(node);
    return node;
  }

  function niceStep(range, maxTicks) {
    const raw = range / Math.max(1, maxTicks);
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    for (const m of [1, 2, 2.5, 5, 10]) if (m * mag >= raw) return m * mag;
    return 10 * mag;
  }

  // Month-aligned x ticks: every 1/2/3/6 months for short spans, whole years beyond.
  function xTicks(xmin, xmax, maxTicks) {
    const start = new Date(xmin);
    const spanMonths = (new Date(xmax).getUTCFullYear() - start.getUTCFullYear()) * 12
      + new Date(xmax).getUTCMonth() - start.getUTCMonth();
    const step = [1, 2, 3, 6, 12, 24, 60, 120].find(s => spanMonths / s <= maxTicks) || 120;
    const ticks = [];
    let y = start.getUTCFullYear(), m = start.getUTCMonth();
    // First tick: the first month start at or after xmin that sits on the step grid.
    for (;;) {
      const ms = Date.UTC(y, m, 1);
      const onGrid = step < 12 ? m % step === 0 : m === 0 && y % (step / 12) === 0;
      if (ms >= xmin && onGrid) break;
      m += 1; if (m === 12) { m = 0; y += 1; }
    }
    for (let ms = Date.UTC(y, m, 1); ms <= xmax; ms = Date.UTC(y, m, 1)) {
      const first = ticks.length === 0;
      const label = step >= 12 ? String(y) : (m === 0 || first ? `${MONTHS[m]} ${y}` : MONTHS[m]);
      ticks.push({ ms, label });
      m += step; while (m >= 12) { m -= 12; y += 1; }
    }
    return ticks;
  }

  // Value of a step series at time x: the last point at or before x.
  function valueAt(points, x) {
    let lo = 0, hi = points.length - 1;
    if (x < points[0][0]) return null;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (points[mid][0] <= x) lo = mid; else hi = mid - 1;
    }
    return points[lo][1];
  }

  // A step-after path (balance and interest change only on payment dates).
  function stepPath(points, sx, sy, extendTo) {
    let d = '';
    points.forEach(([x, v], i) => {
      d += i === 0 ? `M${sx(x)},${sy(v)}` : `H${sx(x)}V${sy(v)}`;
    });
    if (extendTo != null && points.length) d += `H${sx(extendTo)}`;
    return d;
  }

  /**
   * cfg: { root, xmin, xmax, series: [{name, color, width, points, segments?: [{from, to, dash}]}],
   *        extendTo, today, markers: [{x, y, color, label, above?}], endLabels, ariaLabel, tipNote(x) }
   * Each series' points are [ms, value] sorted by time.
   */
  function drawChart(cfg) {
    const plot = cfg.root.querySelector('.tl-plot');
    const tip = cfg.root.querySelector('.tl-tooltip');
    plot.querySelectorAll('svg').forEach(s => s.remove());

    const W = plot.clientWidth || 600;
    const H = 260;
    const showEnd = cfg.endLabels && W >= 480;
    const M = { top: 22, right: showEnd ? 104 : 18, bottom: 28, left: 54 };
    const iw = W - M.left - M.right, ih = H - M.top - M.bottom;

    const ymaxData = Math.max(...cfg.series.flatMap(s => s.points.map(p => p[1])));
    const yStep = niceStep(ymaxData, 4);
    const ymax = Math.ceil(ymaxData / yStep) * yStep;
    const sx = x => M.left + (x - cfg.xmin) / (cfg.xmax - cfg.xmin) * iw;
    const sy = v => M.top + ih - v / ymax * ih;

    const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: 'img', 'aria-label': cfg.ariaLabel });
    plot.prepend(svg);

    // Grid and y axis labels
    for (let v = 0; v <= ymax + 1e-6; v += yStep) {
      el('line', { x1: M.left, x2: M.left + iw, y1: sy(v), y2: sy(v), class: v === 0 ? 'tl-baseline' : 'tl-grid' }, svg);
      el('text', { x: M.left - 8, y: sy(v) + 4, 'text-anchor': 'end', class: 'tl-axis' }, svg).textContent = fmtShort(v);
    }
    // X axis labels
    for (const tk of xTicks(cfg.xmin, cfg.xmax, Math.max(2, Math.floor(iw / 72)))) {
      el('text', { x: sx(tk.ms), y: H - 8, 'text-anchor': 'middle', class: 'tl-axis' }, svg).textContent = tk.label;
    }
    // Today marker
    if (cfg.today != null && cfg.today > cfg.xmin && cfg.today < cfg.xmax) {
      el('line', { x1: sx(cfg.today), x2: sx(cfg.today), y1: M.top - 6, y2: M.top + ih, class: 'tl-today' }, svg);
      el('text', { x: sx(cfg.today), y: M.top - 10, 'text-anchor': 'middle', class: 'tl-axis' }, svg).textContent = 'Today';
    }

    // Lines (series drawn in reverse so the first series sits on top)
    for (const s of [...cfg.series].reverse()) {
      for (const seg of s.segments || [{ points: s.points }]) {
        el('path', {
          d: stepPath(seg.points, sx, sy, seg.extendTo), fill: 'none', stroke: s.color,
          'stroke-width': s.width || 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round',
          ...(seg.dash ? { 'stroke-dasharray': seg.dash } : {}),
        }, svg);
      }
    }

    // Point markers with labels (e.g. the final payment). Labels sit just left of
    // their dot; working right to left, a label that would run into the previous
    // one moves up a line. Markers with `above` get a short label over the dot.
    let prev = null;
    for (const mk of (cfg.markers || []).slice().sort((a, b) => b.x - a.x)) {
      const cx = sx(mk.x), cy = sy(mk.y);
      el('circle', { cx, cy, r: 4.5, fill: mk.color, class: 'tl-dot' }, svg);
      if (mk.above) {
        el('text', { x: cx + 4, y: cy - 10, 'text-anchor': 'end', class: 'tl-mark-label' }, svg).textContent = mk.label;
        continue;
      }
      const label = el('text', { x: cx - 9, y: cy - 6, 'text-anchor': 'end', class: 'tl-mark-label' }, svg);
      label.textContent = mk.label;
      const w = label.getComputedTextLength();
      let ly = cy - 6;
      if (prev && cx - 9 > prev.left - 6 && Math.abs(prev.y - ly) < 14) ly = prev.y - 15;
      label.setAttribute('y', ly);
      prev = { left: cx - 9 - w, y: ly };
    }

    // Direct labels at the right end of each line
    if (showEnd) {
      const ends = cfg.series.map(s => ({ s, v: valueAt(s.points, cfg.xmax), y: sy(valueAt(s.points, cfg.xmax)) }))
        .sort((a, b) => a.y - b.y);
      for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 30) ends[i].y = ends[i - 1].y + 30;
      for (const e of ends) {
        el('text', { x: M.left + iw + 8, y: e.y - 2, class: 'tl-end-name' }, svg).textContent = e.s.name;
        el('text', { x: M.left + iw + 8, y: e.y + 12, class: 'tl-end-value' }, svg).textContent = fmtShort(e.v);
      }
    }

    // Hover layer: crosshair snaps to the nearest payment date; one tooltip lists every series.
    const xs = [...new Set(cfg.series.flatMap(s => s.points.map(p => p[0])))].filter(x => x <= cfg.xmax).sort((a, b) => a - b);
    const cross = el('line', { y1: M.top, y2: M.top + ih, class: 'tl-cross', visibility: 'hidden' }, svg);
    const dots = cfg.series.map(s => el('circle', { r: 4, fill: s.color, class: 'tl-dot', visibility: 'hidden' }, svg));
    const hit = el('rect', { x: M.left, y: 0, width: iw, height: H, fill: 'transparent', tabindex: 0, class: 'tl-hit' }, svg);
    let idx = xs.length - 1;

    function show(i) {
      idx = Math.max(0, Math.min(xs.length - 1, i));
      const x = xs[idx], px = sx(x);
      cross.setAttribute('x1', px); cross.setAttribute('x2', px); cross.setAttribute('visibility', 'visible');
      tip.replaceChildren();
      const head = document.createElement('div');
      head.className = 'tl-tip-date';
      head.textContent = fmtDay(x) + (cfg.tipNote ? cfg.tipNote(x) : '');
      tip.appendChild(head);
      cfg.series.forEach((s, j) => {
        const v = valueAt(s.points, x);
        if (v == null) { dots[j].setAttribute('visibility', 'hidden'); return; }
        dots[j].setAttribute('cx', px); dots[j].setAttribute('cy', sy(v)); dots[j].setAttribute('visibility', 'visible');
        const row = document.createElement('div');
        row.className = 'tl-tip-row';
        const key = document.createElement('span');
        key.className = 'tl-key'; key.style.background = s.color;
        const val = document.createElement('strong');
        val.textContent = fmtMoney(v);
        const name = document.createElement('span');
        name.className = 'tl-tip-name'; name.textContent = s.name;
        row.append(key, val, name);
        tip.appendChild(row);
      });
      tip.hidden = false;
      const tw = tip.offsetWidth;
      const left = px + 14 + tw > W ? px - 14 - tw : px + 14;
      tip.style.left = Math.max(0, left) + 'px';
      tip.style.top = M.top + 'px';
    }
    function hide() {
      cross.setAttribute('visibility', 'hidden');
      dots.forEach(d => d.setAttribute('visibility', 'hidden'));
      tip.hidden = true;
    }
    function nearest(clientX) {
      const r = svg.getBoundingClientRect();
      const x = cfg.xmin + (clientX - r.left - M.left) / iw * (cfg.xmax - cfg.xmin);
      let lo = 0, hi = xs.length - 1;
      while (lo < hi) { const mid = (lo + hi) >> 1; if (xs[mid] < x) lo = mid + 1; else hi = mid; }
      return lo > 0 && x - xs[lo - 1] < xs[lo] - x ? lo - 1 : lo;
    }
    hit.addEventListener('pointermove', e => show(nearest(e.clientX)));
    hit.addEventListener('pointerdown', e => show(nearest(e.clientX)));
    hit.addEventListener('pointerleave', hide);
    hit.addEventListener('focus', () => show(idx));
    hit.addEventListener('blur', hide);
    hit.addEventListener('keydown', e => {
      const jump = { ArrowLeft: -1, ArrowRight: 1, PageUp: -12, PageDown: 12, Home: -1e9, End: 1e9 }[e.key];
      if (jump != null) { e.preventDefault(); show(idx + jump); }
      if (e.key === 'Escape') hide();
    });
  }

  function fillTable(root, headers, rows) {
    const table = root.querySelector('.tl-table table');
    const thead = document.createElement('thead'), tbody = document.createElement('tbody');
    const hr = document.createElement('tr');
    headers.forEach(h => { const th = document.createElement('th'); th.textContent = h; hr.appendChild(th); });
    thead.appendChild(hr);
    rows.forEach(r => {
      const tr = document.createElement('tr');
      r.forEach(c => { const td = document.createElement('td'); td.textContent = c; tr.appendChild(td); });
      tbody.appendChild(tr);
    });
    table.replaceChildren(thead, tbody);
  }

  // ── Data ──
  const BLUE = css('--tl-balance', '#2a78d6'), ORANGE = css('--tl-interest', '#eb6834'),
    GRAY = css('--tl-reference', '#898781'), AQUA = css('--tl-interest-original', '#1baf7a');
  const today = t(TL.today);
  const hist = TL.history.map(r => [t(r[0]), r[1], r[2]]);
  const proj = TL.projected.map(r => [t(r[0]), r[1], r[2]]);
  const orig = TL.original.map(r => [t(r[0]), r[1], r[2]]);
  const all = hist.concat(proj.slice(1));
  const start = hist[0][0];
  const payoff = t(TL.payoff), origPayoff = t(TL.original_payoff);
  const col = (rows, i) => rows.map(r => [r[0], r[i]]);

  // ── Chart 1: the loan so far ──
  const c1 = document.getElementById('tl-sofar');
  const last = hist[hist.length - 1];
  document.getElementById('tl-sofar-sub').textContent =
    `${fmtMoney(TL.history[0][1] - last[1])} of principal paid off and ${fmtMoney(last[2])} of interest paid since ${fmtMonth(start)}`;
  const chart1 = () => drawChart({
    root: c1, xmin: start, xmax: today, endLabels: true,
    ariaLabel: `Loan balance fell from ${fmtMoney(hist[0][1])} to ${fmtMoney(last[1])} while ${fmtMoney(last[2])} of interest was paid.`,
    series: [
      { name: 'Balance', color: BLUE, points: col(hist, 1), segments: [{ points: col(hist, 1), extendTo: today }] },
      { name: 'Interest paid', color: ORANGE, points: col(hist, 2), segments: [{ points: col(hist, 2), extendTo: today }] },
    ],
  });
  fillTable(c1, ['Date', 'Payment', 'Balance', 'Interest paid'],
    hist.map((r, i) => [
      fmtDay(r[0]),
      i === 0 ? 'Start' : r[2] > hist[i - 1][2] ? 'Monthly payment' : 'Extra principal',
      fmtMoney(r[1]), fmtMoney(r[2]),
    ]));

  // ── Chart 2: whole life of the loan ──
  const c2 = document.getElementById('tl-life');
  const yrs = Math.floor(TL.months_earlier / 12), mos = TL.months_earlier % 12;
  const ahead = [yrs && `${yrs} year${yrs === 1 ? '' : 's'}`, mos && `${mos} month${mos === 1 ? '' : 's'}`].filter(Boolean).join(' ');
  document.getElementById('tl-life-payoff').textContent = fmtMonth(payoff);
  document.getElementById('tl-life-sub').textContent =
    (TL.months_earlier > 0 ? `${ahead} before the original schedule (${fmtMonth(origPayoff)}) · ` : '') +
    `${fmtMoney(TL.interest_total)} total interest` +
    (TL.original_interest_total > TL.interest_total
      ? ` (${fmtMoney(TL.original_interest_total - TL.interest_total)} less than the original schedule)` : '');
  const chart2 = () => drawChart({
    root: c2, xmin: start, xmax: Math.max(payoff, origPayoff), today,
    ariaLabel: `Projected final payment ${fmtMonth(payoff)}, original schedule ${fmtMonth(origPayoff)}.`,
    tipNote: x => (x > today ? ' · projected' : ''),
    series: [
      { name: 'Balance', color: BLUE, points: col(all, 1),
        segments: [{ points: col(hist, 1) }, { points: col(proj, 1), dash: '5 4' }] },
      { name: 'Interest paid', color: ORANGE, points: col(all, 2),
        segments: [{ points: col(hist, 2) }, { points: col(proj, 2), dash: '5 4' }] },
      { name: 'Original schedule balance', color: GRAY, width: 1.5, points: col(orig, 1) },
      { name: 'Projected interest (no extra payments)', color: AQUA, points: col(orig, 2) },
    ],
    markers: [
      { x: payoff, y: TL.interest_total, color: ORANGE, label: fmtShort(TL.interest_total), above: true },
      { x: origPayoff, y: TL.original_interest_total, color: AQUA, label: fmtShort(TL.original_interest_total), above: true },
      { x: payoff, y: 0, color: BLUE, label: `Final payment ${fmtMonth(payoff)}` },
      ...(origPayoff !== payoff ? [{ x: origPayoff, y: 0, color: GRAY, label: `Original ${fmtMonth(origPayoff)}` }] : []),
    ],
  });
  // Table: one row per year-end (and the final payment), plus the original schedule.
  const yearRows = [];
  all.forEach((r, i) => {
    const next = all[i + 1];
    if (!next || new Date(next[0]).getUTCFullYear() !== new Date(r[0]).getUTCFullYear()) yearRows.push(r);
  });
  fillTable(c2, ['As of', 'Balance', 'Interest paid', 'Original schedule balance', 'Projected interest (no extra payments)'],
    yearRows.map(r => [
      (r[0] > today ? 'Projected · ' : '') + fmtMonth(r[0]),
      fmtMoney(r[1]), fmtMoney(r[2]), fmtMoney(valueAt(col(orig, 1), r[0])), fmtMoney(valueAt(col(orig, 2), r[0])),
    ]));

  const render = () => { chart1(); chart2(); };
  render();
  // Redraw when the width changes (not when a table is opened below a chart).
  const box = document.querySelector('.timeline-charts');
  let pending, lastWidth = box.clientWidth;
  new ResizeObserver(() => {
    if (box.clientWidth === lastWidth) return;
    lastWidth = box.clientWidth;
    cancelAnimationFrame(pending);
    pending = requestAnimationFrame(render);
  }).observe(box);
})();
