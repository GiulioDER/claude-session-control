import { expect, test } from 'claude-code/testing'

const PANE = {
  plugin: 'session-control',
  component: 'Pane',
  requestId: 'session-control',
  surface: 'desktop',
  props: {
    title: 'Session control',
    isFocused: false,
    bodyColumns: 40,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 20 },
    view: {},
  },
} as const

// The app's own answer when list_sessions output passes the tool-output cap, as the
// status tool reported it on 2026-11-29 for `limit: 200` over ~100 open sessions.
const OVER_CAP =
  'Error: result (73,459 characters across 1,935 lines) exceeds maximum allowed tokens. Output has been saved to C:\\x.txt'
const CAP_ROWS = 60

const fixture = () => [
  { sessionId: 'local_a', title: 'A', isArchived: false, isRunning: true },
  { sessionId: 'local_b', title: 'B', isArchived: false, isRunning: true },
  { sessionId: 'local_c', title: 'C', isArchived: false, isRunning: false },
  { sessionId: 'local_d', title: 'D', isArchived: true, isRunning: true },
]

type Row = ReturnType<typeof fixture>[number]

type Call = { tool: string; session_id?: string; message?: string; limit?: number; group?: string }

type Body = Extract<Parameters<typeof test>[1], (...args: never[]) => unknown>

const NOW = 1_700_000_000_000

// The controller's own desktop id in these fixtures, and the app's answer when a session
// tool names the calling session (seen in the bar log on 2026-11-29).
const SELF_ID = 'local_me'
const REFUSE_SELF = 'refusing to send a message to the current session'

/**
 * The fixture's home folder, rooted on every host the tests run on.
 * The engine resolves every fs path against the host before a hook sees it, and the sandbox tells
 * a test nothing about the host. Seen 2026-11-30 with claude 2.1.323 on Windows: a home of `C:/h`,
 * `/h` or `relative/h` reaches fs.exists as `C:\h\...`. On Linux and macOS `C:/h` is not
 * absolute, so it resolves under the working folder; a Linux run on 2026-11-30 failed 20 bridge
 * tests that way.
 */
const HOME = '/h'
const BRIDGE = `${HOME}/.claude/session-control`

/**
 * Invariant: a path the engine resolved keys the same file as the fixture's `${BRIDGE}/...` on
 * Windows, Linux and macOS: forward slashes, and no drive, which Windows adds to a rooted path.
 * Red proof 2026-11-30 on Windows: `norm` without its drive strip fails 21 tests (16 in their
 * assertions, 5 on the 5 s timeout), the same bridge tests; register.tsx with the bridge
 * as `'.claude/session-control'` (home dropped) fails 20 (15 in their assertions, 5 timeouts).
 */
