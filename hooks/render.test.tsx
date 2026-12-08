import { expect, test } from 'claude-code/testing'

// Synthetic report, shaped like `combos.py json` prints it.
const SAMPLE = "{\"model\":\"opusplan\",\"effort\":\"model default\",\"agents\":[{\"name\":\"scout\",\"model\":\"haiku\",\"effort\":\"medium\"},{\"name\":\"builder\",\"model\":\"sonnet\",\"effort\":\"high\"}],\"fable\":false,\"mode\":\"not available\",\"usage\":{\"windows\":[{\"label\":\"Today\",\"per\":{\"haiku\":1000,\"opus\":9000},\"total\":10000,\"sub\":2000,\"fresh\":5000,\"cread\":50000,\"agents\":{\"scout\":1}},{\"label\":\"Last 7 days\",\"per\":{\"sonnet\":3000,\"opus\":7000},\"total\":10000,\"sub\":1000,\"fresh\":5000,\"cread\":50000,\"agents\":{\"builder\":2,\"Explore\":3}}],\"ratings\":{\"up\":1,\"down\":0},\"projects\":[{\"name\":\"~/workspace/demo\",\"tokens\":8000},{\"name\":\"~ (home)\",\"tokens\":2000}],\"trend\":[{\"start\":\"06 Dec\",\"total\":10000,\"saved\":2000,\"current\":true,\"before\":false},{\"start\":\"29 Nov\",\"total\":9000,\"saved\":0,\"current\":false,\"before\":true}],\"routing_since\":\"08 Dec 15:49\"},\"limits\":{\"saved_at\":\"2026-12-08T16:00:00\",\"windows\":[{\"kind\":\"five_hour\",\"percentUsed\":40,\"resetsAt\":\"2099-01-01T00:00:00Z\"}]},\"pace\":{\"five_hour\":{\"rate\":10,\"source\":\"window average\"}}}"

const PANE = {
  plugin: 'combos', component: 'Pane', requestId: 'combos',
  props: { title: 'Model routing', isFocused: true, bodyColumns: 90, placement: 'dock',
    scroll: { offset: 0, bodyRows: 60 }, view: {} },
} as const

test('the pane draws every section without being skipped', async ($, on) => {
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', () => ({ value: { command: 'combos' } }))
  on('command.run', () => ({ text: '' }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.status', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }))
  on('session.usage', () => ({ value: { rateLimits: [], context: {}, startedAt: 0 } as any }))
  on('process.run', (_, e) => ({
    value: { exitCode: 0, stdout: e.argv.includes('json') ? SAMPLE : '[]', stderr: '' } as any,
  }))

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run({ command: 'combos', args: '' } as any)
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    for (const words of [/ROUTING/, /TOKENS/, /PROJECTS/, /WEEK BY WEEK/, /PLAN LIMITS/]) {
      expect((await ui.find({ type: 'Text', text: words }))?.text).toMatch(words)
    }
    await ui.unmount()
  }
})

test('the Expert button shows the main model and effort settings', async ($, on) => {
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', () => ({ value: { command: 'combos' } }))
  on('command.run', () => ({ text: '' }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.status', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }))
  on('session.usage', () => ({ value: { rateLimits: [], context: {}, startedAt: 0 } as any }))
  on('process.run', (_, e) => ({
    value: { exitCode: 0, stdout: e.argv.includes('json') ? SAMPLE : '[]', stderr: '' } as any,
  }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run({ command: 'combos', args: '' } as any)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /EXPERT/ })).toBeUndefined()
  await ui.press({ key: 'expert' })
  expect((await ui.find({ type: 'Text', text: /EXPERT/ }))?.text).toMatch(/EXPERT/)
  await ui.unmount()
})
