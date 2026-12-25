// Search, the theme switch, copy buttons, the page outline and the charts by query.
{
const $ = (s, at = document) => at.querySelector(s), all = (s, at = document) => [...at.querySelectorAll(s)]
const root = document.documentElement, base = document.body.dataset.base

/** An element with attributes and children. Text always goes in as text. */
const make = (name, attrs = {}, ...inside) => {
  const svg = ['svg', 'g', 'rect', 'line', 'text', 'title'].includes(name)
  const e = svg ? document.createElementNS('http://www.w3.org/2000/svg', name) : document.createElement(name)
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v)
  e.append(...inside)
  return e
}

$('#theme').addEventListener('click', () => {
  const dark = root.dataset.theme ? root.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches
  root.dataset.theme = dark ? 'light' : 'dark'
  try { localStorage.setItem('theme', root.dataset.theme) } catch {}
})

$('#menu')?.addEventListener('click', e => {
  const open = $('#side').classList.toggle('open')
  e.currentTarget.setAttribute('aria-expanded', open)
})

for (const code of all('.code')) {
  const copy = make('button', { type: 'button', class: 'copy' }, 'Copy')
  copy.addEventListener('click', async () => {
    try { await navigator.clipboard.writeText($('pre', code).innerText); copy.textContent = 'Copied' } catch { copy.textContent = 'Not allowed' }
    setTimeout(() => { copy.textContent = 'Copy' }, 1500)
  })
  code.append(copy)
}

// The heading last scrolled past is marked in the outline.
const outline = new Map(all('.toc a, .jumps a').map(a => [decodeURIComponent(a.hash.slice(1)), a]))
if (outline.size) {
  const heads = all('article h2, article h3, .band')
  let waiting = false
  const mark = () => {
    waiting = false
    let now = heads[0]
    for (const h of heads) if (h.getBoundingClientRect().top < 130) now = h
    for (const [id, a] of outline) a.classList.toggle('now', id === now?.id)
  }
  addEventListener('scroll', () => { if (!waiting) { waiting = true; requestAnimationFrame(mark) } }, { passive: true })
  mark()
}

// Search
const dialog = $('#search'), query = $('#query'), hits = $('#hits')
let chosen = 0
const loaded = () => window.pages ? Promise.resolve() : new Promise((done, failed) => {
  const s = make('script', { src: `${base}search.js` })
  s.onload = done
  s.onerror = failed
  document.head.append(s)
})
const open = async () => {
  if (!dialog.open) dialog.showModal()
  query.select()
  try { await loaded(); look() } catch { hits.replaceChildren(make('li', { class: 'none' }, 'The search index could not be loaded.')) }
}
/** Every word has to be there. Titles count most, then headings, then text, and starts of words more than their middles. */
const score = (page, words) => {
  let sum = 0
  for (const w of words) {
    let best = 0
    for (const [text, weight] of [[page.p, 6], [page.h, 10], [page.t, 1]]) {
      const at = text.toLowerCase().indexOf(w)
      if (at >= 0) best = Math.max(best, weight * (at === 0 || /\W/.test(text[at - 1]) ? 2 : 1) * (text.length === w.length ? 2 : 1))
    }
    if (!best) return 0
    sum += best
  }
  return page.u.includes('/research') ? sum / 3 : sum
}
/** The part of `text` around the first word, with the words marked. */
const excerpt = (text, words) => {
  const at = Math.min(...words.map(w => text.toLowerCase().indexOf(w)).filter(i => i >= 0), text.length)
  const part = text.slice(Math.max(0, at === text.length ? 0 : at - 30), at === text.length ? 120 : at + 110)
  const split = part.split(new RegExp(`(${words.map(w => w.replace(/[^\w]/g, '\\$&')).join('|')})`, 'gi'))
  return split.map((s, i) => i % 2 ? make('mark', {}, s) : s)
}
const choose = i => {
  const links = all('a', hits)
  chosen = Math.max(0, Math.min(i, links.length - 1))
  links.forEach((a, n) => a.setAttribute('aria-selected', n === chosen))
  links[chosen]?.scrollIntoView({ block: 'nearest' })
}
const look = () => {
  const words = query.value.toLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length || !window.pages) { hits.replaceChildren(); return }
  const found = window.pages.map(p => [score(p, words), p]).filter(x => x[0]).sort((a, b) => b[0] - a[0]).slice(0, 12)
  hits.replaceChildren(...found.map(([, p]) => {
    const a = make('a', { href: base + p.u }, p.h === p.p ? p.p : `${p.p}: ${p.h}`, make('small', {}, ...excerpt(p.t, words)))
    a.addEventListener('click', () => dialog.close())
    return make('li', {}, a)
  }))
  if (!found.length) hits.replaceChildren(make('li', { class: 'none' }, 'No results'))
  choose(0)
}
$('#find').addEventListener('click', open)
query.addEventListener('input', look)
query.addEventListener('keydown', e => {
  if (e.key === 'ArrowDown') { choose(chosen + 1); e.preventDefault() }
  if (e.key === 'ArrowUp') { choose(chosen - 1); e.preventDefault() }
  if (e.key === 'Enter') { all('a', hits)[chosen]?.click(); e.preventDefault() }
})
dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close() })
addEventListener('keydown', e => {
  const typing = /^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement?.tagName)
  if ((e.key === '/' && !typing) || (e.key === 'k' && (e.metaKey || e.ctrlKey))) { open(); e.preventDefault() }
})