const norm = (path: unknown) => String(path).replaceAll('\\', '/').replace(/^[A-Za-z]:\//, '/')

const system: { os: string | undefined; home: string | undefined } = { os: 'Windows_NT', home: HOME }

type Hold = { onSend: (files: Map<string, string>) => Promise<void> }

const reads: { count: number; waiters: { at: number; done: () => void }[] } = { count: 0, waiters: [] }

/** The engine clock each test starts at NOW; a test may move it on. */
const clock = { now: NOW }

const checks: { count: number; waiters: { at: number; done: () => void }[] } = { count: 0, waiters: [] }

/** Resolves once the mod has looked for command.json `n` more times, file or no file. */
const commandChecks = (n: number) =>
  new Promise<void>(done => {
    checks.waiters.push({ at: checks.count + n, done })
  })

/** Resolves once the mod has read command.json `n` more times (its 1 s command timer). */
const commandReads = (n: number) =>
  new Promise<void>(done => {
    reads.waiters.push({ at: reads.count + n, done })
  })

/**
 * configSeq: the next reads of config.json answer these texts in turn, then the file itself.
 * holdSlowTicks: the 5 s timers (poll, lease) never fire after session start.
 */
type Options = {
  configSeq?: string[]
  holdSlowTicks?: boolean
  onSleep?: (files: Map<string, string>) => void
  onTool?: (tool: string, files: Map<string, string>) => void
  /** The bar prints nothing until this settles, as the real bar prints nothing while it runs. */
  barOutput?: Promise<void>
}

function engine(on: Parameters<Body>[1], sessions: Row[], failFor: string[] = [], hold?: Hold, options: Options = {}) {
  const configSeq = options.configSeq ?? []
  const calls: Call[] = []
  const store = new Map<string, unknown>()
  const files = new Map<string, string>()
  on('tool.call', async (_, e) => {
    const call = e as unknown as Call
    calls.push({ tool: call.tool, session_id: call.session_id, message: call.message, limit: call.limit, group: call.group })
    options.onTool?.(call.tool, files)
    if (hold !== undefined && call.tool.endsWith('send_message')) {
      const pending = hold
      hold = undefined
      await pending.onSend(files)
    }
    if (call.tool.endsWith('list_sessions')) {
      const listed = call.group === undefined ? sessions : sessions.filter(r => (r as { group?: string }).group === call.group)
      const text = (call.limit ?? 20) > CAP_ROWS ? OVER_CAP : JSON.stringify(listed)

      return { result: {}, text }
    }
    if (call.session_id === SELF_ID && !call.tool.endsWith('list_sessions')) {
      return { result: {}, text: `Message not delivered: ${REFUSE_SELF}`, isError: true }
    }
    if (call.session_id !== undefined && failFor.includes(call.session_id)) {
      return { result: {}, text: 'Error: session is not reachable', isError: true }
    }

    return { result: {}, text: 'ok (delivery: queued)' }
  })
  on('store.get', (_, e) => ({ value: store.get(e.key) }))
  on('store.set', (_, e) => {
    store.set(e.key, e.value)

    return { value: undefined }
  })
  on('store.delete', (_, e) => {
    store.delete(e.key)

    return { value: undefined }
  })
  clock.now = NOW
  on('clock.now', () => ({ value: clock.now }))
  on('clock.sleep', () => {
    options.onSleep?.(files)

    return { value: undefined }
  })
  const held: (() => void)[] = []
  const timers = { isOver: false }
  on('clock.every', (_, e) => {
    if (timers.isOver) return { deny: 'test over' }
    if (options.holdSlowTicks !== true || (e as { ms: number }).ms !== 5000) return { value: undefined }

    return new Promise<{ deny: string }>(done => held.push(() => done({ deny: 'test over' })))
  })
  /** Ends every interval: held ones and the next period of the others are refused. */
  const stopTimers = () => {
    timers.isOver = true
    for (const release of held.splice(0)) release()
  }
  const submits: string[] = []
  const aborts: string[] = []
  on('prompt.submit', (_, e) => {
    submits.push(e.text)

    return { text: e.text }
  })
  on('turn.abort', (_, e) => {
    aborts.push(e.turnId)

    return { value: undefined }
  })
  on('turn.start', (_, e) => e)
  on('turn.complete', (_, e) => ({ text: e.answer }))
  on('classic.PermissionRequest', () => ({}))
  on('classic.PostToolUse', () => ({}))
  on('classic.PostToolUseFailure', () => ({}))
  on('session.id', () => ({ value: 'cli-me' }))
  on('env.get', (_, e) => ({ value: e.name === 'OS' ? system.os : system.home }))
  on('fs.exists', (_, e) => {
    if (norm(e.path).endsWith('/command.json')) {
      checks.count += 1
      for (const w of checks.waiters.filter(w => checks.count >= w.at)) w.done()
      checks.waiters = checks.waiters.filter(w => checks.count < w.at)
    }

    return { value: files.has(norm(e.path)) }
  })
  on('fs.read', (_, e) => {
    if (norm(e.path).endsWith('/command.json')) {
      reads.count += 1
      for (const w of reads.waiters.filter(w => reads.count >= w.at)) w.done()
      reads.waiters = reads.waiters.filter(w => reads.count < w.at)
    }
    if (norm(e.path).endsWith('/config.json') && configSeq.length > 0) return { value: configSeq.shift() }
    const text = files.get(norm(e.path))
    if (text === undefined) throw new Error('missing')

    return { value: text }
  })
  on('fs.write', (_, e) => {
    files.set(norm(e.path), String(e.text))

    return { value: undefined }
  })
  on('command.register', () => ({ value: { command: 'session-control' } }))
  on('tool.register', () => ({ value: { tool: 'mcp__session-control__status' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  const spawns: string[][] = []
  on('process.spawn', async function* (_, e) {
    spawns.push([...e.argv])
    await options.barOutput

    return { value: { code: 0, signal: null } }
  })

  return { calls, store, files, spawns, stopTimers, submits, aborts }
}

const sentTo = (calls: Call[], tool: string) => calls.filter(c => c.tool.endsWith(tool)).map(c => c.session_id)

/** The sessions sent Stop's message; Pause interrupts turns too, so stop_session alone does not say Stop ran. */
const stopsSent = (calls: Call[]) =>
  calls.filter(c => c.tool.endsWith('send_message') && c.message?.includes('STOP')).map(c => c.session_id)

/**
 * Invariant: the second press of Stop interrupts every running session, the first none.
 * Red proof 2026-11-29: pressConfirmed without the armed check fails on `toEqual([])`;
 * listSessions without the `!r.isArchived` filter fails with local_d stopped.
 */
test('one press on Stop interrupts nothing; a second press stops every running session', async ($, on) => {
  const { calls } = engine(on, fixture())
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'stop' })
  expect(sentTo(calls, 'stop_session')).toEqual([])
  expect((await ui.find({ type: 'Button', key: 'stop' }))?.text).toBe('Confirm stop')

  await ui.press({ key: 'stop' })
  expect(sentTo(calls, 'stop_session')).toEqual(['local_a', 'local_b'])
  await ui.unmount()
})

/**
 * Invariant: the session list is asked for with a limit whose answer fits under the app's
 * tool-output cap, so the control reaches the sessions at all.
 * Red proof 2026-11-29: LIST_LIMIT set back to 200 makes list_sessions answer OVER_CAP and
 * this test fails with no session paused (the defect the user saw in the app).
 */
test('Pause reaches every running session when many sessions are open', async ($, on) => {
  const { calls } = engine(on, fixture())
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'pause' })
  expect(sentTo(calls, 'send_message')).toEqual(['local_a', 'local_b'])
  await ui.unmount()
})

/**
 * Invariant: one session that refuses the control does not keep it from the others.
 * Red proof 2026-11-29: eachSession without its per-session try (the loop throwing on the
 * first failure) fails with only local_a attempted and local_b never messaged.
 * Red proof 2026-12-01: eachSession letting a failed Pause interrupt skip the handoff request
 * (the first draft of the interrupting Pause) fails on `toEqual(['local_a', 'local_b'])` with
 * ['local_b'].
 */
test('a session that fails does not stop the control reaching the rest', async ($, on) => {
  const { calls, store } = engine(on, fixture(), ['local_a'])
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'pause' })
  expect(sentTo(calls, 'send_message')).toEqual(['local_a', 'local_b'])
  expect(store.get('paused')).toEqual(['local_b'])
  expect((await ui.find({ type: 'Text', text: /paused 1 of 2/ }))?.text).toContain('failed')
  await ui.unmount()
})

/**
 * Invariant: Pause messages running sessions only; one press of Resume messages the paused
 * ones that are idle.
 * Red proof 2026-11-29: the Resume Button wired to the old two-press confirm fails with no
 * session resumed after one press.
 * Red proof 2026-11-29: doPause over every open session fails with local_c messaged.
 */
test('Pause messages each running session once; Resume on one press messages the paused ones', async ($, on) => {
  const sessions = fixture()
  const { calls, store } = engine(on, sessions)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'pause' })
  const paused = calls.filter(c => c.tool.endsWith('send_message'))
  expect(paused.map(c => c.session_id)).toEqual(['local_a', 'local_b'])
  expect(paused[0]?.message).toContain('~/.claude/handoff/local_a.md')
  expect(store.get('paused')).toEqual(['local_a', 'local_b'])

  for (const s of sessions) s.isRunning = false
  calls.length = 0
  await ui.press({ key: 'resume' })
  const resumed = calls.filter(c => c.tool.endsWith('send_message'))
  expect(resumed.map(c => c.session_id)).toEqual(['local_a', 'local_b'])
  expect(resumed[0]?.message).toContain('RESUME')
  // Red proof 2026-11-30: resumeText without its cut-off subagent sentence fails here.
  expect(resumed[0]?.message).toContain('start a fresh one for its task instead of resuming the old one')
  expect(store.get('paused')).toEqual([])
  await ui.unmount()
})

/**
 * Invariant: sessions working when the controller last ran are resumed after a crash.
 * Red proof 2026-11-29: noteCrash without the KEY_RECOVER write fails, `recover` undefined.
 */
test('Resume also restarts sessions that were working when the controller last ran', async ($, on) => {
  const sessions = fixture().map(s => ({ ...s, isRunning: false }))
  const { calls, store } = engine(on, sessions)
  store.set('heartbeat', NOW - 120_000)
  store.set('lastRunning', ['local_b', 'local_c'])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  expect(store.get('recover')).toEqual(['local_b', 'local_c'])

  const ui = await $.ui.mount(PANE)
  await ui.press({ key: 'resume' })
  expect(sentTo(calls, 'send_message')).toEqual(['local_b', 'local_c'])
  await ui.unmount()
})

/**
 * Invariant: the count is the running, non-archived sessions.
 * Red proof 2026-11-29: listSessions without the `!r.isArchived` filter shows 3.
 */
test('the count shows sessions that are working, archived ones left out', async ($, on) => {
  engine(on, fixture())
  const ui = await $.ui.mount(PANE)
  await ui.press({ key: 'pause' })

  expect((await ui.find({ type: 'Text', text: /^2$/ }))?.text).toBe('2')
  await ui.unmount()
})

