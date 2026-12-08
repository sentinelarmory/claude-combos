import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

const PANE = 'combos'

// Change the shape tag when a stored value's meaning changes.
const report = atom({ plugin: 'combos', key: 'report' } as const, '', { shape: 'report-json-1' })
const note = atom({ plugin: 'combos', key: 'note' } as const, '', { shape: 'note-1' })
// Plan usage windows (five_hour, seven_day) as JSON, from $.session.usage().
const limits = atom({ plugin: 'combos', key: 'limits' } as const, '', { shape: 'limits-1' })
// Whether the expert settings (main model, effort) are shown.
const expert = atom({ plugin: 'combos', key: 'expert' } as const, false, { shape: 'expert-1' })

// Model families in display order: saved ones first, then the ones that are not.
const ROWS: { key: string; label: string; saved: boolean; tag: string }[] = [
  { key: 'haiku', label: 'Haiku', saved: true, tag: 'saved' },
  { key: 'sonnet', label: 'Sonnet', saved: true, tag: 'saved' },
  { key: 'other', label: 'Other', saved: true, tag: 'non-Claude, no plan quota' },
  { key: 'opus', label: 'Opus', saved: false, tag: 'full quota' },
  { key: 'fable', label: 'Fable', saved: false, tag: 'premium' },
]
// Built-in agents that run on the main model (Opus), so they save nothing.
const ON_MAIN = ['Explore', 'general-purpose', 'Plan']

function human(n: number): string {
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)}G`
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)}M`
  if (n >= 1e3) return `${(n / 1e3).toFixed(1)}k`
  return String(Math.round(n))
}

function pct(part: number, whole: number): string {
  return whole ? `${Math.round((part * 100) / whole)}%` : '0%'
}

// Shades for the bar track and the striped rows, chosen to stand out on a grey pane.
// Pure greys only: the terminal draws in 256 colours, and a tinted grey can be dropped there.
const PANE_BG = '#3a3a3a'   // pane background, darker than the default grey
const TRACK = '#121212'     // empty part of a bar
const STRIPE = '#262626'    // every other row, darker than the background
// Section headings: light text on a dark band, readable on the grey pane.
const HEAD_FG = '#f5f5f5'
const HEAD_BG = '#121212'

// A bar with a dark track behind it, so the filled part and the rest are easy to tell apart.
// A thick bar for table rows, centred in the row: it leaves a gap above and below,
// so bars in rows above each other do not merge. The track uses the same glyph, darker.
function lightMeter(Text: any, part: number, whole: number, width: number, color: string) {
  const n = whole ? Math.max(part > 0 ? 1 : 0, Math.round((part * width) / whole)) : 0
  return (
    <Text>
      <Text color={color}>{'▬'.repeat(n)}</Text>
      <Text color={TRACK}>{'▬'.repeat(Math.max(0, width - n))}</Text>
    </Text>
  )
}

function meter(Text: any, part: number, whole: number, width: number, color: string) {
  const n = whole ? Math.max(part > 0 ? 1 : 0, Math.round((part * width) / whole)) : 0
  return (
    <Text>
      <Text color={color} backgroundColor={TRACK}>{'█'.repeat(n)}</Text>
      <Text backgroundColor={TRACK}>{' '.repeat(Math.max(0, width - n))}</Text>
    </Text>
  )
}

// Runs the helper script without a shell; returns its output or the error.
async function runScript($: EngineInterface, args: string[]): Promise<string> {
  try {
    const script = `${$.plugin.root}/scripts/combos.py`
    const { exitCode, stdout, stderr } = await $.process.run(['python3', script, ...args], {
      timeoutMs: 120000,
    })
    const out = (stdout || '').trimEnd()
    return exitCode === 0 ? out : `${out}\n! exit ${exitCode}: ${(stderr || '').trim()}`
  } catch (err) {
    return `! could not run scripts/combos.py: ${String(err)}`
  }
}

async function readLimits($: EngineInterface) {
  try {
    const { rateLimits } = await $.session.usage()
    if (rateLimits && rateLimits.length) {
      const json = JSON.stringify(rateLimits)
      await update($, limits, () => json)
      await runScript($, ['limits-save', json])
    }
  } catch {
    // No reading available; leave the last one.
  }
}

// Each read takes a ticket; only the newest may write the pane. A minute tick that started
// before a settings change can then never overwrite the changed values with older ones.
let ticket = 0

