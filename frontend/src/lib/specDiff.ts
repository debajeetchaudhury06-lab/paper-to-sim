import type { ModelSpec } from '../types'

/** One value that differs between the spec as loaded and the spec as edited. */
export interface SpecEdit {
  path: (string | number)[]
  label: string
  from: unknown
  to: unknown
}

type Json = Record<string | number, unknown>
const isObj = (v: unknown): v is Json => typeof v === 'object' && v !== null

/** Not edits to the model: review ticks, sources, and the app's own citation results. */
const SKIP = new Set(['reviewed', 'citation'])

/** What an array element is about: "beta", "dS/dt" (its state), or a check's quantity. */
function nameOf(el: unknown, i: number): string {
  if (isObj(el)) {
    for (const k of ['name', 'state', 'field', 'quantity', 'label', 'target']) {
      if (typeof el[k] === 'string' && el[k]) return el[k]
    }
  }
  return String(i + 1)
}

/**
 * Every individual edit, by walking both specs together. A list whose length changed (a check was
 * added or removed) counts as one edit, because its elements no longer line up.
 */
export function specEdits(original: ModelSpec, current: ModelSpec): SpecEdit[] {
  const out: SpecEdit[] = []
  const walk = (a: unknown, b: unknown, path: (string | number)[], label: string[]) => {
    if (Array.isArray(a) && Array.isArray(b)) {
      if (a.length !== b.length) out.push({ path, label: label.join(' · '), from: a, to: b })
      else a.forEach((x, i) => walk(x, b[i], [...path, i], isObj(x) ? [...label.slice(0, -1), nameOf(x, i)] : [...label, String(i + 1)]))
    } else if (isObj(a) && isObj(b) && !Array.isArray(a) && !Array.isArray(b)) {
      for (const k of new Set([...Object.keys(a), ...Object.keys(b)])) {
        if (SKIP.has(k)) continue
        // A Hamiltonian model's equations are derived from H, so they are never an edit of their own.
        if (path.length === 0 && k === 'equations' && current.kind === 'hamiltonian') continue
        walk(a[k], b[k], [...path, k], [...label, k.replaceAll('_', ' ')])
      }
    } else if ((a ?? null) !== (b ?? null)) {
      out.push({ path, label: label.join(' · '), from: a, to: b })
    }
  }
  walk(original, current, [], [])
  return out
}

/** The current spec with one edit put back to what the paper's spec had. */
export function revertEdit(current: ModelSpec, edit: SpecEdit): ModelSpec {
  const set = (node: unknown, [key, ...rest]: (string | number)[]): unknown => {
    const next = Array.isArray(node) ? [...node] : { ...(node as Json) }
    ;(next as Json)[key] = rest.length ? set((node as Json)[key], rest) : edit.from
    return next
  }
  return set(current, edit.path) as ModelSpec
}

export function showValue(v: unknown): string {
  if (v === null || v === undefined || v === '') return 'none'
  if (Array.isArray(v) && v.some(isObj)) return `${v.length} item${v.length === 1 ? '' : 's'}`
  return typeof v === 'object' ? JSON.stringify(v) : String(v)
}