type Scan = {
  scannedAt: number
  working: { sessionId: string; cliIds: string[]; subagents: number; reasons: string[] }[]
  sessions?: { sessionId: string; cliIds: string[] }[]
}

async function asController($: Parameters<Body>[0], files: Map<string, string>, scan: Scan) {
  files.set(`${BRIDGE}/activity.json`, JSON.stringify(scan))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
}

const BACKGROUND = { sessionId: 'local_c', cliIds: ['cli-c'], subagents: 2, reasons: ['2 subagents'] }
const SELF = { sessionId: 'local_me', cliIds: ['cli-me'], subagents: 0, reasons: ['transcript'] }

/**
 * Invariant: a session the app calls idle but whose subagents still run counts as working
 * and gets Pause; so does this session (the controller) while it works, last; a stale scan
 * adds nobody.
 * Red proof 2026-11-29: findWorking without the activity merge (turns only) fails with
 * nothing paused; without the ACTIVITY_FRESH_MS check the stale test pauses local_c.
 * Against register.tsx at e52a10e it fails on `toEqual(['local_c'])` with local_me sent a
 * message the app refuses for the calling session.
 */
test('a session busy only with subagents is paused, and so is this one', async ($, on) => {
  const sessions = fixture().map(s => ({ ...s, isRunning: false }))
  const { calls, files, submits } = engine(on, sessions)
  await asController($, files, { scannedAt: NOW, working: [SELF, BACKGROUND] })
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'pause' })
  expect(sentTo(calls, 'send_message')).toEqual(['local_c'])
  expect(submits).toHaveLength(1)
  expect(submits[0]).toContain('~/.claude/handoff/local_me.md')
  expect((await ui.find({ type: 'Text', text: /paused/ }))?.text).not.toContain('failed')
  expect((await ui.find({ type: 'Text', text: /subagents/ }))?.text).toBe('working, 2 subagents')
  await ui.unmount()
})

/**
 * Invariant: a command the bar writes while another action runs is carried out once that
 * action ends, not marked done and dropped.
 * Red proof 2026-11-29 against the pre-fix register.tsx (snapshot of 48ae74c): fails on
 * `toEqual(['local_a', 'local_b'])` with no stop_session at all, because checkCommand
 * stored the id as handled before runAction returned on `busy`. Since Pause interrupts turns
 * too (2026-12-01) the assertion counts Stop's messages rather than stop_session calls.
 */
test('a Stop sent from the bar during a Pause runs after the Pause', async ($, on) => {
  const stop = JSON.stringify({ id: 'cmd-stop', action: 'stop', at: NOW })
  const { calls } = engine(on, fixture(), [], {
    onSend: async files => {
      files.set(`${BRIDGE}/command.json`, stop)
      await commandReads(3)
    },
  })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'pause' })
  await commandReads(5)
  expect(stopsSent(calls)).toEqual(['local_a', 'local_b'])
  await ui.unmount()
})

/**
 * Invariant: a command that waited behind a long action is not dropped as stale; its age
 * counts from when that action ended.
 * Red proof 2026-11-29 against the pass-1 snapshot of register.tsx (FIX-002 as first
 * written): fails on `toEqual(['local_a', 'local_b'])` with no stop_session, because the
 * TTL counted from the bar's write and the 20 s Pause outlived it (FA-1-5).
 */
test('a Stop that waited behind a long Pause still runs', async ($, on) => {
  const stop = JSON.stringify({ id: 'cmd-late', action: 'stop', at: NOW })
  const { calls } = engine(on, fixture(), [], {
    onSend: async files => {
      files.set(`${BRIDGE}/command.json`, stop)
      await commandReads(3)
      clock.now = NOW + 20_000
    },
  })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'pause' })
  await commandReads(5)
  expect(stopsSent(calls)).toEqual(['local_a', 'local_b'])
  await ui.unmount()
})

/**
 * Invariant: a config.json that cannot be read as JSON stops Pause and Stop and says why;
 * it never widens them from the configured group to every session.
 * Red proof 2026-11-29 against the pre-fix register.tsx (snapshot of 48ae74c): fails on
 * `toEqual([])` with local_a and local_b paused, because readScope answered a parse error
 * with "no group".
 */
test('an unreadable config.json stops the controls instead of widening them', async ($, on) => {
  const { calls, files } = engine(on, fixture())
  files.set(`${BRIDGE}/config.json`, '{"group": "test",}')
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'pause' })
  expect(sentTo(calls, 'send_message')).toEqual([])
  expect((await ui.find({ type: 'Text', text: /pause failed/ }))?.text).toContain('config.json')
  await ui.unmount()
})

test('a stale activity scan adds no session', async ($, on) => {
  const sessions = fixture().map(s => ({ ...s, isRunning: false }))
  const { calls, files } = engine(on, sessions)
  await asController($, files, { scannedAt: NOW - 60_000, working: [BACKGROUND] })
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'pause' })
  expect(sentTo(calls, 'send_message')).toEqual([])
  await ui.unmount()
})

/**
 * Invariant: Stop interrupts a session in a turn and tells every working session to stop
 * its subagents and background tasks, since the app's stop leaves an idle session's alone.
 * Red proof 2026-11-29: eachSession without the stopText message fails with no message to
 * local_c; stopping every target with stop_session fails with local_c in stop_session.
 */
test('Stop interrupts turns and tells background work to stop', async ($, on) => {
  const sessions = fixture().map(s => ({ ...s, isRunning: s.sessionId === 'local_a' }))
  const { calls, files } = engine(on, sessions)
  await asController($, files, { scannedAt: NOW, working: [BACKGROUND] })
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'stop' })
  await ui.press({ key: 'stop' })
  expect(sentTo(calls, 'stop_session')).toEqual(['local_a'])
  expect(sentTo(calls, 'send_message')).toEqual(['local_a', 'local_c'])
  expect(calls.find(c => c.session_id === 'local_c')?.message).toContain('TaskStop')
  await ui.unmount()
})

/**
 * Invariant: while another live session holds the lease, this session controls nothing;
 * once that lease goes stale, this session takes it.
 * Red proof 2026-11-29: tryLead without the `isFree` check (always taking the lease) fails
 * the first test with this session polling; tryLead without the LEASE_STALE_MS age test
 * (a lease never expiring) fails the second with no poll.
 */
test('a live lease held by another session keeps this one quiet', async ($, on) => {
  const { calls, files } = engine(on, fixture())
  files.set(`${BRIDGE}/lease.json`, JSON.stringify({ sessionId: 'cli-other', heartbeatAt: NOW - 2_000 }))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  expect(sentTo(calls, 'list_sessions')).toEqual([])
  expect(JSON.parse(files.get(`${BRIDGE}/lease.json`) ?? '{}').sessionId).toBe('cli-other')
})