async function refresh($: EngineInterface) {
  const mine = ++ticket
  const json = await runScript($, ['json'])
  if (mine !== ticket) return
  await update($, report, () => json)
  await readLimits($)
}

function whenAt(ms: number): string {
  return new Date(ms).toLocaleString('en-GB', { weekday: 'short', hour: '2-digit', minute: '2-digit' })
}

function until(iso: string | undefined): string {
  if (!iso) return 'unknown'
  const ms = Date.parse(iso) - Date.now()
  if (!(ms > 0)) return 'now'
  const mins = Math.floor(ms / 60000)
  const d = Math.floor(mins / 1440)
  const h = Math.floor((mins % 1440) / 60)
  const m = mins % 60
  const at = new Date(Date.parse(iso)).toLocaleString('en-GB', {
    weekday: d > 0 ? 'short' : undefined, hour: '2-digit', minute: '2-digit',
  })
  return `${d > 0 ? `${d}d ` : ''}${h}h ${String(m).padStart(2, '0')}m (${at})`
}

// Time until a window is used up at the given pace, judged against its reset.
function runOut(p: number, rate: number | null | undefined, resetsAt: string | undefined) {
  if (!rate || rate <= 0) return { text: 'pace: not known yet', color: 'inactive' }
  const hours = (100 - p) / rate
  const at = Date.now() + hours * 3600000
  const reset = resetsAt ? Date.parse(resetsAt) : NaN
  if (!isNaN(reset) && at >= reset) return { text: 'pace: lasts until reset', color: 'success' }
  const early = !isNaN(reset) ? ` · ${Math.round((reset - at) / 3600000)}h before reset` : ''
  return { text: `pace: empty ${whenAt(at)}${early}`, color: hours < 1 ? 'error' : 'warning' }
}

function levelColor(p: number): string {
  return p >= 80 ? 'error' : p >= 50 ? 'warning' : 'success'
}

async function setFable($: EngineInterface, state: 'on' | 'off') {
  const msg = await runScript($, ['fable', state])
  await update($, note, () => msg)
  await refresh($)
}

// Runs one `combos.py set ...` change, shows what it did, and redraws.
async function change($: EngineInterface, args: string[]) {
  const msg = await runScript($, ['set', ...args])
  await update($, note, () => msg)
  await refresh($)
}

async function rate($: EngineInterface, value: 'up' | 'down') {
  const msg = await runScript($, ['rate', value])
  await update($, note, () => msg)
  await refresh($)
}

// Alert keys already toasted in this session, so each warning pops up once.
const toasted = new Set<string>()

// Reads the report and the warnings first, then updates the pane and the status line
// together, so both always show the same reading.
async function sync($: EngineInterface) {
  const mine = ++ticket
  const [json, raw] = await Promise.all([runScript($, ['json']), runScript($, ['alert'])])
  if (mine !== ticket) return
  await update($, report, () => json)
  showAlerts($, raw)
}

// Puts plan-limit warnings in the status line and toasts each new one once.
async function checkAlerts($: EngineInterface) {
  showAlerts($, await runScript($, ['alert']))
}

