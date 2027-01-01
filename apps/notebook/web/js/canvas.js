// Draws the frames of Blood's UI package on a 2D canvas, and measures text for it: the `blood_ui_*` functions that the window's
// module imports. The layouts of quads, triangles, strokes and text runs are those of pkg/ui in Blood 0.0.30.

const SANS = 'Inter, system-ui, -apple-system, "Segoe UI", sans-serif'
const MONO = 'ui-monospace, "SF Mono", Menlo, Consolas, "DejaVu Sans Mono", monospace'
const FACES = { 0: [400, SANS], 1: [500, SANS], 2: [600, SANS], 3: [700, SANS], 4: [400, MONO], 5: [300, SANS], 6: [400, MONO] }
const NONE = 0xffffffff
const [QUAD, TRIANGLE, STROKE, ICON, RUN] = [80, 64, 64, 48, 64]
const POINT = 64 // the unit of font sizes is a 64th of it
export function checkLayout(api) {
  for (const [i, size] of [QUAD, TRIANGLE, STROKE, ICON, RUN, 32, 64, POINT].entries()) {
    if (api.notebook_stride(i) !== size) throw new Error(`incompatible Blood UI layout at plane ${i}`)
  }
}

const MOST_WIDTHS = 20_000

const decoder = new TextDecoder()

const font = (face, size) => {
  const [weight, family] = FACES[face] ?? FACES[0]
  return `${weight} ${size}px ${family}`
}

function fromHalf(h) {
  const sign = h & 0x8000 ? -1 : 1
  const e = (h >> 10) & 31
  const m = h & 1023
  if (e === 0) return sign * m * 2 ** -24
  if (e === 31) return m ? NaN : sign * Infinity
  return sign * (1 + m / 1024) * 2 ** (e - 15)
}

const scratch = new DataView(new ArrayBuffer(4))

function toHalf(v) {
  scratch.setFloat32(0, v)
  const n = scratch.getUint32(0)
  const sign = (n >>> 16) & 0x8000
  const e = ((n >>> 23) & 255) - 112
  let m = n & 0x7fffff
  if (e === 143) return sign | 0x7c00 | (m ? 0x200 : 0)
  if (e >= 31) return sign | 0x7c00
  if (e > 0) return sign + (e << 10) + ((m + 0x1000) >> 13)
  if (e < -10) return sign
  m |= 0x800000
  return sign | ((m + (1 << (13 - e))) >> (14 - e))
}

// Colors come premultiplied and in linear light.
const gamma = (l) => Math.round(255 * (l <= 0.0031308 ? l * 12.92 : 1.055 * Math.min(1, l) ** (1 / 2.4) - 0.055))

export class Canvas {
  /** `memory` gives the buffer of the module's memory, which is another one after it grew. */
  constructor(canvas, memory) {
    this.canvas = canvas
    this.memory = memory
    this.ctx = canvas.getContext('2d', { alpha: false })
    this.probe = document.createElement('canvas').getContext('2d')
    this.widths = new Map()
    this.scale = 1
    this.ground = ''
    this.width = 0
    this.height = 0
  }

  /** Fills the page, whose lengths the window sees divided by `zoom`. */
  fit(zoom) {
    const { clientWidth: w, clientHeight: h } = this.canvas
    this.canvas.width = Math.round(w * devicePixelRatio)
    this.canvas.height = Math.round(h * devicePixelRatio)
    this.scale = devicePixelRatio * zoom
    this.width = w / zoom
    this.height = h / zoom
  }

  measure(text, face, size) {
    const key = `${face} ${size} ${text}`
    let w = this.widths.get(key)
    if (w === undefined) {
      if (this.widths.size >= MOST_WIDTHS) this.widths.clear()
      this.probe.font = font(face, size)
      w = this.probe.measureText(text).width
      this.widths.set(key, w)
    }
    return w
  }