test('a stale lease is taken over', async ($, on) => {
  const { calls, files } = engine(on, fixture())
  files.set(`${BRIDGE}/lease.json`, JSON.stringify({ sessionId: 'cli-other', heartbeatAt: NOW - 60_000 }))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  expect(JSON.parse(files.get(`${BRIDGE}/lease.json`) ?? '{}').sessionId).toBe('cli-me')
  expect(calls.some(c => c.tool.endsWith('list_sessions'))).toBe(true)
})

/**
 * Invariant: with a group in config.json, the bar lists and acts on that group alone,
 * activity-only sessions outside it included.
 * Red proof 2026-11-29: listSessions without the group argument fails with local_a and
 * local_b paused; findWorking without the `scoped` filter fails with local_c paused.
 */
test('a scope limits the controls to one sidebar group', async ($, on) => {
  const sessions = fixture().map(s => ({ ...s, group: s.sessionId === 'local_b' ? 'test' : undefined }))
  const { calls, files } = engine(on, sessions)
  files.set(`${BRIDGE}/config.json`, JSON.stringify({ group: 'test' }))
  await asController($, files, { scannedAt: NOW, working: [BACKGROUND] })
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'pause' })
  expect(sentTo(calls, 'send_message')).toEqual(['local_b'])
  expect(calls.find(c => c.tool.endsWith('list_sessions'))?.group).toBe('test')
  await ui.unmount()
})

/**
 * Invariant: Resume pressed while paused sessions are still busy (here, obeying Stop)
 * keeps them paused, and a later Resume reaches them. Seen live on 2026-11-29: Resume at
 * 16:25:36 logged "resumed 0" and dropped both paused test sessions.
 * Red proof 2026-11-29: doResume deleting KEY_PAUSED outright (the code that ran live)
 * fails with the second Resume messaging nobody.
 */
test('Resume keeps busy paused sessions for the next press', async ($, on) => {
  const sessions = fixture()
  const { calls, store } = engine(on, sessions)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'pause' })
  calls.length = 0
  await ui.press({ key: 'resume' })
  expect(sentTo(calls, 'send_message')).toEqual([])
  expect(store.get('paused')).toEqual(['local_a', 'local_b'])

  for (const s of sessions) s.isRunning = false
  await ui.press({ key: 'resume' })
  expect(sentTo(calls, 'send_message')).toEqual(['local_a', 'local_b'])
  await ui.unmount()
})

/**
 * Invariant: after a reload, the session holding the lease polls again, even though the
 * view it saved before the reload still says it is the controller. Seen live on
 * 2026-11-29: the bar read "controller offline" after a reload while the lease stayed fresh.
 * Red proof 2026-11-29: tryLead deciding from the saved `isController` (the code that ran
 * live) fails with no list_sessions call.
 */
test('a reloaded controller starts polling again', async ($, on) => {
  const { calls, files } = engine(on, fixture())
  files.set(`${BRIDGE}/lease.json`, JSON.stringify({ sessionId: 'cli-me', heartbeatAt: NOW - 2_000 }))
  const saved = { working: 2, log: [], armed: null, busy: null, error: null, pending: 0, subagents: 0, isScanned: true, isController: true }
  let held = { value: { shape: 'view-4', value: saved } as unknown, version: 7 }
  on('state.get', () => ({ value: held }))
  on('state.set', (_, e) => {
    held = { value: e.value, version: held.version + 1 }

    return { value: { isSet: true, version: held.version } }
  })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  expect(calls.some(c => c.tool.endsWith('list_sessions'))).toBe(true)
})

/**
 * Invariant: the controller launches the bar only when no bar has written its heartbeat
 * in the last BAR_ALIVE_MS. Seen live on 2026-11-29: after a reload the mod launched a new
 * bar every 5 s, each exiting at once because the bar from before the reload still ran.
 * Red proof 2026-11-29: startWindow without the isBarAlive check fails the first test with
 * one launch.
 */
test('a live bar is not launched again', async ($, on) => {
  const { files, spawns } = engine(on, fixture())
  files.set(`${BRIDGE}/bar.json`, JSON.stringify({ pid: 1, at: NOW - 1_000 }))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  expect(spawns).toEqual([])
})

test('a bar with a stale heartbeat is launched', async ($, on) => {
  const { files, spawns } = engine(on, fixture())
  files.set(`${BRIDGE}/bar.json`, JSON.stringify({ pid: 1, at: NOW - 60_000 }))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  expect(spawns.length).toBeGreaterThan(0)
  expect(spawns[0]?.[1]).toContain('titlebar.pyw')
})

/**
 * Invariant: the bar runs under pythonw on Windows and python3 on macOS.
 * Red proof 2026-11-29: startWindow with the fixed 'pythonw' fallback fails the macOS case.
 */
test('the bar is launched with python3 on macOS', async ($, on) => {
  system.os = undefined
  try {
    const { spawns } = engine(on, fixture())
    await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
    expect(spawns[0]?.[0]).toBe('python3')
  } finally {
    system.os = 'Windows_NT'
  }
})

/**
 * Invariant: one Pause decides its scope from one read of config.json, so a file rewritten
 * mid-decision cannot list one group and then act on every session.
 * Red proof 2026-11-29 against the pre-fix register.tsx (snapshot of f748774): fails on
 * `toEqual(['local_b'])` with local_c paused too, because findWorking read the scope twice
 * (CODE-011).
 */
test('one read of config.json decides the scope of a Pause', async ($, on) => {
  const sessions = fixture().map(s => ({ ...s, isRunning: s.sessionId === 'local_b', group: s.sessionId === 'local_b' ? 'test' : undefined }))
  const configSeq: string[] = []
  const { calls, files, stopTimers } = engine(on, sessions, [], undefined, { configSeq, holdSlowTicks: true })
  files.set(`${BRIDGE}/config.json`, JSON.stringify({ group: 'test' }))
  await asController($, files, { scannedAt: NOW, working: [BACKGROUND] })
  const ui = await $.ui.mount(PANE)

  configSeq.push(JSON.stringify({ group: 'test' }), '{}')
  await ui.press({ key: 'pause' })
  expect(sentTo(calls, 'send_message')).toEqual(['local_b'])
  stopTimers()
  await ui.unmount()
})

/**
 * Invariant: Resume messages only paused sessions that are still listed (not archived, in
 * the configured group); the others stay stored, untouched.
 * Red proof 2026-11-29 against the pre-fix register.tsx (snapshot of f748774): fails on
 * `toEqual(['local_b'])` with local_a and local_d messaged too, because doResume sent to
 * every stored id (STAKES-001).
 */
test('Resume reaches only paused sessions still listed in scope', async ($, on) => {
  const sessions = fixture().map(s => ({ ...s, isRunning: false, group: s.sessionId === 'local_b' ? 'test' : undefined }))
  const { calls, files, store } = engine(on, sessions)
  files.set(`${BRIDGE}/config.json`, JSON.stringify({ group: 'test' }))
  store.set('paused', ['local_a', 'local_b', 'local_d'])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount(PANE)

  calls.length = 0
  await ui.press({ key: 'resume' })
  expect(sentTo(calls, 'send_message')).toEqual(['local_b'])
  expect(store.get('paused')).toEqual(['local_a', 'local_d'])
  await ui.unmount()
})