function showAlerts($: EngineInterface, raw: string) {
  let list: { key: string; text: string }[] = []
  try {
    list = JSON.parse(raw)
  } catch {
    return
  }
  $.ui.status(list.length ? list.map(a => a.text).join(' · ') : undefined)
  for (const a of list) {
    if (!toasted.has(a.key)) {
      toasted.add(a.key)
      $.ui.toast(`combos: ${a.text}`)
    }
  }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    void checkAlerts($)
    // Plan limits are per account and other sessions save new readings: pick them up
    // every minute, so the pane and the status line follow without pressing Refresh.
    $.clock.every(60000, () => sync($))
    await $.command.register({
      name: 'combos',
      description: 'Model routing menu: agents, Fable on/off, tokens saved',
    })
    return next(e)
  })

  // Keep the plan windows current: fires after each turn and when a window moves.
  on('session.measure', async ($, e, next) => {
    if (e.rateLimits && e.rateLimits.length) {
      const json = JSON.stringify(e.rateLimits)
      await update($, limits, () => json)
      await runScript($, ['limits-save', json])
      await sync($)
    }
    return next(e)
  })

  on('command.run', { command: 'combos' }, async ($, e) => {
    const args = e.args.trim().toLowerCase().split(/\s+/).filter(Boolean)
    if (args[0] === 'fable' && (args[1] === 'on' || args[1] === 'off')) {
      return { text: await runScript($, ['fable', args[1]]), isTextDisplayOnly: true }
    }
    if (args[0] === 'text') {
      return { text: await runScript($, ['status']), isTextDisplayOnly: true }
    }
    if (args[0] === 'usage') {
      return { text: await runScript($, ['usage']), isTextDisplayOnly: true }
    }
    if (args[0] === 'rate' && (args[1] === 'up' || args[1] === 'down')) {
      return { text: await runScript($, ['rate', args[1], ...args.slice(2)]), isTextDisplayOnly: true }
    }
    await update($, note, () => '')
    await refresh($)
    const opened = await $.ui.open({ id: PANE, title: 'Model routing', focus: true, closeOnEscape: true, backgroundColor: PANE_BG })
    if (!opened.isPlaced) {
      return { text: await runScript($, ['status']), isTextDisplayOnly: true }
    }
    return { text: 'Model routing menu opened (Esc closes).', isTextDisplayOnly: true }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const raw = await read($, report)
    const msg = await read($, note)
    let d: any = null
    try {
      d = raw ? JSON.parse(raw) : null
    } catch {
      d = null
    }
    if (!d) {
      return (
        <Box flexDirection="column">
          <Text>{raw ? 'Could not read the report:' : 'Loading...'}</Text>
          {raw ? <Text color="error">{raw}</Text> : null}
          <Button role="dismiss" onPress={() => $.ui.close({ id: PANE })}>Close</Button>
        </Box>
      )
    }
    const fableOn: boolean = d.fable
    const showExpert = await read($, expert)
    const windows: any[] = d.usage?.windows ?? []
    const week = windows[1]
    const ownAgents = new Set((d.agents as any[]).map(a => a.name))
    let wins: any[] = []
    try {
      wins = JSON.parse((await read($, limits)) || '[]')
    } catch {
      wins = []
    }
    // Plan limits are per account: use the saved reading (the newest from any session)
    // when there is one; this session's own reading only fills in when nothing is saved.
    let seenAt = ''
    if (d.limits?.windows?.length) {
      wins = d.limits.windows
      seenAt = String(d.limits.saved_at ?? '').replace('T', ' ').slice(11, 16)
    }
    const LABELS: Record<string, string> = { five_hour: 'Session (5h)', seven_day: 'Week' }

    return (
      <Box flexDirection="column">
        <Box flexDirection="column" borderStyle="double" borderColor="claude" paddingX={1}>
          <Text dimColor italic>  S e n t i n e l   A I   S y s t e m s   p r e s e n t s . . .</Text>
          <Text bold color="claude">  █▀▀ █▀█ █▀▄▀█ █▄▄ █▀█ █▀</Text>
          <Text bold color="claude">  █▄▄ █▄█ █ ▀ █ █▄█ █▄█ ▄█   <Text color="warning">for Claude Code CLI</Text><Text dimColor>  · yeehaw 🤠</Text></Text>
        </Box>
        <Text>
          <Text bold color={HEAD_FG} backgroundColor={HEAD_BG}> ROUTING & SETTINGS </Text>
          <Text dimColor>  press a </Text><Text color="suggestion">[ blue ]</Text><Text dimColor> value to change it</Text>
        </Text>
        <Box flexDirection="row">
          <Box width={10}><Text dimColor>Main</Text></Box>
          <Text>{d.model} </Text>
          <Text dimColor>· effort {d.effort === 'model default' ? 'default' : d.effort}</Text>
          {d.mode && d.mode !== 'not available' ? <Text dimColor> · mode {d.mode}</Text> : null}
          <Text>  </Text>
          <Button key="expert" variant="primary" onPress={() => update($, expert, v => !v)}>{showExpert ? 'Expert ▾' : 'Expert ▸'}</Button>
        </Box>
        {showExpert ? (
          <Box flexDirection="row" backgroundColor={HEAD_BG}>
            <Text color="warning"> EXPERT </Text>
            <Text dimColor> main model </Text>
            <Button key="set-main" variant="primary" onPress={() => change($, ['main'])}>{String(d.model)}</Button>
            <Text dimColor>  effort </Text>
            <Button key="set-effort" variant="primary" onPress={() => change($, ['effort'])}>{String(d.effort === 'model default' ? 'default' : d.effort)}</Button>
            <Text dimColor>  for every new session</Text>
          </Box>
        ) : null}
        {(d.agents as any[]).map((a, i) => (
          <Box flexDirection="row" backgroundColor={i % 2 ? undefined : STRIPE}>
            <Box width={10}><Text dimColor>Agent</Text></Box>
            <Box width={11}><Text>{a.name}</Text></Box>
            <Box width={12}>
              <Button key={`set-agent-${a.name}`} variant="primary" onPress={() => change($, ['agent', a.name])}>{String(a.model)}</Button>
            </Box>
            <Box width={8}><Text dimColor>{a.effort}</Text></Box>
            <Text dimColor wrap="truncate-end">{a.about ?? ''}</Text>
          </Box>
        ))}
        <Box flexDirection="row">
          <Box width={10}><Text dimColor>Fable</Text></Box>
          <Box width={20}>
            <Button key="set-fable" variant="primary" onPress={() => setFable($, fableOn ? 'off' : 'on')}>{fableOn ? 'ON' : 'OFF'}</Button>
          </Box>
          <Text dimColor wrap="truncate-end">oracle agent on Fable, for the hardest problems</Text>
        </Box>
        <Box flexDirection="row" backgroundColor={STRIPE}>
          <Box width={10}><Text dimColor>Warn at</Text></Box>
          <Box width={20}>
            <Button key="set-alert" variant="primary" onPress={() => change($, ['alert'])}>{`${d.alert_percent ?? 80}%`}</Button>
          </Box>
          <Text dimColor wrap="truncate-end">warn in the status line above this</Text>
        </Box>

        {windows.map(w => {
          const savedT = ROWS.filter(r => r.saved).reduce((s, r) => s + (w.per[r.key] ?? 0), 0)
          const notT = w.total - savedT
          return (
            <Box flexDirection="column" marginTop={1}>
              <Text>
                <Text bold color={HEAD_FG} backgroundColor={HEAD_BG}> TOKENS · {w.label.toUpperCase()} </Text>
                <Text> {human(w.total)} </Text>
                <Text dimColor>(+{human(w.cread)} cache reads)</Text>
              </Text>
              {ROWS.filter(r => (w.per[r.key] ?? 0) > 0).map((r, i) => {
                const n = w.per[r.key] ?? 0
                return (
                  <Box flexDirection="row" backgroundColor={i % 2 ? undefined : STRIPE}>
                    <Box width={3}><Text color={r.saved ? 'success' : 'warning'} dimColor={!n}>{r.saved ? '✔' : '✘'}</Text></Box>
                    <Box width={10}><Text dimColor={!n}>{r.label}</Text></Box>
                    <Box width={9}><Text dimColor={!n}>{human(n)}</Text></Box>
                    <Box width={6}><Text dimColor={!n}>{pct(n, w.total)}</Text></Box>
                    <Box width={22}>{lightMeter(Text, n, w.total, 20, r.saved ? 'success' : 'warning')}</Box>
                    <Text dimColor>{r.tag}</Text>
                  </Box>
                )
              })}
              <Box flexDirection="row">
                <Text bold color="success">Saved {pct(savedT, w.total)} ({human(savedT)})</Text>
                <Text>   </Text>
                <Text bold color="warning">Not saved {pct(notT, w.total)} ({human(notT)})</Text>
                <Text dimColor>   subagents {pct(w.sub, w.total)} · cache {pct(w.cread, w.fresh + w.cread)}</Text>
              </Box>
            </Box>
          )
        })}

        {week ? (
          <Box flexDirection="column" marginTop={1}>
            <Text bold color={HEAD_FG} backgroundColor={HEAD_BG}> AGENT RUNS · {String(week.label).toUpperCase()} </Text>
            <Text>
              <Text dimColor>Yours   </Text>
              {Object.entries(week.agents as Record<string, number>)
                .filter(([k]) => ownAgents.has(k))
                .map(([k, v]) => `${k} ${v}`)
                .join('  ') || 'none yet'}
            </Text>
            <Text>
              <Text dimColor>On Opus </Text>
              <Text color="warning">
                {Object.entries(week.agents as Record<string, number>)
                  .filter(([k]) => ON_MAIN.includes(k))
                  .map(([k, v]) => `${k} ${v}`)
                  .join('  ') || 'none'}
              </Text>
              <Text dimColor>  (built-in, saves nothing)</Text>
            </Text>
          </Box>
        ) : null}

        {(d.usage?.projects ?? []).length ? (
          <Box flexDirection="column" marginTop={1}>
            <Text bold color={HEAD_FG} backgroundColor={HEAD_BG}> PROJECTS · LAST 7 DAYS </Text>
            {(() => {
              const rows: any[] = d.usage.projects
              const sum = rows.reduce((a, r) => a + r.tokens, 0)
              return rows.map((r, i) => (
                <Box flexDirection="row" backgroundColor={i % 2 ? undefined : STRIPE}>
                  <Box width={34}><Text wrap="truncate-end">{r.name}</Text></Box>
                  <Box width={9}><Text>{human(r.tokens)}</Text></Box>
                  <Box width={6}><Text>{pct(r.tokens, sum)}</Text></Box>
                  {lightMeter(Text, r.tokens, sum, 20, 'suggestion')}
                </Box>
              ))
            })()}
          </Box>
        ) : null}

        {(d.usage?.trend ?? []).length ? (
          <Box flexDirection="column" marginTop={1}>
            <Text>
              <Text bold color={HEAD_FG} backgroundColor={HEAD_BG}> ON CHEAPER MODELS · WEEK BY WEEK </Text>
              <Text dimColor>  routing since {d.usage.routing_since}</Text>
            </Text>
            {(d.usage.trend as any[]).map((t, i) => (
              <Box flexDirection="row" backgroundColor={i % 2 ? undefined : STRIPE}>
                <Box width={14}><Text bold={t.current} dimColor={t.before}>{t.current ? 'this week' : `wk ${t.start}`}</Text></Box>
                <Box width={9}><Text dimColor>{human(t.total)}</Text></Box>
                <Box width={6}><Text color={t.before ? undefined : 'success'} dimColor={t.before}>{pct(t.saved, t.total)}</Text></Box>
                {lightMeter(Text, t.saved, t.total, 20, t.before ? 'inactive' : 'success')}
                <Text dimColor>{t.before ? '  baseline, before routing' : t.current ? '  with routing (part of week)' : ''}</Text>
              </Box>
            ))}
          </Box>
        ) : null}

        {msg ? <Text dimColor>{msg}</Text> : null}
        <Box flexDirection="row" gap={2} marginTop={1}>
          <Button onPress={() => rate($, 'up')}>{`Good 👍 ${d.usage?.ratings?.up ?? 0}`}</Button>
          <Button onPress={() => rate($, 'down')}>{`Bad 👎 ${d.usage?.ratings?.down ?? 0}`}</Button>
          <Button onPress={() => refresh($)}>Refresh</Button>
          <Button role="dismiss" onPress={() => $.ui.close({ id: PANE })}>Close</Button>
        </Box>
        <Box flexDirection="column" marginTop={1}>
          <Text>
            <Text bold color={HEAD_FG} backgroundColor={HEAD_BG}> PLAN LIMITS </Text>
            {seenAt ? <Text dimColor> (reading {seenAt}) </Text> : null}
          </Text>
          {wins.length === 0 ? (
            <Text dimColor>No reading yet: it arrives with the first reply from Claude in any session.</Text>
          ) : null}
          {wins.map(w => {
            // A window whose reset time has passed starts again at 0 until a new reading comes.
            const isReset = !!w.resetsAt && Date.parse(w.resetsAt) <= Date.now()
            const p = isReset ? 0 : Math.max(0, Math.min(100, Number(w.percentUsed) || 0))
            return (
              <Box flexDirection="column">
                <Box flexDirection="row">
                  <Box width={14}><Text bold>{LABELS[w.kind] ?? w.kind}</Text></Box>
                  {meter(Text, p, 100, 30, levelColor(p))}
                  <Text bold color={levelColor(p)}> {p}%</Text>
                  <Text dimColor>{isReset ? '  reset: new window, waiting for a reading' : `  resets in ${until(w.resetsAt)}`}</Text>
                </Box>
                {(() => {
                  const pc = isReset ? undefined : d.pace?.[w.kind]
                  const r = runOut(p, pc?.rate, w.resetsAt)
                  return (
                    <Box flexDirection="row">
                      <Box width={14}><Text> </Text></Box>
                      <Text color={r.color}>{r.text}</Text>
                      {pc?.rate ? (
                        <Text dimColor>  {pc.rate.toFixed(1)}%/h{pc.source === 'recent' ? '' : ' avg'}</Text>
                      ) : null}
                    </Box>
                  )
                })()}
              </Box>
            )
          })}
        </Box>
      </Box>
    )
  })
}
