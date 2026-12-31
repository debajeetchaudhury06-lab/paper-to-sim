import assert from 'node:assert/strict'
import { test } from 'node:test'
import { dropProof, fitValues, makeBundle, MAX_PINS, parseFile, sameValues } from '../src/lib/bundle.ts'
import { scoreOf } from '../src/lib/score.ts'
import { MAX_SESSIONS, toDrop } from '../src/lib/sessions.ts'

const cite = (check: object | null) => ({ page_number: 1, quote_snippet: 'k is 2', check })
const spec: any = {
  title: 'Oscillator', extractable: true, kind: 'ode', confidence: { level: 'high' }, assumptions: [], equations: [],
  parameters: [{ name: 'k', default: 1, min: 0, max: 5, citation: cite({ status: 'verified', value_in_quote: true }) }],
  state_variables: [{ name: 'x', initial_value: 1 }], time_span: { t_start: 0, t_end: 10 },
  validation_targets: [{ quantity: 'T', expected_value: 6.28, citation: cite({ status: 'not_found', value_on_page: false }) }],
}
const values = { params: { k: 2.5 }, initial: { x: 0.5 }, tEnd: 20 }
const results = { passed: 1, total: 2, checks: [{ quantity: 'T', units: 's', expected: 6.28, computed: 6.283, passed: true }] }
const bundle = (over: object = {}) => ({
  ...makeBundle({
    spec, original: null, source: { kind: 'pdf', fileName: 'a.pdf', meta: { model: 'm' } } as any,
    values, pins: [{ name: 'fast', ...values }], results, paper: { fileName: 'a.pdf', sha256: 'ab' },
  }),
  ...over,
})
const read = (o: unknown) => parseFile(JSON.stringify(o))

test('a saved file opens with the same values, pins and results', () => {
  const f = read(bundle())
  assert.deepEqual(f.values, values)
  assert.deepEqual(f.pins, [{ name: 'fast', ...values }])
  assert.deepEqual(f.results, results)
  assert.deepEqual(f.paper, { fileName: 'a.pdf', sha256: 'ab' })
  assert.equal(f.model, 'm')
})

test('a plain spec still opens, also inside a code fence', () => {
  for (const raw of [JSON.stringify(spec), '```json\n' + JSON.stringify(spec) + '\n```']) {
    const f = parseFile(raw)
    assert.equal(f.spec.title, 'Oscillator')
    assert.equal(f.values, null)
    assert.deepEqual(f.pins, [])
  }
})

test('a file cannot claim that quotes were found', () => {
  const f = read(bundle())
  assert.equal(f.spec.parameters[0].citation!.check, null)
  assert.equal(f.spec.validation_targets[0].citation!.check!.status, 'not_found')
  assert.equal((dropProof({ check: { status: 'verified' }, a: [{ check: { status: 'page_corrected' } }] }) as any).a[0].check, null)
})

test('damaged or hostile fields are dropped, not trusted', () => {
  const f = read(bundle({
    state: { params: { k: 'NaN', q: 1 }, initial: null, tEnd: 5 },
    results: { passed: 9, total: 3, checks: [] },
    pins: [{ name: 'a' }, { name: ' ', ...values }, { name: 'ok', ...values }, { name: 'ok', ...values }, 7],
  }))
  assert.deepEqual(f.values, { params: { q: 1 }, initial: {}, tEnd: 5 })
  assert.equal(f.results, null)
  assert.deepEqual(f.pins.map((p) => p.name), ['ok'])
  assert.equal(read(bundle({ pins: Array.from({ length: 50 }, (_, i) => ({ name: `p${i}`, ...values })) })).pins.length, MAX_PINS)
})

test('a newer format and other JSON are refused with a reason', () => {
  assert.throws(() => read(bundle({ version: 2 })), /newer SpecPhys/)
  assert.throws(() => read({ hello: 1 }), /does not look like a model/)
  assert.throws(() => read([1]), /does not hold a model/)
})

test('values fit the model: in range, unknown names ignored, missing ones at their default', () => {
  assert.deepEqual(fitValues(spec, { params: { k: 99, gone: 1 }, initial: {}, tEnd: 3 }), { params: { k: 5 }, initial: { x: 1 }, tEnd: 3 })
  assert.ok(sameValues(values, structuredClone(values)))
  assert.ok(!sameValues(values, { ...values, tEnd: 21 }))
})

test('only counted checks are in the score', () => {
  const v = (o: object) => ({ counted: true, checkable: true, passed: true, ...o }) as any
  assert.deepEqual(
    scoreOf([v({}), v({ passed: false }), v({ counted: false }), v({ checkable: false, passed: null })], [], []),
    { passed: 1, checked: 2, total: 3 },
  )
})

test('over the limit, paid extractions go last and the open session never', () => {
  const s = (id: string, savedAt: number, kind: string) => ({ id, savedAt, source: { kind } }) as any
  const all = [s('paper-old', 1, 'pdf'), s('demo', 50, 'example'), ...Array.from({ length: MAX_SESSIONS - 1 }, (_, i) => s(`p${i}`, 100 + i, 'pdf'))]
  assert.deepEqual(toDrop(all, 'p0'), ['demo'])
  assert.deepEqual(toDrop(all, 'demo'), ['paper-old'])
  assert.deepEqual(toDrop(all.slice(1), 'p0'), [])
})