/**
 * Invariant: the heartbeat says the controller is alive even while its polls fail, so a
 * later takeover does not read a poll outage as a crash and queue sessions for Resume.
 * Red proof 2026-11-29 against the pre-fix register.tsx (snapshot of f748774): fails on
 * `toBe(NOW)` with the old heartbeat kept, because poll stored it only after findWorking
 * succeeded (STAKES-003).
 */
test('a controller whose polls fail still records that it is alive', async ($, on) => {
  const { files, store } = engine(on, fixture())
  files.set(`${BRIDGE}/config.json`, '{"group": "test",}')
  files.set(`${BRIDGE}/lease.json`, JSON.stringify({ sessionId: 'cli-me', heartbeatAt: NOW - 1_000 }))
  store.set('heartbeat', NOW - 120_000)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  expect(store.get('heartbeat')).toBe(NOW)
})

/**
 * Invariant: a bar command is carried out only by the session that holds the lease now,
 * not by a controller that lost it and has not yet seen that on its 5 s lease tick.
 * Red proof 2026-11-29 against the pre-fix register.tsx (snapshot of f748774): fails on
 * `toEqual([])` with local_a and local_b stopped, because checkCommand never checked the
 * lease (STAKES-004).
 */
test('a controller that lost the lease does not act on the bar', async ($, on) => {
  const { calls, files, stopTimers } = engine(on, fixture(), [], undefined, { holdSlowTicks: true })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  files.set(`${BRIDGE}/lease.json`, JSON.stringify({ sessionId: 'cli-other', heartbeatAt: NOW }))
  files.set(`${BRIDGE}/command.json`, JSON.stringify({ id: 'cmd-lost', action: 'stop', at: NOW }))
  await commandReads(3)
  expect(sentTo(calls, 'stop_session')).toEqual([])
  files.delete(`${BRIDGE}/command.json`)
  await commandChecks(5)
  stopTimers()
})

/**
 * Invariant: with no group set, a session the list may have cut off but the scan knows is
 * in scope: Pause reaches it through the scan and Resume reaches it again.
 * Red proof 2026-11-29 against the pass-1 snapshot of register.tsx (FIX-101 as first
 * written): fails on the second `toEqual(['local_z'])` with Resume messaging nobody,
 * because Resume kept only ids on the 50-row page (FA-1-1).
 */
test('a session past the listed page is paused and resumed alike', async ($, on) => {
  const page = Array.from({ length: 55 }, (_, i) => ({ sessionId: `local_${i}`, title: String(i), isArchived: false, isRunning: false }))
  const { calls, files } = engine(on, page)
  const busy = { sessionId: 'local_z', cliIds: ['cli-z'], subagents: 1, reasons: ['1 subagents'] }
  const sessions = [{ sessionId: 'local_z', cliIds: ['cli-z'] }]
  await asController($, files, { scannedAt: NOW, working: [busy], sessions })
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'pause' })
  expect(sentTo(calls, 'send_message')).toEqual(['local_z'])
  files.set(`${BRIDGE}/activity.json`, JSON.stringify({ scannedAt: NOW, working: [], sessions }))
  calls.length = 0
  await ui.press({ key: 'resume' })
  expect(sentTo(calls, 'send_message')).toEqual(['local_z'])
  await ui.unmount()
})

/**
 * Invariant: Resume never messages a stored session the scan no longer knows (archived or
 * deleted since), however many sessions are open, and does reach the controller's own.
 * Red proof 2026-11-29 against the pass-2 snapshot of register.tsx (the FA-1-1 repair):
 * fails with local_gone messaged too, because a cut page put every stored id in scope
 * (FA-2-1). Against register.tsx at e52a10e it fails on `toEqual(['local_1'])` with
 * local_me sent a message the app refuses (the Resume the user saw fail on 2026-11-29).
 */
test('Resume skips stored sessions that are gone and reaches this one', async ($, on) => {
  const page = Array.from({ length: 55 }, (_, i) => ({ sessionId: `local_${i}`, title: String(i), isArchived: false, isRunning: false }))
  const { calls, files, store, submits } = engine(on, page)
  store.set('paused', ['local_1', 'local_gone', 'local_me'])
  const sessions = [{ sessionId: 'local_1', cliIds: ['cli-1'] }, { sessionId: 'local_me', cliIds: ['cli-me'] }]
  await asController($, files, { scannedAt: NOW, working: [], sessions })
  const ui = await $.ui.mount(PANE)

  calls.length = 0
  await ui.press({ key: 'resume' })
  expect(sentTo(calls, 'send_message')).toEqual(['local_1'])
  expect(submits).toHaveLength(1)
  expect(submits[0]).toContain('RESUME')
  expect(store.get('paused')).toEqual(['local_gone'])
  await ui.unmount()
})

/**
 * Invariant: Resume reaches a paused session that only wrote its handoff note, though the
 * scan still counts its transcript as recent; only a turn, subagents or tasks keep it paused.
 * Red proof 2026-11-29 against register.tsx at 549f1fb: fails on `toEqual(['local_c'])` with
 * nobody messaged ("kept paused"), because doResume treated every scanned session as still
 * working (BUG-007).
 */
test('Resume reaches a paused session whose only activity is its note', async ($, on) => {
  const sessions = fixture().map(s => ({ ...s, isRunning: false }))
  const { calls, files, store } = engine(on, sessions)
  store.set('paused', ['local_c'])
  const wrote = { sessionId: 'local_c', cliIds: ['cli-c'], subagents: 0, reasons: ['transcript'] }
  await asController($, files, { scannedAt: NOW, working: [wrote] })
  const ui = await $.ui.mount(PANE)

  calls.length = 0
  await ui.press({ key: 'resume' })
  expect(sentTo(calls, 'send_message')).toEqual(['local_c'])
  await ui.unmount()
})

/**
 * Invariant: a config.json that parses but is not an object stops the controls; it never
 * widens them to every session.
 * Red proof 2026-11-29 against register.tsx at 549f1fb: fails on `toEqual([])` with local_a
 * and local_b paused, because readScope read `.group` of a bare string as "no group" (DAT-005).
 */
test('a config.json that is not an object stops the controls', async ($, on) => {
  const { calls, files } = engine(on, fixture())
  files.set(`${BRIDGE}/config.json`, '"test"')
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'pause' })
  expect(sentTo(calls, 'send_message')).toEqual([])
  await ui.unmount()
})

/**
 * Invariant: a command.json that parses but is not an object is skipped like an unreadable one,
 * and a later command still runs.
 * Red proof 2026-11-29 against register.tsx at 549f1fb: the file fails with "a rejection
 * nothing handled ... null is not an object", because checkCommand read `.id` of null outside
 * its try (DAT-011). The harness reports it; the assertions alone pass on both.
 */