  present(quads, nq, triangles, nt, icons, ni, runs, nr, texts, strokes, ns, clips, nc) {
    const { ctx, scale } = this
    const buffer = this.memory()
    const d = new DataView(buffer)
    const f32 = (p) => d.getFloat32(p, true)
    const u32 = (p) => d.getUint32(p, true)
    const f16 = (p) => fromHalf(d.getUint16(p, true))
    const text = (p) => decoder.decode(new Uint8Array(buffer, texts + u32(p + 32), u32(p + 36)))
    const color = (p) => {
      const a = f16(p + 6)
      return a > 0 ? `rgba(${gamma(f16(p) / a)},${gamma(f16(p + 2) / a)},${gamma(f16(p + 4) / a)},${Math.min(1, a)})` : 'transparent'
    }
    const rect = (x, y, w, h, radii) => {
      ctx.beginPath()
      if (radii.some((r) => r > 0)) ctx.roundRect(x, y, Math.max(0, w), Math.max(0, h), radii)
      else ctx.rect(x, y, Math.max(0, w), Math.max(0, h))
    }
    const four = (p) => [f32(p), f32(p + 4), f32(p + 8), f32(p + 12)]
    // Clips to an entry of the table of clips, or to a rectangle beside the shape. All zeros mean none.
    const clipTo = (i) => {
      if (i >= nc) return
      const box = four(clips + i * 32)
      if (!box.some((v) => v)) return
      rect(...box, four(clips + i * 32 + 16))
      ctx.clip()
    }
    const clipBox = (p) => {
      const box = four(p)
      if (!box.some((v) => v)) return
      rect(...box, [])
      ctx.clip()
    }

    const quad = (p) => {
      const [kind, flags] = [u32(p + 32), u32(p + 36)]
      const [x, y, w, h] = four(p)
      if (!(w > 0 && h > 0)) return
      if (flags & 32) clipTo(flags >>> 16)
      else clipBox(p + 16)
      const border = f16(p + 48)
      rect(x, y, w, h, [40, 42, 44, 46].map((o) => Math.max(0, f16(p + o))))
      if (kind === 5) {
        const down = f16(p + 72) > 0.5
        const g = ctx.createLinearGradient(x, y, down ? x : x + w, down ? y + h : y)
        g.addColorStop(0, color(p + 56))
        g.addColorStop(1, color(p + 64))
        ctx.fillStyle = g
      } else ctx.fillStyle = color(p + 56)
      if (kind === 0 && f16(p + 72) > 0.01 && f16(p + 78) > 0.001) {
        ctx.save()
        ctx.shadowColor = `rgba(0,0,0,${f16(p + 78)})`
        ctx.shadowBlur = f16(p + 72) * scale
        ctx.shadowOffsetY = f16(p + 74) * scale
        ctx.fill()
        ctx.restore()
      } else ctx.fill()
      if (kind === 0 && border > 0) {
        // Borders lie inside.
        ctx.clip()
        ctx.lineWidth = 2 * border
        ctx.strokeStyle = color(p + 64)
        ctx.stroke()
      }
    }
    // Triangles that follow each other in one color are one path. Two that make a quad, and quads that go on at each other's sides,
    // are one outline, or the edges between them would show. All outlines turn the same way.
    const triangle = (p, n) => {
      if (u32(p + 48) !== NONE) clipTo(u32(p + 48) & 0xffff)
      const corner = (i, k) => [f32(p + i * TRIANGLE + k * 8), f32(p + i * TRIANGLE + k * 8 + 4)]
      const same = (u, v) => u[0] === v[0] && u[1] === v[1]
      ctx.beginPath()
      let [there, back] = [[], []]
      const close = () => {
        const all = [...there, ...back.reverse()]
        let area = 0
        all.forEach(([x, y], i) => {
          const [x2, y2] = all[(i + 1) % all.length]
          area += x * y2 - x2 * y
        })
        if (area < 0) all.reverse()
        all.forEach(([x, y], i) => (i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y)))
        if (all.length > 0) ctx.closePath()
        there = []
        back = []
      }
      for (let i = 0; i < n; i++) {
        const [a, b, c] = [corner(i, 0), corner(i, 1), corner(i, 2)]
        const quad = i + 1 < n && same(a, corner(i + 1, 0)) && same(c, corner(i + 1, 1))
        const d = quad ? corner(++i, 2) : null
        if (!quad || there.length === 0 || !same(there.at(-1), a) || !same(back.at(-1), d)) {
          close()
          there = [a]
          back = quad ? [d] : []
        }
        there.push(b)
        back.push(c)
        if (!quad) close()
      }
      close()
      ctx.fillStyle = color(p + 24)
      ctx.fill()
    }
    // Color, clip and place in the order. The other flags are the edges to smooth. The halves of a quad can be in two bands.
    const halves = (p, q) => [0, 4].every((o) => u32(p + o) === u32(q + o)) && [16, 20].every((o) => u32(p + o) === u32(q + o - 8))
    const alike = (p, q) =>
      [24, 28, 48].every((o) => u32(p + o) === u32(q + o)) && ((u32(p + 52) ^ u32(q + 52)) & (halves(p, q) ? 4 : 0xff04)) === 0
    const stroke = (p) => {
      if (u32(p + 48) !== NONE) clipTo(u32(p + 48))
      const [flags, length, from, to, period] = [u32(p + 56), f32(p + 28), f16(p + 32), f16(p + 34), f16(p + 38)]
      ctx.lineWidth = f32(p + 24) * 2
      ctx.strokeStyle = color(p + 40)
      ctx.lineCap = flags & 1 ? 'round' : 'butt'
      if (flags & 16 && period > 0.01) {
        const on = (period * u32(p + 52)) / 255
        ctx.setLineDash([on, period - on])
      } else if (from > 0 || to < 1) {
        ctx.setLineDash([(to - from) * length, 1e6])
        ctx.lineDashOffset = -from * length
      }
      ctx.beginPath()
      if (u32(p + 60) === 2) ctx.arc(f32(p), f32(p + 4), f32(p + 16), f32(p + 8), f32(p + 12), f32(p + 12) < f32(p + 8))
      else {
        ctx.moveTo(f32(p), f32(p + 4))
        ctx.quadraticCurveTo(f32(p + 8), f32(p + 12), f32(p + 16), f32(p + 20))
      }
      ctx.stroke()
    }
    const run = (p) => {
      const align = d.getUint8(p + 43)
      if (align & 64) clipTo(u32(p + 16))
      else clipBox(p + 16)
      const [x, y, w, h] = four(p)
      ctx.font = font(d.getUint8(p + 42), d.getUint16(p + 40, true) / POINT)
      ctx.textBaseline = 'alphabetic'
      ctx.textAlign = ['left', 'center', 'right'][align & 3] ?? 'left'
      ctx.fillStyle = `rgba(${d.getUint8(p + 44)},${d.getUint8(p + 45)},${d.getUint8(p + 46)},${d.getUint8(p + 47) / 255})`
      const { fontBoundingBoxAscent: up, fontBoundingBoxDescent: down } = ctx.measureText('x')
      const base = y + f32(p + 52) + h / 2 + (up - down) / 2
      ctx.fillText(text(p), x + f32(p + 48) + ((align & 3) * w) / 2, Math.round(base * scale) / scale)
    }
    const icon = (p) => {
      clipBox(p + 16)
      const [x, y, w, h] = four(p)
      ctx.font = `${d.getUint16(p + 40, true) / POINT}px ${SANS}`
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.fillText(text(p), x + w / 2, y + h / 2)
    }

