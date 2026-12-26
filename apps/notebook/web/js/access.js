// The WindowHost accessibility updates are deltas. Keep the DOM nodes (and their keyboard focus)
// alive between frames. The canvas handles pointer input, and Blood handles both kinds of activation.
const decoder = new TextDecoder()
const roles = { 5: 'heading', 6: 'note', 7: 'button', 9: 'switch', 12: 'radio', 13: 'img' }
const actionable = new Set([7, 9, 12])

export function controls(root, memory, send) {
  const nodes = new Map()
  const action = (id, kind) => send(17, kind, Number(BigInt.asIntN(32, id)), Number(BigInt.asIntN(32, id >> 32n)))
  const remove = (id) => {
    nodes.get(id)?.remove()
    nodes.delete(id)
  }
  return (_host, at, count, removed, nremoved, text, length, focus, changed) => {
    const bytes = memory()
    const data = new DataView(bytes)
    const read = (p) => {
      const from = data.getUint32(p, true)
      const n = data.getUint32(p + 4, true)
      if (from + n > Number(length)) throw new Error('invalid accessibility text range')
      return decoder.decode(new Uint8Array(bytes, (text >>> 0) + from, n))
    }
    for (let i = 0; i < Number(nremoved); i++) remove(data.getBigUint64((removed >>> 0) + i * 8, true))
    for (let i = 0; i < Number(count); i++) {
      const p = (at >>> 0) + i * 64
      const id = data.getBigUint64(p, true)
      const role = data.getUint8(p + 56)
      const flags = data.getUint8(p + 57)
      const name = read(p + 32) || read(p + 40)
      if (!name || !roles[role]) {
        remove(id)
        continue
      }
      let node = nodes.get(id)
      if (node?.getAttribute('role') !== roles[role]) {
        remove(id)
        node = document.createElement(actionable.has(role) ? 'button' : 'span')
        node.setAttribute('role', roles[role])
        if (role === 5) node.setAttribute('aria-level', '2')
        if (actionable.has(role)) {
          node.onclick = () => action(id, 1)
          node.onfocus = () => queueMicrotask(() => { if (document.activeElement === node) action(id, 2) })
        }
        nodes.set(id, node)
        root.append(node)
      }
      if (node.textContent !== name) node.textContent = name
      if (role === 9 || role === 12) node.setAttribute('aria-checked', String(!!(flags & 1)))
      if (actionable.has(role)) {
        node.disabled = !!(flags & 8)
        const [x, y, w, h] = [16, 20, 24, 28].map((offset) => data.getFloat32(p + offset, true))
        Object.assign(node.style, { left: x + 'px', top: y + 'px', width: w + 'px', height: h + 'px' })
      }
    }
    if (changed && root.contains(document.activeElement)) nodes.get(focus)?.focus({ preventScroll: true })
    return 1n
  }
}

// The cell editor uses UTF-8 byte offsets. The DOM selection uses UTF-16 code units.
export function editing(canvas, field, bytesAt, commit, send) {
  let composing = false
  let committed = false
  let active = false
  const sync = (at, n, anchor, caret, enabled) => {
    if (composing) return
    if (!enabled) {
      if (field === document.activeElement) canvas.focus({ preventScroll: true })
      active = false
      field.hidden = true
      return
    }
    const bytes = bytesAt(at, n)
    const text = decoder.decode(bytes)
    if (field.value !== text) field.value = text
    const offset = (k) => decoder.decode(bytes.subarray(0, k)).length
    const start = offset(Math.min(anchor, caret))
    const end = anchor === caret ? start : offset(Math.max(anchor, caret))
    const direction = anchor > caret ? 'backward' : 'forward'
    if (field.selectionStart !== start || field.selectionEnd !== end || (start !== end && direction !== field.selectionDirection)) {
      field.setSelectionRange(start, end, direction)
    }
    field.hidden = false
    if (!active || document.activeElement === canvas) field.focus({ preventScroll: true })
    active = true
  }
  field.oncompositionstart = () => { composing = true }
  field.oncompositionend = (e) => {
    composing = false
    // Some browsers deliver a final input for this same commit after compositionend.
    committed = true
    if (e.data) commit(e.data)
    setTimeout(() => { committed = false }, 0)
  }
  field.oninput = (e) => {
    if (composing || committed || e.isComposing) return
    if (e.inputType === 'deleteContentBackward') send(7, 0, 127, 0)
    else if (e.inputType === 'deleteContentForward') send(7, 0, 0xf728, 0)
    else if (e.inputType === 'insertLineBreak' || e.inputType === 'insertParagraph') send(7, 0, 13, 0)
    else if (e.data) commit(e.data)
  }
  return sync
}