test('a command.json holding null is skipped', async ($, on) => {
  const { calls, files, stopTimers } = engine(on, fixture(), [], undefined, { holdSlowTicks: true })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  files.set(`${BRIDGE}/command.json`, 'null')
  await commandReads(3)
  files.set(`${BRIDGE}/command.json`, JSON.stringify({ id: 'cmd-after-null', action: 'stop', at: NOW }))
  await commandReads(3)
  expect(sentTo(calls, 'stop_session')).toEqual(['local_a', 'local_b'])
  files.delete(`${BRIDGE}/command.json`)
  await commandChecks(5)
  stopTimers()
})

/**
 * Invariant: /session-control says whether this session took control; it does not claim it
 * when another session's lease write won.
 * Red proof 2026-11-29 against register.tsx at 549f1fb: fails on `not.toContain('now controls')`,
 * because the command replied with fixed text whatever tryLead did (DOC-002).
 */
test('/session-control says when another session kept control', async ($, on) => {
  const { files } = engine(on, fixture(), [], undefined, {
    onSleep: f => f.set(`${BRIDGE}/lease.json`, JSON.stringify({ sessionId: 'cli-other', heartbeatAt: NOW })),
  })
  files.set(`${BRIDGE}/lease.json`, JSON.stringify({ sessionId: 'cli-other', heartbeatAt: NOW }))
  const reply = await $.command.run({ command: 'session-control' })

  expect(String((reply as { text?: string }).text)).not.toContain('now controls')
})

/**
 * Invariant: the bar's interpreter can be named in config.json ("python"), for a Python the
 * desktop app's PATH does not reach.
 * Red proof 2026-11-29 against register.tsx at 549f1fb: fails on `toBe` with 'pythonw',
 * because the only override was a plugin store key nothing writes (ENV-003).
 */
test('config.json names the interpreter for the bar', async ($, on) => {
  const { files, spawns } = engine(on, fixture())
  files.set(`${BRIDGE}/config.json`, JSON.stringify({ python: 'C:/Py311/pythonw.exe' }))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  expect(spawns[0]?.[0]).toBe('C:/Py311/pythonw.exe')
})

/**
 * Invariant: only a row whose isRunning is the boolean true counts as a turn to interrupt.
 * Red proof 2026-11-29 against register.tsx at 549f1fb: fails on `toEqual(['local_b'])` with
 * local_a stopped too, because a truthy string "false" passed `r.isRunning` (CODE-007).
 */
test('a row whose isRunning is not true is not interrupted', async ($, on) => {
  const sessions = fixture().map(s => (s.sessionId === 'local_a' ? { ...s, isRunning: 'false' as unknown as boolean } : s))
  const { calls } = engine(on, sessions)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'stop' })
  await ui.press({ key: 'stop' })
  expect(sentTo(calls, 'stop_session')).toEqual(['local_b'])
  await ui.unmount()
})

/**
 * Invariant: two presses that arrive together run one action, not two.
 * Red proof 2026-11-29 against register.tsx at 549f1fb: fails on `toEqual(['local_a', 'local_b'])`
 * with every session paused twice, because runAction checked busy and set it across awaits
 * (STAKES-007).
 */
test('two presses at once pause each session once', async ($, on) => {
  const { calls } = engine(on, fixture())
  const ui = await $.ui.mount(PANE)

  await Promise.all([ui.press({ key: 'pause' }), ui.press({ key: 'pause' })])
  expect(sentTo(calls, 'send_message')).toEqual(['local_a', 'local_b'])
  await ui.unmount()
})

/**
 * Invariant: a bar command dropped as too old says so in the log, so the bar's press does
 * not vanish as if it ran.
 * Red proof 2026-11-29 against register.tsx at 549f1fb: fails on `toContain('ignored')`
 * with no such line, because checkCommand returned silently on expiry (STAKES-008).
 */
test('a bar command too old to run is logged as ignored', async ($, on) => {
  const { calls, files, stopTimers } = engine(on, fixture(), [], undefined, { holdSlowTicks: true })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount(PANE)

  files.set(`${BRIDGE}/command.json`, JSON.stringify({ id: 'cmd-old', action: 'stop', at: NOW - 60_000 }))
  await commandReads(3)
  expect(sentTo(calls, 'stop_session')).toEqual([])
  expect((await ui.find({ type: 'Text', text: /ignored/ }))?.text).toContain('ignored')
  files.delete(`${BRIDGE}/command.json`)
  await commandChecks(5)
  stopTimers()
  await ui.unmount()
})

/**
 * Invariant: a bar that ends as soon as it starts is not relaunched on every poll.
 * Red proof 2026-11-29 against register.tsx at 549f1fb: fails on `toBe(1)` with a launch per
 * poll, because startWindow retried at once after a start that ended (BUG-015).
 */
test('a bar that ends at once is not relaunched every poll', async ($, on) => {
  const { spawns } = engine(on, fixture())
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await commandChecks(10)

  expect(spawns.length).toBe(1)
})

/**
 * Invariant: launching the bar never holds up the session that launches it. The bar prints
 * nothing while it runs, so a launch that waits for its first output waits until the app
 * closes. Seen live 2026-11-30, three times: the first session after an app start took
 * control inside session.start, launched the bar there, and never took a queued message
 * again; the app showed it running while it sat idle, and only the mod's own prompts got in.
 * Red proof 2026-11-30 against register.tsx at ebeea46: fails on `toBe('started')` with
 * 'still starting' after two command checks, because startWindow awaited `child.next()`.
 */
test('a session that launches a silent bar finishes starting', async ($, on) => {
  let release = () => {}
  const barOutput = new Promise<void>(done => {
    release = done
  })
  const { spawns, stopTimers } = engine(on, fixture(), [], undefined, { barOutput })
  let state = 'still starting'
  const started = startSession($).then(() => {
    state = 'started'
  })
  await commandChecks(2)

  expect(spawns.length).toBe(1)
  expect(state).toBe('started')
  release()
  await started
  stopTimers()
})

/**
 * Invariant: with no home folder (USERPROFILE and HOME unset) /session-control says so,
 * instead of blaming another session.
 * Red proof 2026-11-29 against the first DOC-002 fix: fails on `toContain('USERPROFILE')`
 * with "Another session wrote the lease at the same moment", because tryLead's false meant
 * both cases.
 */
test('/session-control says when there is no home folder', async ($, on) => {
  engine(on, fixture())
  system.home = undefined
  try {
    const reply = await $.command.run({ command: 'session-control' })
    expect(String((reply as { text?: string }).text)).toContain('USERPROFILE')
  } finally {
    system.home = HOME
  }
})

/**
 * Invariant: Stop reaches the controller's own session too, after the others, through its own
 * prompt and by ending its own running turn, never through session tools the app refuses
 * for the calling session; a subagent's turn is not taken for the session's own.
 * Red proof 2026-11-29 against register.tsx at e52a10e: fails on `toEqual(['local_a', 'local_c'])`
 * with local_me messaged and refused ("refusing to send a message to the current session").
 * Mutation 2026-11-29: the turn.start hook without its agentId check fails on
 * `toEqual(['turn-own'])` with ['turn-sub'].
 */