    // Overlays are above everything, then bands count, then the kinds.
    const shapes = []
    const add = (over, band, rank, draw, p, n) => shapes.push({ key: (over ? 1 << 20 : 0) + band * 16 + rank, draw, p, n })
    const each = (n, from, size, flags, rank, draw) => {
      for (let p = from; p < from + n * size; p += size) {
        const f = u32(p + flags)
        add(f & 4, (f >> 8) & 255, rank, draw, p)
      }
    }
    each(nq, quads, QUAD, 36, 0, quad)
    for (let i = 0; i < nt; ) {
      const p = triangles + i * TRIANGLE
      let n = 1
      while (i + n < nt && alike(p + (n - 1) * TRIANGLE, p + n * TRIANGLE)) n++
      const f = u32(p + 52)
      add(f & 4, (f >> 8) & 255, 1, triangle, p, n)
      i += n
    }
    each(ns, strokes, STROKE, 56, 3, stroke)
    for (let i = 0; i < ni; i++) add(d.getUint8(icons + i * ICON + 42) & 128, 0, 4, icon, icons + i * ICON)
    for (let i = 0; i < nr; i++) {
      const p = runs + i * RUN
      const align = d.getUint8(p + 43)
      add(align & 128, (align & 72) === 72 ? u32(p + 20) & 255 : 0, 5, run, p)
    }
    // The first shape is the ground that all others lie on, which the page around the canvas has too.
    if (nq > 0) this.ground = color(quads + 56)
    shapes.sort((a, b) => a.key - b.key)

    ctx.setTransform(scale, 0, 0, scale, 0, 0)
    ctx.fillStyle = '#fff'
    ctx.fillRect(0, 0, this.width, this.height)
    for (const s of shapes) {
      ctx.save()
      s.draw(s.p, s.n)
      ctx.restore()
    }
  }

  imports(access) {
    const yes = () => 1n
    const no = () => 0n
    return {
      __truncsfhf2: toHalf,
      __extendhfsf2: fromHalf,
      blood_ui_open: yes,
      blood_ui_capabilities: () => 3n | 8192n, // triangles, icons and CAP_A11Y
      blood_ui_gpu_fence: no,
      blood_ui_present_frame: (_host, ...a) => {
        const [q, nq, t, nt, i, ni, r, nr, x, , s, ns, , , c, nc] = a.map(Number)
        this.present(q, nq, t, nt, i, ni, r, nr, x, s, ns, c, nc)
        return 1n
      },
      blood_ui_measure_text: (_host, at, n, size, face) => this.measure(decoder.decode(new Uint8Array(this.memory(), at, n)), Number(face), size),
      blood_ui_field_offsets: no, // the package then places the caret with blood_ui_measure_text
      blood_ui_font_metrics: (_host, size, face, at, n) => {
        if (n < 4) return 0n
        this.probe.font = font(Number(face), size)
        const m = this.probe.measureText('H')
        new Float32Array(this.memory(), at, 4).set([m.fontBoundingBoxAscent, m.fontBoundingBoxDescent, 0, m.actualBoundingBoxAscent])
        return 4n
      },
      // The page does these itself.
      blood_ui_clipboard_read: no,
      blood_ui_clipboard_write: no,
      blood_ui_toggle_fullscreen: no,
      blood_ui_a11y_update: access,
      blood_ui_set_ime_cursor: yes,
      blood_ui_ime_commit: no,
      blood_ui_ime_preedit: no,
      blood_ui_set_min_size: yes,
      blood_ui_set_visible: yes,
      blood_ui_set_overlay_hits: yes,
    }
  }
}
