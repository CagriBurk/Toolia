/* Toolia çevrimdışı Mermaid SVG çizici — sıfır bağımlılık, sıfır harici ağ/font çağrısı,
 * CSP uyumlu (eval/innerHTML kullanmaz, saf DOM SVG üretir).
 * Desteklenen türler: flowchart/graph, sequenceDiagram, pie, stateDiagram / stateDiagram-v2.
 */
(function () {
  'use strict';

  const SVG_NS = 'http://www.w3.org/2000/svg';
  const FONT = '"Segoe UI", Arial, "Noto Sans", sans-serif';
  const PIE_COLORS = [
    '#2563eb', '#0f766e', '#d97706', '#dc2626',
    '#7c3aed', '#0284c7', '#16a34a', '#db2777',
  ];
  let seqId = 0;
  // Not güvenilmez (paylaşılan not, telefon): her diyagram sınırlıdır (K5). Satır sınırı,
  // aşağıdaki düzenli ifadelerin en kötü (karesel) maliyetini de küçük tutar.
  const MAX_SOURCE_CHARS = 20000;
  const MAX_LINE_CHARS = 2000;
  const MAX_NODES = 500;
  const MAX_EDGES = 2000;

  function checkCount(count, limit, what) {
    if (count > limit) throw new Error(`Diyagramda en çok ${limit} ${what} olabilir`);
  }

  function el(tag, attrs, text) {
    const node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v !== undefined && v !== null) node.setAttribute(k, String(v));
      }
    }
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function createSvg(width, height, uid) {
    const w = Math.max(120, Math.ceil(width));
    const h = Math.max(60, Math.ceil(height));
    const svg = el('svg', {
      xmlns: SVG_NS,
      viewBox: `0 0 ${w} ${h}`,
      width: w,
      height: h,
      role: 'img',
    });
    const defs = el('defs');
    const mkArrow = (id, fill) => {
      const m = el('marker', {
        id,
        viewBox: '0 0 10 10',
        refX: '9',
        refY: '5',
        markerWidth: '7',
        markerHeight: '7',
        orient: 'auto-start-reverse',
      });
      m.appendChild(el('path', { d: 'M 0 1 L 10 5 L 0 9 z', fill }));
      return m;
    };
    defs.appendChild(mkArrow(`arr-${uid}`, '#334155'));
    defs.appendChild(mkArrow(`arr-thick-${uid}`, '#0f172a'));
    svg.appendChild(defs);
    return svg;
  }

  function splitLabelLines(label) {
    return String(label || '')
      .replace(/<br\s*\/?>/gi, '\n')
      .replace(/\\n/g, '\n')
      .split('\n')
      .map((s) => s.trim());
  }

  function estimateTextBox(label, fontSize) {
    const lines = splitLabelLines(label);
    let maxLen = 1;
    for (const line of lines) {
      let len = 0;
      for (const ch of line) {
        len += /[A-ZMWÇĞİÖŞÜ]/.test(ch) ? 0.72 : /[ilI1.,:;|!']/.test(ch) ? 0.38 : 0.58;
      }
      if (len > maxLen) maxLen = len;
    }
    return {
      lines,
      width: Math.max(24, maxLen * fontSize),
      height: lines.length * (fontSize * 1.32),
    };
  }

  function addMultilineText(parent, x, y, lines, fontSize, opts) {
    const fill = (opts && opts.fill) || '#0f172a';
    const weight = (opts && opts.weight) || '500';
    const anchor = (opts && opts.anchor) || 'middle';
    const lineH = fontSize * 1.3;
    const totalH = (lines.length - 1) * lineH;
    const startY = y - totalH / 2;
    const textEl = el('text', {
      x,
      y: startY,
      fill,
      'font-family': FONT,
      'font-size': fontSize,
      'font-weight': weight,
      'text-anchor': anchor,
      'dominant-baseline': 'central',
    });
    for (let i = 0; i < lines.length; i++) {
      const tspan = el('tspan', { x, dy: i === 0 ? 0 : lineH }, lines[i]);
      textEl.appendChild(tspan);
    }
    parent.appendChild(textEl);
    return textEl;
  }

  function cleanLines(src) {
    const text = String(src || '');
    if (text.length > MAX_SOURCE_CHARS) {
      throw new Error(`Diyagram çok uzun (en çok ${MAX_SOURCE_CHARS} karakter)`);
    }
    const lines = text
      .replace(/\r\n/g, '\n')
      .replace(/\r/g, '\n')
      .split('\n')
      .map((l) => l.replace(/%%.*$/, '').trim())
      .filter((l) => l.length > 0);
    for (const l of lines) {
      if (l.length > MAX_LINE_CHARS) {
        throw new Error(`Diyagram satırı çok uzun (en çok ${MAX_LINE_CHARS} karakter)`);
      }
    }
    return lines;
  }

  function unquote(s) {
    const t = String(s || '').trim();
    if ((t.startsWith('"') && t.endsWith('"')) || (t.startsWith("'") && t.endsWith("'"))) {
      return t.slice(1, -1);
    }
    return t;
  }

  // =========================================================================
  // 1. Layered Graph Layout (Flowchart / Graph / StateDiagram)
  // =========================================================================

  function layoutLayeredGraph(nodesMap, edges, direction) {
    const nodeList = [...nodesMap.values()];
    const adj = new Map();
    const inDeg = new Map();
    for (const n of nodeList) {
      adj.set(n.id, []);
      inDeg.set(n.id, 0);
    }
    for (const e of edges) {
      if (e.from !== e.to && adj.has(e.from) && adj.has(e.to)) {
        adj.get(e.from).push(e.to);
        inDeg.set(e.to, (inDeg.get(e.to) || 0) + 1);
      }
    }

    // Katman ataması (döngülere karşı ziyaret korumalı BFS/topolojik sıralama)
    const layer = new Map();
    const queue = [];
    for (const n of nodeList) {
      if ((inDeg.get(n.id) || 0) === 0) {
        layer.set(n.id, 0);
        queue.push(n.id);
      }
    }
    if (queue.length === 0 && nodeList.length > 0) {
      layer.set(nodeList[0].id, 0);
      queue.push(nodeList[0].id);
    }

    const maxIter = Math.max(nodeList.length * nodeList.length + 10, 50);
    let iter = 0;
    while (queue.length > 0 && iter < maxIter) {
      iter++;
      const u = queue.shift();
      const lu = layer.get(u) || 0;
      for (const v of adj.get(u) || []) {
        const prev = layer.get(v);
        if (prev === undefined) {
          layer.set(v, lu + 1);
          queue.push(v);
        } else if (prev < lu + 1 && lu + 1 < nodeList.length) {
          layer.set(v, lu + 1);
          queue.push(v);
        }
      }
    }
    for (const n of nodeList) {
      if (!layer.has(n.id)) layer.set(n.id, 0);
    }

    const groups = new Map();
    for (const n of nodeList) {
      const l = layer.get(n.id) || 0;
      if (!groups.has(l)) groups.set(l, []);
      groups.get(l).push(n);
    }
    const sortedLayers = [...groups.keys()].sort((a, b) => a - b);
    const horizontal = direction === 'LR' || direction === 'RL';
    const reversed = direction === 'BT' || direction === 'RL';
    const layerOrder = reversed ? [...sortedLayers].reverse() : sortedLayers;

    const padX = 28;
    const padY = 24;
    const gapMain = horizontal ? 64 : 52;
    const gapCross = horizontal ? 28 : 34;

    // Her katmanın ana ve çapraz boyutlarını hesapla
    const layerSizes = layerOrder.map((l) => {
      const items = groups.get(l);
      let mainSize = 0;
      let crossTotal = 0;
      for (const n of items) {
        mainSize = Math.max(mainSize, horizontal ? n.w : n.h);
        crossTotal += horizontal ? n.h : n.w;
      }
      crossTotal += Math.max(0, items.length - 1) * gapCross;
      return { l, items, mainSize, crossTotal };
    });

    const maxCross = layerSizes.reduce((m, g) => Math.max(m, g.crossTotal), 0);
    let cursorMain = horizontal ? padX : padY;

    for (const g of layerSizes) {
      let cursorCross = (horizontal ? padY : padX) + (maxCross - g.crossTotal) / 2;
      for (const n of g.items) {
        if (horizontal) {
          n.cx = cursorMain + g.mainSize / 2;
          n.cy = cursorCross + n.h / 2;
          cursorCross += n.h + gapCross;
        } else {
          n.cx = cursorCross + n.w / 2;
          n.cy = cursorMain + g.mainSize / 2;
          cursorCross += n.w + gapCross;
        }
        n.layer = g.l;
      }
      cursorMain += g.mainSize + gapMain;
    }

    const totalMain = cursorMain - gapMain + (horizontal ? padX : padY);
    const totalCross = maxCross + 2 * (horizontal ? padY : padX);
    return {
      width: horizontal ? totalMain : totalCross,
      height: horizontal ? totalCross : totalMain,
      horizontal,
      reversed,
    };
  }

  function renderGraphSvg(nodesMap, edges, direction, uid) {
    const layout = layoutLayeredGraph(nodesMap, edges, direction);
    // Etiketli geri-bağlar için sağdan/alttan ek boşluk bırak
    let extraW = 0;
    let extraH = 0;
    for (const e of edges) {
      const a = nodesMap.get(e.from);
      const b = nodesMap.get(e.to);
      if (!a || !b) continue;
      if (e.from === e.to || b.layer <= a.layer) {
        extraW = Math.max(extraW, 44);
        extraH = Math.max(extraH, 32);
      }
    }
    const svg = createSvg(layout.width + extraW, layout.height + extraH, uid);
    const edgeLayer = el('g');
    const nodeLayer = el('g');
    svg.appendChild(edgeLayer);
    svg.appendChild(nodeLayer);

    const horizontal = layout.horizontal;

    for (const e of edges) {
      const a = nodesMap.get(e.from);
      const b = nodesMap.get(e.to);
      if (!a || !b) continue;

      const stroke = e.style === 'thick' ? '#0f172a' : '#475569';
      const strokeW = e.style === 'thick' ? 2.6 : 1.5;
      const dash = e.style === 'dashed' ? '6 4' : null;
      const marker = e.arrow === false
        ? null
        : `url(#${e.style === 'thick' ? 'arr-thick' : 'arr'}-${uid})`;

      let d;
      let labelX;
      let labelY;

      if (a.id === b.id) {
        const rx = a.cx + a.w / 2;
        const ry = a.cy;
        const loop = 34;
        d = `M ${rx} ${ry - 8} C ${rx + loop} ${ry - loop}, ${rx + loop} ${ry + loop}, ${rx} ${ry + 8}`;
        labelX = rx + loop + 8;
        labelY = ry;
      } else if (horizontal) {
        const goRight = b.cx >= a.cx;
        if (Math.abs(b.cx - a.cx) < 1) {
          // Aynı katmandaki düğümler
          const dir = b.cy > a.cy ? 1 : -1;
          const x1 = a.cx;
          const y1 = a.cy + dir * (a.h / 2);
          const x2 = b.cx;
          const y2 = b.cy - dir * (b.h / 2);
          d = `M ${x1} ${y1} L ${x2} ${y2}`;
          labelX = (x1 + x2) / 2 + 12;
          labelY = (y1 + y2) / 2;
        } else if (b.layer <= a.layer) {
          // Geri bağ
          const x1 = a.cx;
          const y1 = a.cy + a.h / 2;
          const x2 = b.cx;
          const y2 = b.cy + b.h / 2;
          const bend = Math.max(y1, y2) + 34;
          d = `M ${x1} ${y1} C ${x1} ${bend}, ${x2} ${bend}, ${x2} ${y2}`;
          labelX = (x1 + x2) / 2;
          labelY = bend - 6;
        } else {
          const x1 = a.cx + (goRight ? a.w / 2 : -a.w / 2);
          const y1 = a.cy;
          const x2 = b.cx + (goRight ? -b.w / 2 : b.w / 2);
          const y2 = b.cy;
          const midX = (x1 + x2) / 2;
          d = `M ${x1} ${y1} C ${midX} ${y1}, ${midX} ${y2}, ${x2} ${y2}`;
          labelX = midX;
          labelY = (y1 + y2) / 2 - 8;
        }
      } else {
        const goDown = b.cy >= a.cy;
        if (Math.abs(b.cy - a.cy) < 1) {
          const dir = b.cx > a.cx ? 1 : -1;
          const x1 = a.cx + dir * (a.w / 2);
          const y1 = a.cy;
          const x2 = b.cx - dir * (b.w / 2);
          const y2 = b.cy;
          d = `M ${x1} ${y1} L ${x2} ${y2}`;
          labelX = (x1 + x2) / 2;
          labelY = (y1 + y2) / 2 - 10;
        } else if (b.layer <= a.layer) {
          // Geri bağ: sağdan yumuşak yay
          const x1 = a.cx + a.w / 2;
          const y1 = a.cy;
          const x2 = b.cx + b.w / 2;
          const y2 = b.cy;
          const bend = Math.max(x1, x2) + 36;
          d = `M ${x1} ${y1} C ${bend} ${y1}, ${bend} ${y2}, ${x2} ${y2}`;
          labelX = bend - 4;
          labelY = (y1 + y2) / 2;
        } else {
          const x1 = a.cx;
          const y1 = a.cy + (goDown ? a.h / 2 : -a.h / 2);
          const x2 = b.cx;
          const y2 = b.cy + (goDown ? -b.h / 2 : b.h / 2);
          const midY = (y1 + y2) / 2;
          d = `M ${x1} ${y1} C ${x1} ${midY}, ${x2} ${midY}, ${x2} ${y2}`;
          labelX = (x1 + x2) / 2;
          labelY = midY;
        }
      }

      edgeLayer.appendChild(el('path', {
        d,
        fill: 'none',
        stroke,
        'stroke-width': strokeW,
        'stroke-dasharray': dash,
        'marker-end': marker,
      }));

      if (e.label) {
        const box = estimateTextBox(e.label, 11);
        const bw = box.width + 12;
        const bh = box.height + 6;
        edgeLayer.appendChild(el('rect', {
          x: labelX - bw / 2,
          y: labelY - bh / 2,
          width: bw,
          height: bh,
          rx: 3,
          fill: '#ffffff',
          stroke: '#cbd5e1',
          'stroke-width': 0.8,
        }));
        addMultilineText(edgeLayer, labelX, labelY, box.lines, 11, { fill: '#334155', weight: '500' });
      }
    }

    for (const n of nodesMap.values()) {
      drawNode(nodeLayer, n);
    }
    return svg;
  }

  function drawNode(parent, n) {
    const x = n.cx - n.w / 2;
    const y = n.cy - n.h / 2;
    if (n.shape === 'start') {
      parent.appendChild(el('circle', { cx: n.cx, cy: n.cy, r: 10, fill: '#0f172a' }));
      return;
    }
    if (n.shape === 'end') {
      parent.appendChild(el('circle', {
        cx: n.cx, cy: n.cy, r: 12, fill: '#ffffff', stroke: '#0f172a', 'stroke-width': 2,
      }));
      parent.appendChild(el('circle', { cx: n.cx, cy: n.cy, r: 7, fill: '#0f172a' }));
      return;
    }
    if (n.shape === 'diamond') {
      const pts = [
        `${n.cx},${y}`,
        `${x + n.w},${n.cy}`,
        `${n.cx},${y + n.h}`,
        `${x},${n.cy}`,
      ].join(' ');
      parent.appendChild(el('polygon', {
        points: pts,
        fill: '#fefce8',
        stroke: '#ca8a04',
        'stroke-width': 1.5,
      }));
    } else if (n.shape === 'stadium') {
      parent.appendChild(el('rect', {
        x, y, width: n.w, height: n.h,
        rx: n.h / 2, ry: n.h / 2,
        fill: '#ecfdf5',
        stroke: '#0f766e',
        'stroke-width': 1.5,
      }));
    } else if (n.shape === 'circle') {
      parent.appendChild(el('ellipse', {
        cx: n.cx, cy: n.cy, rx: n.w / 2, ry: n.h / 2,
        fill: '#f0f9ff',
        stroke: '#0284c7',
        'stroke-width': 1.5,
      }));
    } else if (n.shape === 'rounded') {
      parent.appendChild(el('rect', {
        x, y, width: n.w, height: n.h,
        rx: 12, ry: 12,
        fill: '#eff6ff',
        stroke: '#2563eb',
        'stroke-width': 1.5,
      }));
    } else {
      parent.appendChild(el('rect', {
        x, y, width: n.w, height: n.h,
        rx: 4, ry: 4,
        fill: '#f8fafc',
        stroke: '#334155',
        'stroke-width': 1.5,
      }));
    }
    addMultilineText(parent, n.cx, n.cy, n.lines, 13, { fill: '#0f172a', weight: '500' });
  }

  function makeNodeSpec(id, label, shape) {
    if (shape === 'start' || shape === 'end') {
      return { id, label: '', shape, lines: [], w: 26, h: 26 };
    }
    const text = label !== undefined && label !== '' ? label : id;
    const box = estimateTextBox(text, 13);
    let w = Math.max(64, box.width + 26);
    let h = Math.max(36, box.height + 18);
    if (shape === 'diamond') {
      w = Math.max(84, box.width * 1.45 + 32);
      h = Math.max(54, box.height * 1.6 + 24);
    } else if (shape === 'stadium') {
      w = Math.max(76, box.width + 36);
    } else if (shape === 'circle') {
      const d = Math.max(48, Math.max(box.width, box.height) + 24);
      w = d;
      h = d;
    }
    return { id, label: text, shape: shape || 'rect', lines: box.lines, w, h };
  }

  // =========================================================================
  // 2. Flowchart / Graph Parser
  // =========================================================================

  function parseNodeToken(raw) {
    const t = raw.trim();
    const patterns = [
      { re: /^([\p{L}\p{N}_.-]+)\s*\(\[([\s\S]+?)\]\)$/u, shape: 'stadium' },
      { re: /^([\p{L}\p{N}_.-]+)\s*\(\(([\s\S]+?)\)\)$/u, shape: 'circle' },
      { re: /^([\p{L}\p{N}_.-]+)\s*\[\[([\s\S]+?)\]\]$/u, shape: 'rect' },
      { re: /^([\p{L}\p{N}_.-]+)\s*\[([\s\S]+?)\]$/u, shape: 'rect' },
      { re: /^([\p{L}\p{N}_.-]+)\s*\(([\s\S]+?)\)$/u, shape: 'rounded' },
      { re: /^([\p{L}\p{N}_.-]+)\s*\{([\s\S]+?)\}$/u, shape: 'diamond' },
      { re: /^([\p{L}\p{N}_.-]+)$/u, shape: null },
    ];
    for (const p of patterns) {
      const m = t.match(p.re);
      if (m) {
        return { id: m[1], label: m[2] !== undefined ? unquote(m[2]) : null, shape: p.shape };
      }
    }
    return null;
  }

  function upsertFlowNode(nodesMap, tok) {
    const existing = nodesMap.get(tok.id);
    if (!existing) {
      checkCount(nodesMap.size + 1, MAX_NODES, 'düğüm');
      nodesMap.set(tok.id, makeNodeSpec(tok.id, tok.label ?? tok.id, tok.shape || 'rect'));
    } else if (tok.label !== null || tok.shape !== null) {
      nodesMap.set(
        tok.id,
        makeNodeSpec(tok.id, tok.label ?? existing.label, tok.shape || existing.shape)
      );
    }
  }

  // Kenar işleçleri, Mermaid'in sırasıyla: `-.->|e|`, `-. e .->`, `-.->`, `==>|e|`, `== e ==>`,
  // `==>`, `-->|e|`, `-- e -->`, `-->`, `---|e|`, `---`. Düzenli ifade yerine elle taranır:
  // eski ifadenin iç içe boşluk niceleyicileri kübik geri izliyordu (8000 boşlukta 72 sn).
  // Etiketli biçimde etiket açılışın yasak karakterini içermez, bu yüzden kapanış o karakterin
  // ilk görüldüğü yerdedir: her açılıştan en çok bir sonraki açılışa kadar bakılır (doğrusal).
  const EDGE_KINDS = [
    { open: '-.', arrowOp: '-.->', close: '.->', stop: '.', style: 'dashed', arrow: true },
    { open: '==', arrowOp: '==>', close: '==>', stop: '=', style: 'thick', arrow: true },
    { open: '--', arrowOp: '-->', close: '-->', stop: '-', style: 'solid', arrow: true },
  ];
  const isSpace = (c) => c !== undefined && /\s/.test(c);

  function pipeLabel(s, at) {
    // `|etiket|` işlecin hemen ardındaysa [etiket, bitiş] döner.
    if (s[at] !== '|') return null;
    const end = s.indexOf('|', at + 1);
    return end === -1 ? null : [s.slice(at + 1, end), end + 1];
  }

  function edgeAt(s, i) {
    for (const k of EDGE_KINDS) {
      if (!s.startsWith(k.open, i)) continue;
      if (s.startsWith(k.arrowOp, i)) {
        const piped = pipeLabel(s, i + k.arrowOp.length);
        if (piped) return { length: piped[1] - i, label: piped[0], style: k.style, arrow: k.arrow };
      }
      const from = i + k.open.length;
      if (isSpace(s[from])) {
        const stop = s.indexOf(k.stop, from);
        if (stop !== -1 && s.startsWith(k.close, stop) && isSpace(s[stop - 1])) {
          const label = s.slice(from, stop).trim();
          if (label) {
            return { length: stop + k.close.length - i, label, style: k.style, arrow: k.arrow };
          }
        }
      }
      if (s.startsWith(k.arrowOp, i)) {
        return { length: k.arrowOp.length, label: '', style: k.style, arrow: k.arrow };
      }
    }
    if (s.startsWith('---', i)) {
      const piped = pipeLabel(s, i + 3);
      if (piped) return { length: piped[1] - i, label: piped[0], style: 'solid', arrow: false };
      return { length: 3, label: '', style: 'solid', arrow: false };
    }
    return null;
  }

  function findEdgeOp(s) {
    for (let i = 0; i < s.length; i++) {
      if (s[i] !== '-' && s[i] !== '=') continue;
      const op = edgeAt(s, i);
      if (op) return { index: i, ...op };
    }
    return null;
  }

  function renderFlowchart(lines, headerMatch, uid) {
    const direction = (headerMatch[1] || 'TD').toUpperCase();
    const nodesMap = new Map();
    const edges = [];

    for (let i = 1; i < lines.length; i++) {
      const rawLine = lines[i];
      if (/^(?:subgraph|end|direction|style|classDef|class|linkStyle|click)\b/i.test(rawLine)) {
        continue;
      }
      const stmts = rawLine.split(';').map((s) => s.trim()).filter(Boolean);
      for (const stmt of stmts) {
        // Zincirli kenarları destekle: A --> B -->|etiket| C
        let rest = stmt;
        let prevNode = null;
        let hadEdge = false;

        while (rest.length > 0) {
          const m = findEdgeOp(rest);
          if (!m) {
            const lastTok = parseNodeToken(rest);
            if (!lastTok) {
              throw new Error(`Geçersiz flowchart ifadesi: ${stmt}`);
            }
            upsertFlowNode(nodesMap, lastTok);
            if (prevNode) {
              edges.push({ from: prevNode.id, to: lastTok.id, ...prevNode.edge });
              checkCount(edges.length, MAX_EDGES, 'bağlantı');
            }
            break;
          }
          const leftStr = rest.slice(0, m.index).trim();
          const leftTok = parseNodeToken(leftStr);
          if (!leftTok) {
            throw new Error(`Geçersiz düğüm tanımı: ${leftStr}`);
          }
          upsertFlowNode(nodesMap, leftTok);
          if (prevNode) {
            edges.push({ from: prevNode.id, to: leftTok.id, ...prevNode.edge });
            checkCount(edges.length, MAX_EDGES, 'bağlantı');
          }
          const label = unquote(m.label);
          prevNode = { id: leftTok.id, edge: { style: m.style, arrow: m.arrow, label } };
          hadEdge = true;
          rest = rest.slice(m.index + m.length).trim();
        }
        if (hadEdge && prevNode && rest.length === 0) {
          throw new Error(`Eksik hedef düğüm: ${stmt}`);
        }
      }
    }

    if (nodesMap.size === 0) {
      throw new Error('Flowchart diyagramında düğüm bulunamadı');
    }
    return renderGraphSvg(nodesMap, edges, direction, uid);
  }

  // =========================================================================
  // 3. Sequence Diagram
  // =========================================================================

  function renderSequence(lines, uid) {
    const participants = [];
    const byId = new Map();
    const messages = [];

    const ensureParticipant = (id, label) => {
      if (!byId.has(id)) {
        checkCount(participants.length + 1, MAX_NODES, 'katılımcı');
        const p = { id, label: label || id };
        byId.set(id, p);
        participants.push(p);
      } else if (label) {
        byId.get(id).label = label;
      }
    };

    const msgRe = /^([\p{L}\p{N}_.-]+)\s*(-->>|->>|-->|->)\s*[+-]?\s*([\p{L}\p{N}_.-]+)\s*:\s*(.*)$/u;
    const partRe = /^(?:participant|actor)\s+([\p{L}\p{N}_.-]+)(?:\s+as\s+(.+))?$/iu;
    // Yalnız başı düzenli ifadeyle; hedef ve metin ilk `:`'dan bölünür. Eski
    // `\s+([^:]+)\s*:` iç içe boşluk niceleyicisiyle kübik geri izliyordu.
    const noteHeadRe = /^Note\s+(left of|right of|over)\s/i;

    for (let i = 1; i < lines.length; i++) {
      const line = lines[i];
      checkCount(messages.length, MAX_EDGES, 'mesaj');
      if (/^(?:title|autonumber|activate|deactivate|loop|alt|else|opt|end|par|and|rect)\b/i.test(line)) {
        continue;
      }
      const pm = line.match(partRe);
      if (pm) {
        ensureParticipant(pm[1], pm[2] ? pm[2].trim() : pm[1]);
        continue;
      }
      const mm = line.match(msgRe);
      if (mm) {
        ensureParticipant(mm[1]);
        ensureParticipant(mm[3]);
        messages.push({
          kind: 'msg',
          from: mm[1],
          arrow: mm[2],
          to: mm[3],
          text: mm[4].trim(),
        });
        continue;
      }
      const nm = line.match(noteHeadRe);
      const colon = nm ? line.indexOf(':', nm[0].length) : -1;
      const targets = colon === -1 ? [] : line.slice(nm[0].length, colon).split(',')
        .map((s) => s.trim()).filter(Boolean);
      if (targets.length) {
        targets.forEach((t) => ensureParticipant(t));
        messages.push({ kind: 'note', pos: nm[1].toLowerCase(), targets,
          text: line.slice(colon + 1).trim() });
        continue;
      }
      throw new Error(`Geçersiz sequenceDiagram satırı: ${line}`);
    }

    if (participants.length === 0) {
      throw new Error('sequenceDiagram katılımcısı bulunamadı');
    }

    const boxH = 38;
    const padX = 28;
    const padY = 22;
    const rowH = 44;

    const widths = participants.map((p) => Math.max(92, estimateTextBox(p.label, 13).width + 26));
    let minGap = 44;
    for (const m of messages) {
      if (m.kind === 'msg' && m.from !== m.to) {
        const tw = estimateTextBox(m.text, 12).width + 32;
        if (tw > minGap + 80) minGap = Math.min(180, tw - 70);
      }
    }

    const xs = [];
    let curX = padX;
    for (let i = 0; i < participants.length; i++) {
      xs.push(curX + widths[i] / 2);
      curX += widths[i] + minGap;
    }
    const idxOf = new Map(participants.map((p, i) => [p.id, i]));
    const totalW = curX - minGap + padX + 20;
    const topY = padY;
    const bodyStartY = topY + boxH + 26;
    const bodyEndY = bodyStartY + Math.max(1, messages.length) * rowH + 10;
    const botY = bodyEndY + 8;
    const totalH = botY + boxH + padY;

    const svg = createSvg(totalW, totalH, uid);

    // Dikey yaşam çizgileri
    for (let i = 0; i < participants.length; i++) {
      svg.appendChild(el('line', {
        x1: xs[i], y1: topY + boxH,
        x2: xs[i], y2: botY,
        stroke: '#94a3b8',
        'stroke-width': 1.2,
        'stroke-dasharray': '5 4',
      }));
    }

    // Üst ve alt katılımcı kutuları
    const drawPBox = (y) => {
      for (let i = 0; i < participants.length; i++) {
        const w = widths[i];
        svg.appendChild(el('rect', {
          x: xs[i] - w / 2, y, width: w, height: boxH, rx: 5,
          fill: '#eff6ff', stroke: '#2563eb', 'stroke-width': 1.5,
        }));
        const b = estimateTextBox(participants[i].label, 13);
        addMultilineText(svg, xs[i], y + boxH / 2, b.lines, 13, { fill: '#0f172a', weight: '600' });
      }
    };
    drawPBox(topY);
    drawPBox(botY);

    // Mesaj okları ve notlar
    for (let i = 0; i < messages.length; i++) {
      const m = messages[i];
      const y = bodyStartY + i * rowH + 14;
      if (m.kind === 'note') {
        const tx = xs[idxOf.get(m.targets[0])] || padX + 40;
        const b = estimateTextBox(m.text, 11);
        const nw = Math.max(80, b.width + 18);
        const nh = Math.max(24, b.height + 10);
        svg.appendChild(el('rect', {
          x: tx - nw / 2, y: y - nh / 2, width: nw, height: nh, rx: 3,
          fill: '#fefce8', stroke: '#ca8a04', 'stroke-width': 1.1,
        }));
        addMultilineText(svg, tx, y, b.lines, 11, { fill: '#713f12' });
        continue;
      }

      const x1 = xs[idxOf.get(m.from)];
      const x2 = xs[idxOf.get(m.to)];
      const dashed = m.arrow.startsWith('--') ? '6 4' : null;

      if (m.from === m.to) {
        const d = `M ${x1} ${y - 8} L ${x1 + 36} ${y - 8} L ${x1 + 36} ${y + 12} L ${x1 + 2} ${y + 12}`;
        svg.appendChild(el('path', {
          d, fill: 'none', stroke: '#334155', 'stroke-width': 1.5,
          'stroke-dasharray': dashed, 'marker-end': `url(#arr-${uid})`,
        }));
        const b = estimateTextBox(m.text, 12);
        addMultilineText(svg, x1 + 42, y + 2, b.lines, 12, { anchor: 'start', fill: '#0f172a' });
      } else {
        svg.appendChild(el('line', {
          x1, y1: y, x2, y2: y,
          stroke: '#334155', 'stroke-width': 1.5,
          'stroke-dasharray': dashed,
          'marker-end': `url(#arr-${uid})`,
        }));
        if (m.text) {
          const b = estimateTextBox(m.text, 12);
          addMultilineText(svg, (x1 + x2) / 2, y - 12, b.lines, 12, { fill: '#0f172a' });
        }
      }
    }

    return svg;
  }

  // =========================================================================
  // 4. Pie Chart
  // =========================================================================

  function renderPie(lines, headerMatch, uid) {
    let title = headerMatch[1] ? unquote(headerMatch[1]) : '';
    const slices = [];

    for (let i = 1; i < lines.length; i++) {
      const line = lines[i];
      const tm = line.match(/^title\s+(.+)$/i);
      if (tm) {
        title = unquote(tm[1]);
        continue;
      }
      const sm = line.match(/^"([^"]+)"\s*:\s*([0-9]+(?:\.[0-9]+)?)$/);
      if (sm) {
        const val = parseFloat(sm[2]);
        if (!Number.isFinite(val) || val < 0) {
          throw new Error(`Geçersiz pasta dilimi değeri: ${line}`);
        }
        checkCount(slices.length + 1, MAX_NODES, 'dilim');
        slices.push({ label: sm[1], value: val });
        continue;
      }
      throw new Error(`Geçersiz pie satırı: ${line}`);
    }

    const total = slices.reduce((s, d) => s + d.value, 0);
    if (slices.length === 0 || total <= 0) {
      throw new Error('Pasta grafiğinde geçerli veri bulunamadı');
    }

    const r = 92;
    const topPad = title ? 44 : 20;
    const cx = 120;
    const cy = topPad + r + 10;
    const legendX = cx + r + 34;
    const maxLegendW = slices.reduce(
      (m, s) => Math.max(m, estimateTextBox(`${s.label} (${s.value})`, 12).width + 36),
      120
    );
    const totalW = legendX + maxLegendW + 20;
    const legendH = slices.length * 24 + 20;
    const totalH = Math.max(cy + r + 20, topPad + legendH + 20);

    const svg = createSvg(totalW, totalH, uid);

    if (title) {
      addMultilineText(svg, totalW / 2, 22, [title], 15, { fill: '#0f172a', weight: '700' });
    }

    let angle = -Math.PI / 2;
    for (let i = 0; i < slices.length; i++) {
      const s = slices[i];
      const frac = s.value / total;
      const color = PIE_COLORS[i % PIE_COLORS.length];
      const sweep = frac * Math.PI * 2;

      if (slices.length === 1 || frac >= 0.9999) {
        svg.appendChild(el('circle', {
          cx, cy, r, fill: color, stroke: '#ffffff', 'stroke-width': 2,
        }));
      } else if (frac > 0) {
        const x1 = cx + r * Math.cos(angle);
        const y1 = cy + r * Math.sin(angle);
        const x2 = cx + r * Math.cos(angle + sweep);
        const y2 = cy + r * Math.sin(angle + sweep);
        const largeArc = sweep > Math.PI ? 1 : 0;
        const d = `M ${cx} ${cy} L ${x1} ${y1} A ${r} ${r} 0 ${largeArc} 1 ${x2} ${y2} Z`;
        svg.appendChild(el('path', { d, fill: color, stroke: '#ffffff', 'stroke-width': 2 }));
      }

      if (frac >= 0.06) {
        const mid = angle + sweep / 2;
        const lx = cx + r * 0.62 * Math.cos(mid);
        const ly = cy + r * 0.62 * Math.sin(mid);
        const pct = `${Math.round(frac * 100)}%`;
        addMultilineText(svg, lx, ly, [pct], 11, { fill: '#ffffff', weight: '700' });
      }
      angle += sweep;

      // Gösterge (legend)
      const ly = topPad + 16 + i * 24;
      svg.appendChild(el('rect', { x: legendX, y: ly - 6, width: 12, height: 12, rx: 2, fill: color }));
      const pctText = `${Math.round(frac * 100)}%`;
      addMultilineText(svg, legendX + 18, ly, [`${s.label} — ${s.value} (${pctText})`], 12, {
        anchor: 'start', fill: '#1e293b', weight: '500',
      });
    }

    return svg;
  }

  // =========================================================================
  // 5. State Diagram (stateDiagram / stateDiagram-v2)
  // =========================================================================

  function renderStateDiagram(lines, uid) {
    let direction = 'TD';
    const nodesMap = new Map();
    const edges = [];

    const ensureState = (id, label, shape) => {
      if (!nodesMap.has(id)) {
        checkCount(nodesMap.size + 1, MAX_NODES, 'durum');
        nodesMap.set(id, makeNodeSpec(id, label || id, shape || 'rounded'));
      } else if (label) {
        const cur = nodesMap.get(id);
        nodesMap.set(id, makeNodeSpec(id, label, cur.shape));
      }
    };

    const transRe = /^(\[\*\]|[\p{L}\p{N}_.-]+)\s*-->\s*(\[\*\]|[\p{L}\p{N}_.-]+)(?:\s*:\s*(.*))?$/u;
    const aliasRe = /^state\s+"([^"]+)"\s+as\s+([\p{L}\p{N}_.-]+)$/iu;
    const descRe = /^([\p{L}\p{N}_.-]+)\s*:\s*(.+)$/u;
    const dirRe = /^direction\s+(TD|TB|LR|RL|BT)$/i;

    for (let i = 1; i < lines.length; i++) {
      const line = lines[i];
      if (/^(?:note|end note|state\s+[\p{L}\p{N}_.-]+\s*\{|\})/iu.test(line)) continue;

      const dm = line.match(dirRe);
      if (dm) {
        direction = dm[1].toUpperCase();
        continue;
      }
      const am = line.match(aliasRe);
      if (am) {
        ensureState(am[2], am[1], 'rounded');
        continue;
      }
      const tm = line.match(transRe);
      if (tm) {
        const fromId = tm[1] === '[*]' ? '__start__' : tm[1];
        const toId = tm[2] === '[*]' ? '__end__' : tm[2];
        if (fromId === '__start__') ensureState('__start__', '', 'start');
        else ensureState(fromId, null, 'rounded');
        if (toId === '__end__') ensureState('__end__', '', 'end');
        else ensureState(toId, null, 'rounded');
        checkCount(edges.length + 1, MAX_EDGES, 'geçiş');
        edges.push({
          from: fromId,
          to: toId,
          style: 'solid',
          arrow: true,
          label: tm[3] ? tm[3].trim() : '',
        });
        continue;
      }
      const cm = line.match(descRe);
      if (cm) {
        ensureState(cm[1], `${cm[1]}\n${cm[2].trim()}`, 'rounded');
        continue;
      }
      throw new Error(`Geçersiz stateDiagram satırı: ${line}`);
    }

    if (nodesMap.size === 0) {
      throw new Error('Durum diyagramında durum bulunamadı');
    }
    return renderGraphSvg(nodesMap, edges, direction, uid);
  }

  // =========================================================================
  // Dispatcher & Public API
  // =========================================================================

  function renderDiagram(src) {
    const lines = cleanLines(src);
    if (lines.length === 0) {
      throw new Error('Boş Mermaid diyagramı');
    }
    const head = lines[0];
    const uid = ++seqId;

    let m = head.match(/^(?:flowchart|graph)(?:\s+(TD|TB|LR|RL|BT))?\s*$/i);
    if (m) return renderFlowchart(lines, m, uid);

    if (/^sequenceDiagram\s*$/i.test(head)) {
      return renderSequence(lines, uid);
    }

    m = head.match(/^pie(?:\s+showData)?(?:\s+title\s+(.+))?\s*$/i);
    if (m) return renderPie(lines, m, uid);

    if (/^stateDiagram(?:-v2)?\s*$/i.test(head)) {
      return renderStateDiagram(lines, uid);
    }

    throw new Error(`Desteklenmeyen Mermaid diyagram türü: ${head}`);
  }

  function showFallback(container, src, message) {
    container.className = 'mermaid-error';
    container.dataset.mermaidRendered = '1';
    container.textContent = '';
    const msgEl = document.createElement('div');
    msgEl.className = 'mermaid-error-msg';
    msgEl.textContent = `Mermaid diyagram hatası: ${message}`;
    const pre = document.createElement('pre');
    const code = document.createElement('code');
    code.textContent = src;
    pre.appendChild(code);
    container.appendChild(msgEl);
    container.appendChild(pre);
  }

  function renderAll(root) {
    const scope = root || document;
    if (!Array.isArray(window.__mermaidErrors)) {
      window.__mermaidErrors = [];
    }
    const nodes = scope.querySelectorAll('.mermaid');
    for (const container of nodes) {
      if (container.dataset.mermaidRendered === '1') continue;
      const src = container.textContent || '';
      const line = container.dataset.line || '';
      try {
        const svg = renderDiagram(src);
        container.textContent = '';
        container.classList.add('mermaid-diagram');
        container.dataset.mermaidRendered = '1';
        container.appendChild(svg);
      } catch (err) {
        const message = String((err && err.message) || err);
        window.__mermaidErrors.push({ line, message });
        showFallback(container, src, message);
      }
    }
    return window.__mermaidErrors;
  }

  window.__tooliaMermaid = { renderAll, renderDiagram };
})();