test('Stop reaches this session too, last', async ($, on) => {
  const sessions = fixture().map(s => ({ ...s, isRunning: s.sessionId === 'local_a' }))
  const { calls, files, submits, aborts } = engine(on, sessions)
  await asController($, files, { scannedAt: NOW, working: [SELF, BACKGROUND] })
  await $.turn.start({ text: 'working', turnId: 'turn-own' })
  await $.turn.start({ text: 'subagent', turnId: 'turn-sub', agentId: 'agent-1' })
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'stop' })
  await ui.press({ key: 'stop' })
  expect(sentTo(calls, 'stop_session')).toEqual(['local_a'])
  expect(sentTo(calls, 'send_message')).toEqual(['local_a', 'local_c'])
  expect(aborts).toEqual(['turn-own'])
  expect(submits).toHaveLength(1)
  expect(submits[0]).toContain('STOP')
  await ui.unmount()
})

/**
 * Invariant: Pause interrupts every running turn, this session's own included, before it asks
 * for the handoff, so a session deep in a long step writes its note now instead of after the
 * step; a session busy only with background work is messaged without an interrupt. Asked for
 * on 2026-12-01: the app could not be closed soon after a Pause while a session finished a
 * long step first.
 * Red proof 2026-12-01 against register.tsx at e75aba7: fails on
 * `toEqual(['local_a'])` for stop_session, receiving [], because Pause only sent messages.
 */
test('Pause interrupts running turns first, then asks for the handoff', async ($, on) => {
  const sessions = fixture().map(s => ({ ...s, isRunning: s.sessionId === 'local_a' }))
  const { calls, files, submits, aborts } = engine(on, sessions)
  await asController($, files, { scannedAt: NOW, working: [SELF, BACKGROUND] })
  await $.turn.start({ text: 'working', turnId: 'turn-own' })
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'pause' })
  expect(sentTo(calls, 'stop_session')).toEqual(['local_a'])
  expect(sentTo(calls, 'send_message')).toEqual(['local_a', 'local_c'])
  const order = calls.filter(c => c.session_id === 'local_a').map(c => c.tool.split('__').pop())
  expect(order).toEqual(['stop_session', 'send_message'])
  expect(calls.find(c => c.session_id === 'local_a' && c.tool.endsWith('send_message'))?.message).toContain('interrupted')
  expect(aborts).toEqual(['turn-own'])
  expect(submits).toHaveLength(1)
  expect(submits[0]).toContain('PAUSE')
  await ui.unmount()
})

/**
 * Invariant: the status tool runs one poll when it is called and returns the state that poll
 * found, so an agent diagnosing the bar sees the sessions working now, not the last tick's.
 * Red proof 2026-11-30 against register.tsx at cd363be with `await poll($)` removed from the
 * status handler: fails on `toBe(before + 1)`, expected 4, received 3 (the last tick's count).
 */
test('the status tool polls at once and reports the working sessions', async ($, on) => {
  const { files, stopTimers } = engine(on, fixture(), [], undefined, { holdSlowTicks: true })
  await asController($, files, { scannedAt: NOW, working: [BACKGROUND] })
  const before = JSON.parse(String(files.get(`${BRIDGE}/status.json`) ?? '{"working":-1}')).working
  files.set(`${BRIDGE}/activity.json`, JSON.stringify({ scannedAt: NOW, working: [SELF, BACKGROUND] }))

  const out = await $.tool.call({ tool: 'mcp__session-control__status' })
  const state = JSON.parse(String((out as { result?: unknown }).result))
  expect(state.bridge).toBe(BRIDGE)
  expect(state.view.working).toBe(before + 1)
  stopTimers()
})

type Mark = { since: number | null; reason: string | null; kind?: string }

const WAIT_FILE = `${BRIDGE}/waiting-cli-me.json`
const markOf = (files: Map<string, string>): Mark => JSON.parse(String(files.get(WAIT_FILE) ?? '{"since":-1,"reason":"none"}'))
const turn = { turnId: 't1', durationMs: 1, isAborted: false }

async function startSession($: Parameters<Body>[0]) {
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
}

/**
 * Invariant: a session with a question open is waiting from the moment it asked until the
 * answer returns, and only then.
 * Red proof 2026-11-30 by mutation of register.tsx: `openCall` returning its key without
 * calling `openWait` fails on `toEqual([{ since: NOW, reason: 'question', kind: 'call' }])`
 * with `{ since: null, reason: null }` seen while the call was open.
 */
test('a question open in this session is written as waiting until it is answered', async ($, on) => {
  const seen: Mark[] = []
  const { files, stopTimers } = engine(on, fixture(), [], undefined, {
    holdSlowTicks: true,
    onTool: (tool, f) => {
      if (tool === 'AskUserQuestion') seen.push(markOf(f))
    },
  })
  await startSession($)

  await $.tool.call({ tool: 'AskUserQuestion', questions: [] })
  expect(seen).toEqual([{ since: NOW, reason: 'question', kind: 'call' }])
  expect(markOf(files)).toEqual({ since: null, reason: null })
  stopTimers()
})

/**
 * Invariant: a turn that ends with a wrap-up question or a blocked wrap-up waits from its
 * end until the next turn starts; a turn that ends with nothing pending does not wait.
 * Red proof 2026-11-30 by mutation of register.tsx: the wrap-up hook setting `waits.asked`
 * to false fails on `toEqual({ since: NOW + 2000, reason: 'wrap-up', kind: 'turn' })` with
 * `{ since: null, reason: null }`; turn.start without `waits.turnEnd = undefined` fails on
 * the last `toEqual` with the wrap-up mark still written.
 */
test('a turn ending on a wrap-up question waits until the next turn; a finished one does not', async ($, on) => {
  const { files, stopTimers } = engine(on, fixture(), [], undefined, { holdSlowTicks: true })
  await startSession($)

  await $.turn.start({ turnId: 't1' } as never)
  await $.tool.call({ tool: 'mcp__ccd_turn__wrap_up', recap: 'Done.' })
  await $.turn.complete({ ...turn, answer: 'The fix is in.', reason: 'answer' })
  expect(markOf(files)).toEqual({ since: null, reason: null })

  await $.turn.start({ turnId: 't2' } as never)
  await $.tool.call({ tool: 'mcp__ccd_turn__wrap_up', recap: 'Done.', ask: 'Push it?', actions: [] })
  clock.now = NOW + 2000
  await $.turn.complete({ ...turn, turnId: 't2', answer: 'The fix is in.', reason: 'answer' })
  expect(markOf(files)).toEqual({ since: NOW + 2000, reason: 'wrap-up', kind: 'turn' })

  await $.turn.start({ turnId: 't3' } as never)
  await $.tool.call({ tool: 'mcp__ccd_turn__wrap_up', recap: 'Stuck.', blocked: true })
  await $.turn.complete({ ...turn, turnId: 't3', answer: 'I need the key.', reason: 'answer' })
  expect(markOf(files).reason).toBe('wrap-up')

  await $.turn.start({ turnId: 't4' } as never)
  expect(markOf(files)).toEqual({ since: null, reason: null })
  stopTimers()
})