// Charts by query: how many times faster iceblood is than another engine, on a logarithmic scale around 1x.
const time = ms => ms >= 1000 ? `${(ms / 1000).toFixed(2)} s` : `${ms} ms`
const times = x => `${x.toFixed(x < 10 ? 2 : 1)}x`
const tip = make('div', { class: 'tip', hidden: '' })
document.body.append(tip)
const ours = name => name.startsWith('iceblood')

const chart = box => {
  const suite = JSON.parse($('script', box).textContent)
  const engines = [...new Set(suite.series.map(s => s.engine))]
  const select = (label, options, value) => {
    const s = make('select', {}, ...options.map(o => make('option', { value: o }, o)))
    s.value = value
    s.addEventListener('change', draw)
    return [s, options.length > 1 ? make('label', {}, label, s) : '']
  }
  const plot = make('div', { class: 'plot' }), sum = make('p', { class: 'sum' }), key = make('div', { class: 'key' })
  const [run, runBox] = select('Run', suite.runs, suite.runs.at(-1))
  const [mine, mineBox] = select('Configuration', engines.filter(ours), engines.find(e => ours(e) && !e.includes(',')) ?? engines.find(ours))
  const [other, otherBox] = select('Compared with', engines.filter(e => !ours(e)), engines.find(e => !ours(e)))
  const [order, orderBox] = select('Order', ['By query', 'By speedup'], 'By query')

  function draw() {
    const of = engine => suite.series.find(s => s.engine === engine && s.run === run.value).ms
    const a = of(mine.value), b = of(other.value)
    const rows = suite.queries.map((q, i) => ({ q, a: a[i], b: b[i], x: b[i] / a[i] })).filter(r => r.a != null && r.b != null)
    const mean = Math.exp(rows.reduce((s, r) => s + Math.log(r.x), 0) / rows.length)
    const slower = rows.filter(r => r.x < 1).length
    sum.replaceChildren(make('strong', {}, times(mean)), `geometric mean speedup over ${other.value}; slower on ${slower} of ${rows.length} queries`
      + (rows.length < suite.queries.length ? ` (${suite.queries.length - rows.length} not answered by both)` : ''))
    if (order.value === 'By speedup') rows.sort((p, q) => p.x - q.x)

    const logs = rows.map(r => Math.log2(r.x))
    const top = Math.max(1, Math.ceil(Math.max(...logs) + .15)), low = Math.min(-1, Math.floor(Math.min(...logs) - .15))
    const left = 44, high = 230, foot = 26, step = Math.max((plot.clientWidth - left - 4) / rows.length, 13), wide = left + step * rows.length
    const y = l => 8 + (top - l) / (top - low) * high
    const svg = make('svg', { width: wide, height: high + foot + 14, role: 'img', 'aria-label': `Speedup of ${mine.value} over ${other.value} for each query. The table below has the times.` })
    const skip = top - low > 7 ? 2 : 1
    for (let l = low; l <= top; l++) {
      if (l % skip) continue
      svg.append(make('line', { class: l ? 'grid' : 'even', x1: left, x2: wide, y1: y(l), y2: y(l) }),
        make('text', { x: left - 8, y: y(l) + 4, 'text-anchor': 'end' }, `${2 ** l}x`))
    }
    const bar = Math.min(24, step - 2), every = Math.ceil(30 / step)
    rows.forEach((r, i) => {
      const l = Math.log2(r.x), from = Math.min(y(l), y(0)), tall = Math.max(1, Math.abs(y(l) - y(0)))
      const g = make('g', { tabindex: i ? -1 : 0 },
        make('rect', { class: 'hit', x: left + i * step, y: 8, width: step, height: high }),
        make('rect', { class: l >= 0 ? 'won' : 'lost', x: left + i * step + (step - bar) / 2, y: from, width: bar, height: tall, rx: Math.min(3, tall / 2) }))
      if (i % every === 0) g.append(make('text', { x: left + (i + .5) * step, y: high + foot, 'text-anchor': 'middle' }, r.q))
      const show = () => {
        const at = g.getBoundingClientRect()
        tip.replaceChildren(make('b', {}, `${r.q}: ${r.x >= 1 ? times(r.x) + ' faster' : times(1 / r.x) + ' slower'}`),
          make('div', {}, make('span', {}, mine.value), make('span', {}, time(r.a))),
          make('div', {}, make('span', {}, other.value), make('span', {}, time(r.b))))
        tip.hidden = false
        tip.style.left = `${Math.max(8, Math.min(innerWidth - tip.offsetWidth - 8, at.left + at.width / 2 - tip.offsetWidth / 2))}px`
        tip.style.top = `${Math.max(8, at.top - tip.offsetHeight + 4)}px`
      }
      g.addEventListener('pointerenter', show)
      g.addEventListener('focus', show)
      for (const gone of ['pointerleave', 'blur']) g.addEventListener(gone, () => { tip.hidden = true })
      g.addEventListener('keydown', e => {
        const next = e.key === 'ArrowRight' ? g.nextSibling : e.key === 'ArrowLeft' ? g.previousSibling : null
        if (next?.tagName === 'g') { next.focus(); e.preventDefault() }
      })
      svg.append(g)
    })
    plot.replaceChildren(svg)
    const swatch = (color, text) => make('span', {}, make('i', { style: `background:var(--${color})` }), text)
    key.replaceChildren(swatch('blood', 'iceblood is faster'), swatch('ice', `${other.value} is faster`))
  }
  box.append(make('div', { class: 'pick' }, runBox, mineBox, otherBox, orderBox), sum, plot, key)
  let width = 0
  new ResizeObserver(() => { if (plot.clientWidth !== width) { width = plot.clientWidth; draw() } }).observe(plot)
}
addEventListener('scroll', () => { tip.hidden = true }, { passive: true })
all('.queries').forEach(chart)

// The front page's charts by query share one place.
const every = $('#every-query .parts')
if (every) {
  const parts = all('.part', every)
  const show = i => {
    parts.forEach((p, k) => { p.hidden = k !== i })
    tabs.forEach((t, k) => { t.setAttribute('aria-selected', k === i); t.tabIndex = k === i ? 0 : -1 })
  }
  const tabs = parts.map((p, i) => {
    const h = $('h3', p)
    const tab = make('button', { type: 'button', role: 'tab', id: `tab-${i}` }, h.textContent)
    p.setAttribute('role', 'tabpanel')
    p.setAttribute('aria-labelledby', tab.id)
    tab.addEventListener('click', () => show(i))
    tab.addEventListener('keydown', e => {
      const to = { ArrowRight: i + 1, ArrowLeft: i - 1 }[e.key]
      if (to !== undefined) { const n = (to + parts.length) % parts.length; show(n); tabs[n].focus() }
    })
    return tab
  })
  every.classList.add('tabbed')
  every.before(make('div', { class: 'tabs', role: 'tablist', 'aria-label': 'Benchmark' }, ...tabs))
  show(0)
}
}