/**
 * Invariant: an answer that ends by asking something waits; one that ends on a statement,
 * or a turn the person interrupted, does not.
 * Red proof 2026-11-30 by mutation of register.tsx: endsWithQuestion returning
 * `text.includes('?')` fails on the first `toEqual` with the "Was it?" statement marked.
 */
test('an answer ending in a question waits; a statement or an interrupted turn does not', async ($, on) => {
  const { files, stopTimers } = engine(on, fixture(), [], undefined, { holdSlowTicks: true })
  await startSession($)

  await $.turn.start({ turnId: 't1' } as never)
  await $.turn.complete({ ...turn, answer: 'I checked "Was it?" in the log.\n\nIt was fine.', reason: 'answer' })
  expect(markOf(files)).toEqual({ since: null, reason: null })

  await $.turn.start({ turnId: 't2' } as never)
  await $.turn.complete({ ...turn, turnId: 't2', answer: 'Two options.\n\n**Shall I open the PR?**\n', reason: 'aborted' })
  expect(markOf(files)).toEqual({ since: null, reason: null })

  await $.turn.start({ turnId: 't3' } as never)
  await $.turn.complete({ ...turn, turnId: 't3', answer: 'Two options.\n\n**Shall I open the PR?**\n', reason: 'answer' })
  expect(markOf(files)).toEqual({ since: NOW, reason: 'reply', kind: 'turn' })
  stopTimers()
})

/**
 * Invariant: a permission dialog shown in this session waits until a tool of that loop
 * reports back; a dialog in a subagent is cleared by that subagent's report alone.
 * Red proof 2026-11-30 by mutation of register.tsx: the PermissionRequest hook calling
 * `next(e)` without `openWait` fails on the first `toEqual` with `{ since: null, ... }`;
 * the PostToolUse hook closing every open wait, whatever its loop, fails on
 * `toBe('permission')` with the subagent's dialog cleared by the main loop's report.
 */
test('a permission dialog waits until its loop reports back from a tool', async ($, on) => {
  const { files, stopTimers } = engine(on, fixture(), [], undefined, { holdSlowTicks: true })
  await startSession($)

  await $.classic.PermissionRequest({ tool_name: 'Bash', tool_input: { command: 'ls' } })
  expect(markOf(files)).toEqual({ since: NOW, reason: 'permission', kind: 'call' })
  await $.classic.PostToolUse({ tool_name: 'Bash', tool_input: {}, tool_response: {}, tool_use_id: 'u1' } as never)
  expect(markOf(files)).toEqual({ since: null, reason: null })

  await $.classic.PermissionRequest({ tool_name: 'Bash', tool_input: {}, agent_id: 'a1' })
  await $.classic.PostToolUse({ tool_name: 'Read', tool_input: {}, tool_response: {}, tool_use_id: 'u2' } as never)
  expect(markOf(files).reason).toBe('permission')
  await $.classic.PostToolUseFailure({ tool_name: 'Bash', tool_input: {}, tool_use_id: 'u3', error: 'x', agent_id: 'a1' } as never)
  expect(markOf(files)).toEqual({ since: null, reason: null })
  stopTimers()
})

/**
 * Invariant: a session process that starts again keeps the question its last turn ended on,
 * and drops a dialog or call that cannot have survived the restart.
 * Red proof 2026-11-30 by mutation of register.tsx: restoreWait without the
 * `saved.kind === 'turn'` check fails on the second `toEqual` with the old permission mark
 * kept; restoreWait without its `waits.turnEnd = undefined` (the first draft of it) fails
 * there too, the turn mark of the first start left in memory and the stale file unwritten.
 */
test('a restarted session keeps its turn-end question and drops an open dialog', async ($, on) => {
  const { files, stopTimers } = engine(on, fixture(), [], undefined, { holdSlowTicks: true })
  files.set(WAIT_FILE, JSON.stringify({ since: NOW - 60_000, reason: 'wrap-up', kind: 'turn' }))
  await startSession($)
  expect(markOf(files)).toEqual({ since: NOW - 60_000, reason: 'wrap-up', kind: 'turn' })

  files.set(WAIT_FILE, JSON.stringify({ since: NOW - 60_000, reason: 'permission', kind: 'call' }))
  await startSession($)
  expect(markOf(files)).toEqual({ since: null, reason: null })
  stopTimers()
})

/**
 * Invariant: a session's first start under this version writes no waiting file, so the
 * scanner keeps reading its transcript, which may hold a question asked under the old
 * version; the first turn it starts writes the file.
 * Red proof 2026-11-30 by mutation of register.tsx: restoreWait without the `$.fs.exists`
 * return fails on `toBe(false)` with the file written as `{ since: null, reason: null }`,
 * which would hide that question from the scanner.
 */
test('a first start under this version leaves the transcript to decide until its first turn', async ($, on) => {
  const { files, stopTimers } = engine(on, fixture(), [], undefined, { holdSlowTicks: true })
  await startSession($)
  expect(files.has(WAIT_FILE)).toBe(false)

  await $.turn.start({ turnId: 't1' } as never)
  expect(markOf(files)).toEqual({ since: null, reason: null })
  stopTimers()
})

/**
 * Invariant: the controller hands the bar the waiting sessions in scope, oldest first, and
 * counts them apart from the working ones.
 * Red proof 2026-11-30 by mutation of register.tsx: poll() setting `working: running.length`
 * fails on `toBe(1)` with 2 (local_b counted as working and waiting); findWorking without
 * the `.sort` fails on `toEqual(['local_c', 'local_b'])` with the scan's order.
 */
test('the bar gets the waiting sessions in scope, oldest first, apart from the working ones', async ($, on) => {
  const { files, stopTimers } = engine(on, fixture(), [], undefined, { holdSlowTicks: true })
  const waiting = [
    { sessionId: 'local_b', title: 'B', since: NOW - 60_000, reason: 'permission' },
    { sessionId: 'local_gone', title: 'Gone', since: NOW - 900_000, reason: 'reply' },
    { sessionId: 'local_c', title: 'C', since: NOW - 240_000, reason: 'wrap-up' },
  ]
  const sessions = ['local_a', 'local_b', 'local_c'].map(id => ({ sessionId: id, cliIds: [`cli-${id}`] }))
  files.set(`${BRIDGE}/activity.json`, JSON.stringify({ scannedAt: NOW, working: [], sessions, waiting }))
  await startSession($)

  const status = JSON.parse(String(files.get(`${BRIDGE}/status.json`)))
  expect(status.waiting.map((w: { sessionId: string }) => w.sessionId)).toEqual(['local_c', 'local_b'])
  expect(status.working).toBe(1)
  stopTimers()
})
