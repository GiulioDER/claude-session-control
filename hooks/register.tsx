import { atom, read, update } from 'claude-code'
import type { Hook, Register } from 'claude-code'

import type { Action, Armed, Bridge, LogLine, View, Waiting } from '../types'

const PANE = 'session-control'
const COMMAND = 'session-control'
const STATUS_TOOL = 'status'
const POLL_MS = 5000
const COMMAND_MS = 1000
const CONFIRM_MS = 3000
const LOG_MAX = 50
const STATUS_LOG_LINES = 20
const PANE_LOG_LINES = 12
const WIDGET_LOG_LINES = 2
const ERROR_TEXT_CHARS = 300
const WINDOW_LINE_CHARS = 200
const DEAD_AFTER_MS = 30000
const COMMAND_TTL_MS = 15000
const ACTIVITY_FRESH_MS = 15000
const LEASE_MS = 5000
const LEASE_STALE_MS = 15000
const BAR_ALIVE_MS = 5000
// How long a second writer has to overwrite lease.json before this session reads it back.
const LEASE_SETTLE_MS = 300
const WINDOW_RETRY_MS = 60000

// list_sessions answers about 730 characters per session; past the tool-output cap the
// app replaces the whole list with an "exceeds maximum allowed tokens" error (measured
// 2026-11-29: limit 200 gave 73,459 characters and that error). Sessions past the first
// LIST_LIMIT rows are reached only through the scan's records (findWorking).
const LIST_LIMIT = 50

const LIST = 'mcp__ccd_session_mgmt__list_sessions'
const SEND = 'mcp__ccd_session_mgmt__send_message'
const STOP = 'mcp__ccd_session_mgmt__stop_session'

const KEY_HEARTBEAT = 'heartbeat'
const KEY_LAST_RUNNING = 'lastRunning'
const KEY_PAUSED = 'paused'
const KEY_RECOVER = 'recover'
const KEY_LAST_COMMAND = 'lastCommand'

// Tools whose call waits on the person until it returns: a question, a plan to approve.
const PERSON_TOOLS = { AskUserQuestion: 'question', ExitPlanMode: 'plan' } as const
const WRAP_UP = 'mcp__ccd_turn__wrap_up'
const MAIN_LOOP = 'main'

const INITIAL: View = {
  working: 0,
  waiting: [],
  log: [],
  armed: null,
  busy: null,
  error: null,
  pending: 0,
  subagents: 0,
  isScanned: false,
  isController: false,
}

const view = atom({ plugin: 'session-control', key: 'view' } as const, INITIAL, {
  shape: 'view-5',
})

type Api = Parameters<Hook<'session.start'>>[0]
type Timer = { cancel: () => void }

type SessionRow = {
  sessionId: string
  title: string
  isArchived: boolean
  isRunning: boolean
}

type Outcome = { done: string[]; failed: string[] }

type Activity = { sessionId: string; cliIds: string[]; subagents: number; tasks?: number; reasons: string[] }

type ScannedSession = { sessionId: string; cliIds: string[] }

/** busy: in a turn, or running subagents or background tasks (not only a recent transcript). */
type Working = {
  ids: string[]
  turns: Set<string>
  busy: Set<string>
  inScope: (id: string) => boolean
  subagents: number
  isScanned: boolean
  self?: string
  waiting: Waiting[]
}

const timers: { ticker?: Timer; commands?: Timer; disarm?: Timer; lease?: Timer } = {}
const lastAction: { startedAt?: number; endedAt?: number; isRunning?: boolean } = {}
const bridge: { dir?: string; isWindowStarted?: boolean; failedAt?: number } = {}
/** The main loop's running turn in this session, which Stop ends for this session. */
const ownTurn: { id?: string } = {}

type Mark = { since: number; reason: string }

/**
 * What this session waits on the user for: open calls and dialogs by key (a key per loop for
 * a permission dialog, per call for a question), and the end of its last main turn; `asked`
 * records whether this turn's wrap-up put a question or said it was blocked.
 */
const waits: { calls: Map<string, Mark>; turnEnd?: Mark; asked: boolean; written?: string; chain: Promise<void>; seq: number } = {
  calls: new Map(),
  asked: false,
  chain: Promise.resolve(),
  seq: 0,
}

function pauseText(id: string): string {
  return [
    '[Session control] PAUSE requested by the user; a turn you were running was interrupted for it.',
    'Do not redo an interrupted step and do not start any new step, subagent or background task.',
    'Subagents and background tasks still running may finish, but do not wait for them;',
    'record what they and the interrupted step were doing, so RESUME can redo them.',
    `Write a handoff note to ~/.claude/handoff/${id}.md with: the goal, what is done, what is in progress,`,
    'the exact next steps, open questions, the branch or worktree, and any uncommitted files.',
    'Do not commit or push for this. Then end your turn and wait for RESUME.',
  ].join(' ')
}

function stopText(): string {
  return [
    '[Session control] STOP requested by the user.',
    'Stop every background task and subagent you started now (TaskStop for each one that is still running).',
    'Start nothing new and end your turn.',
  ].join(' ')
}

function resumeText(id: string): string {
  return [
    '[Session control] RESUME requested by the user.',
    `Read ~/.claude/handoff/${id}.md if it exists and continue from its next steps.`,
    'If it does not exist (the app may have crashed), read the end of this conversation',
    'and continue the task that was in progress.',
    // Stands in for a Claude Code bug seen 2026-11-30: a session that resumed a subagent cut off
    // by an app close stopped taking new turns. Remove once resuming such a subagent is safe.
    'If a subagent or background task from before was cut off, start a fresh one for its task',
    'instead of resuming the old one.',
  ].join(' ')
}

function clockText(at: number): string {
  const d = new Date(at)
  const two = (n: number) => String(n).padStart(2, '0')

  return `${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}`
}

function ids(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((x): x is string => typeof x === 'string') : []
}

function shortId(id: string): string {
  return id.replace(/^local_/, '').slice(0, 8)
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function message(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

function isAction(value: unknown): value is Action {
  return value === 'pause' || value === 'resume' || value === 'stop'
}

function summary(verb: string, outcome: Outcome): string {
  const total = outcome.done.length + outcome.failed.length
  if (outcome.failed.length === 0) return `${verb} ${total}`

  return `${verb} ${outcome.done.length} of ${total}; failed ${outcome.failed.join('; ')}`
}

async function addLog($: Api, text: string, at?: number): Promise<void> {
  const when = at ?? (await $.clock.now())
  await update($, view, v => ({
    ...v,
    log: [...v.log, { at: when, text } satisfies LogLine].slice(-LOG_MAX),
  }))
}

async function writeBridge($: Api): Promise<void> {
  if (bridge.dir === undefined) return
  const v = await read($, view)
  const status: Bridge = {
    updatedAt: await $.clock.now(),
    working: v.working,
    waiting: v.waiting,
    subagents: v.subagents,
    isScanned: v.isScanned,
    pending: v.pending,
    busy: v.busy,
    error: v.error,
    log: v.log.slice(-STATUS_LOG_LINES),
    lastCommand: String((await $.store.get(KEY_LAST_COMMAND)) ?? ''),
  }
  await $.fs.write(`${bridge.dir}/status.json`, JSON.stringify(status))
}

/** config.json's settings; undefined when there is no file; throws when it is not a JSON object. */
async function readConfig($: Api): Promise<Record<string, unknown> | undefined> {
  if (bridge.dir === undefined || !(await $.fs.exists(`${bridge.dir}/config.json`))) return undefined
  let config: unknown
  try {
    config = JSON.parse(String(await $.fs.read(`${bridge.dir}/config.json`)))
  } catch (err) {
    throw new Error(`config.json: ${message(err)}`)
  }
  if (!isObject(config)) throw new Error('config.json: not a JSON object')

  return config
}

async function readScope($: Api): Promise<string | undefined> {
  const group = (await readConfig($))?.group
  if (group === undefined || group === '') return undefined
  if (typeof group !== 'string') throw new Error('config.json: "group" is not a string')

  return group
}

async function listSessions($: Api, group: string | undefined): Promise<SessionRow[]> {
  const out = await $.tool.call(
    group === undefined ? { tool: LIST, limit: LIST_LIMIT } : { tool: LIST, limit: LIST_LIMIT, group },
  )
  if ('deny' in out && out.deny) throw new Error(out.deny)
  const text = out.text ?? ''
  if (out.isError === true || !text.trimStart().startsWith('[')) {
    throw new Error(`list_sessions: ${text.slice(0, ERROR_TEXT_CHARS)}`)
  }
  const rows: unknown = JSON.parse(text)
  if (!Array.isArray(rows)) throw new Error('list_sessions did not answer a list')

  return rows.filter((r): r is SessionRow => typeof r?.sessionId === 'string' && !r.isArchived)
}

async function callOrThrow($: Api, request: Parameters<Api['tool']['call']>[0], failure: string): Promise<void> {
  const out = await $.tool.call(request)
  if ('deny' in out && out.deny) throw new Error(out.deny)
  if (out.isError === true) throw new Error(out.text ?? failure)
}

async function sendOrThrow($: Api, sessionId: string, text: string): Promise<void> {
  await callOrThrow($, { tool: SEND, session_id: sessionId, message: text }, 'send_message failed')
}

async function stopOrThrow($: Api, sessionId: string): Promise<void> {
  await callOrThrow($, { tool: STOP, session_id: sessionId }, 'stop_session failed')
}

type Scanned = { list: Activity[]; isFresh: boolean; known?: Map<string, string[]>; waiting: Waiting[] }

/** `known`: every unarchived session the scan read, with its transcript ids; only from a fresh scan. */
async function readActivity($: Api): Promise<Scanned> {
  if (bridge.dir === undefined) return { list: [], isFresh: false, waiting: [] }
  try {
    const raw = JSON.parse(String(await $.fs.read(`${bridge.dir}/activity.json`)))
    const isFresh = (await $.clock.now()) - Number(raw.scannedAt ?? 0) <= ACTIVITY_FRESH_MS
    const isEntry = (a: ScannedSession) => typeof a?.sessionId === 'string' && Array.isArray(a.cliIds)
    const list: Activity[] = Array.isArray(raw.working) ? raw.working.filter(isEntry) : []
    const known = isFresh && Array.isArray(raw.sessions)
      ? new Map<string, string[]>(raw.sessions.filter(isEntry).map((a: ScannedSession) => [a.sessionId, a.cliIds]))
      : undefined
    const isWaiting = (w: Waiting) => typeof w?.sessionId === 'string' && typeof w.since === 'number'
    const waiting: Waiting[] = isFresh && Array.isArray(raw.waiting) ? raw.waiting.filter(isWaiting) : []

    return { list: isFresh ? list : [], isFresh, known, waiting }
  } catch {
    return { list: [], isFresh: false, waiting: [] }
  }
}

async function findWorking($: Api): Promise<Working> {
  const group = await readScope($)
  const rows = await listSessions($, group)
  const me = await $.session.id()
  const activity = await readActivity($)
  const listed = new Set(rows.map(r => r.sessionId))
  // The list stops at LIST_LIMIT rows and leaves out this session (the controller); with no
  // group, the scan's records name every unarchived session, this one included.
  const isMe = (a: ScannedSession) => a.cliIds.includes(me)
  const self = [...(activity.known ?? [])].find(([, cliIds]) => cliIds.includes(me))?.[0] ?? activity.list.find(isMe)?.sessionId
  const inScope = (id: string) => listed.has(id) || (group === undefined && (activity.known?.has(id) === true || id === self))
  const turns = new Set(rows.filter(r => r.isRunning === true).map(r => r.sessionId))
  const scanned = activity.list.filter(a => inScope(a.sessionId))
  // This session last: the others are reached before its own conversation is told to stop.
  const ordered = [...scanned.filter(a => !isMe(a)), ...scanned.filter(isMe)]
  const working = [...new Set([...turns, ...ordered.map(a => a.sessionId)])]
  const background = scanned.filter(a => (Number(a.subagents) || 0) > 0 || (Number(a.tasks) || 0) > 0)
  const busy = new Set([...turns, ...background.map(a => a.sessionId)])
  const subagents = scanned.reduce((n, a) => n + (Number(a.subagents) || 0), 0)

  const waiting = activity.waiting.filter(w => inScope(w.sessionId)).sort((a, b) => a.since - b.since)

  return { ids: working, turns, busy, inScope, subagents, isScanned: activity.isFresh, self, waiting }
}

async function resumeTargets($: Api): Promise<Set<string>> {
  return new Set([...ids(await $.store.get(KEY_PAUSED)), ...ids(await $.store.get(KEY_RECOVER))])
}

async function poll($: Api): Promise<void> {
  const now = await $.clock.now()
  await $.store.set(KEY_HEARTBEAT, now)
  try {
    const working = await findWorking($)
    const running = working.ids
    await $.store.set(KEY_LAST_RUNNING, running)
    const live = new Set(running)
    const pending = [...(await resumeTargets($))].filter(id => working.inScope(id) && !live.has(id)).length
    const waitingIds = new Set(working.waiting.map(w => w.sessionId))
    const count = running.filter(id => !waitingIds.has(id)).length
    const before = await read($, view)
    await update($, view, v => ({
      ...v,
      working: count,
      waiting: working.waiting,
      subagents: working.subagents,
      isScanned: working.isScanned,
      pending,
      error: null,
    }))
    if (before.working !== count || before.log.length === 0) {
      await addLog($, `${count} working`, now)
    }
  } catch (err) {
    await update($, view, v => ({ ...v, error: message(err) }))
  }
  await writeBridge($)
  await startWindow($)
}

/**
 * The app refuses session tools that name the calling session, so this session is told
 * through its own prompt. The prompt runs once this session is idle, which can be after the
 * action ends; a failure then reaches the log rather than the action's summary.
 */
async function tellOwnSession($: Api, id: string, kind: Action): Promise<void> {
  if (kind !== 'resume' && ownTurn.id !== undefined) {
    const turnId = ownTurn.id
    ownTurn.id = undefined
    await $.turn.abort({ turnId })
  }
  const text = kind === 'pause' ? pauseText(id) : kind === 'resume' ? resumeText(id) : stopText()
  void $.prompt.submit({ text }).catch(err => addLog($, `${kind} of this session failed: ${message(err)}`))
}

async function eachSession($: Api, targets: string[], kind: Action, self: string | undefined, turns: Set<string> = new Set()): Promise<Outcome> {
  const outcome: Outcome = { done: [], failed: [] }
  for (const id of targets) {
    try {
      if (id === self) await tellOwnSession($, id, kind)
      else if (kind === 'resume') await sendOrThrow($, id, resumeText(id))
      else if (kind === 'stop') {
        if (turns.has(id)) await stopOrThrow($, id)
        await sendOrThrow($, id, stopText())
      } else {
        if (turns.has(id)) {
          await stopOrThrow($, id).catch(err =>
            addLog($, `pause could not interrupt ${shortId(id)}, so it writes its note after its step: ${message(err)}`),
          )
        }
        await sendOrThrow($, id, pauseText(id))
      }
      outcome.done.push(id)
    } catch (err) {
      outcome.failed.push(`${shortId(id)}: ${message(err)}`)
    }
  }

  return outcome
}

async function doPause($: Api): Promise<string> {
  const working = await findWorking($)
  const outcome = await eachSession($, working.ids, 'pause', working.self, working.turns)
  await $.store.set(KEY_PAUSED, [...new Set([...ids(await $.store.get(KEY_PAUSED)), ...outcome.done])])

  return summary('paused', outcome)
}

async function doResume($: Api): Promise<string> {
  const working = await findWorking($)
  const running = working.busy
  const all = [...(await resumeTargets($))].filter(id => working.inScope(id))
  const outcome = await eachSession($, all.filter(id => !running.has(id)), 'resume', working.self)
  const resumed = new Set(outcome.done)
  await $.store.set(KEY_PAUSED, ids(await $.store.get(KEY_PAUSED)).filter(id => !resumed.has(id)))
  await $.store.set(KEY_RECOVER, ids(await $.store.get(KEY_RECOVER)).filter(id => !resumed.has(id)))
  const waiting = all.filter(id => running.has(id)).length

  return summary('resumed', outcome) + (waiting > 0 ? `; ${waiting} still working, kept paused` : '')
}

async function doStop($: Api): Promise<string> {
  const working = await findWorking($)

  return summary('stopped', await eachSession($, working.ids, 'stop', working.self, working.turns))
}

async function act($: Api, name: Action): Promise<string> {
  if (name === 'pause') return doPause($)
  if (name === 'resume') return doResume($)

  return doStop($)
}

async function runAction($: Api, name: Action): Promise<void> {
  if (lastAction.isRunning === true) return
  lastAction.isRunning = true
  try {
    lastAction.startedAt = await $.clock.now()
    await update($, view, v => ({ ...v, busy: name, armed: null }))
    await writeBridge($)
    await addLog($, await act($, name))
  } catch (err) {
    await addLog($, `${name} failed: ${message(err)}`)
  } finally {
    lastAction.endedAt = await $.clock.now()
    lastAction.isRunning = false
    await update($, view, v => ({ ...v, busy: null }))
    await poll($)
  }
}

async function pressConfirmed($: Api, kind: Armed): Promise<void> {
  if ((await read($, view)).armed === kind) {
    timers.disarm?.cancel()
    timers.disarm = undefined
    await runAction($, kind)

    return
  }
  timers.disarm?.cancel()
  await update($, view, v => ({ ...v, armed: kind }))
  timers.disarm = $.clock.after(CONFIRM_MS, () => {
    void update($, view, v => (v.armed === kind ? { ...v, armed: null } : v))
  })
}

async function checkCommand($: Api): Promise<void> {
  if (bridge.dir === undefined) return
  const path = `${bridge.dir}/command.json`
  if (!(await $.fs.exists(path))) return
  let command: unknown
  try {
    command = JSON.parse(String(await $.fs.read(path)))
  } catch {
    return
  }
  if (!isObject(command)) return
  if ((await readLease($))?.sessionId !== (await $.session.id())) return
  const id = typeof command.id === 'string' ? command.id : ''
  if (id === '' || id === (await $.store.get(KEY_LAST_COMMAND))) return
  if (lastAction.isRunning === true) return
  await $.store.set(KEY_LAST_COMMAND, id)
  const at = typeof command.at === 'number' ? command.at : 0
  // A command written while an action ran has waited for it: its age counts from the end.
  const isWaiting = lastAction.startedAt !== undefined && lastAction.endedAt !== undefined && at >= lastAction.startedAt
  const since = isWaiting ? Math.max(at, lastAction.endedAt ?? at) : at
  if (!isAction(command.action)) return
  const age = (await $.clock.now()) - since
  if (age > COMMAND_TTL_MS) {
    await addLog($, `${command.action} from the bar ignored: pressed ${Math.round(age / 1000)} s ago`)

    return
  }
  await runAction($, command.action)
}

type WindowStream = AsyncIterator<{ stream?: string; text?: string }>

/**
 * Follows the bar's output for as long as it runs. The bar prints only on trouble, so its
 * first piece may never come: nothing that launches it waits here.
 */
async function followWindow($: Api, child: WindowStream): Promise<void> {
  let first: IteratorResult<{ stream?: string; text?: string }>
  try {
    first = await child.next()
  } catch (err) {
    await windowFailed($, `window did not start: ${message(err)}`)

    return
  }
  if (first.done === true) {
    await windowFailed($, 'window ended as it started')

    return
  }
  // After a good start the stream ends only with the bar or with this module's unload
  // (the engine kills the child then), so the follower reports nothing on its way out.
  try {
    for (let piece: IteratorResult<{ stream?: string; text?: string }> = first; piece.done !== true; piece = await child.next()) {
      if (piece.value.stream === 'stderr' && piece.value.text !== undefined) {
        await addLog($, `window: ${piece.value.text.trim().slice(0, WINDOW_LINE_CHARS)}`)
      }
    }
  } finally {
    bridge.isWindowStarted = false
  }
}

async function windowFailed($: Api, text: string): Promise<void> {
  bridge.failedAt = await $.clock.now()
  bridge.isWindowStarted = false
  await addLog($, `${text}; trying again in ${WINDOW_RETRY_MS / 1000} s`)
}

async function isBarAlive($: Api): Promise<boolean> {
  if (bridge.dir === undefined || !(await $.fs.exists(`${bridge.dir}/bar.json`))) return false
  try {
    const at = Number(JSON.parse(String(await $.fs.read(`${bridge.dir}/bar.json`))).at) || 0

    return (await $.clock.now()) - at <= BAR_ALIVE_MS
  } catch {
    return false
  }
}

async function startWindow($: Api): Promise<void> {
  if (bridge.dir === undefined || bridge.isWindowStarted === true) return
  bridge.isWindowStarted = true
  const isWaiting = bridge.failedAt !== undefined && (await $.clock.now()) - bridge.failedAt < WINDOW_RETRY_MS
  if (isWaiting || (await isBarAlive($))) {
    bridge.isWindowStarted = false

    return
  }
  const fallback = (await $.env.get('OS')) === 'Windows_NT' ? 'pythonw' : 'python3'
  const named = await readConfig($).then(c => c?.python, () => undefined)
  const python = typeof named === 'string' && named !== '' ? named : fallback
  const child = $.process.spawn({ argv: [python, `${$.plugin.root}/window/titlebar.pyw`, bridge.dir] })[
    Symbol.asyncIterator
  ]() as WindowStream
  void followWindow($, child).catch(() => undefined)
}

async function findBridge($: Api): Promise<void> {
  const home = (await $.env.get('USERPROFILE')) ?? (await $.env.get('HOME'))
  bridge.dir = home === undefined ? undefined : `${home}/.claude/session-control`
}

async function readLease($: Api): Promise<{ sessionId: string; heartbeatAt: number } | undefined> {
  if (bridge.dir === undefined || !(await $.fs.exists(`${bridge.dir}/lease.json`))) return undefined
  try {
    const lease = JSON.parse(String(await $.fs.read(`${bridge.dir}/lease.json`)))

    return typeof lease.sessionId === 'string' ? { sessionId: lease.sessionId, heartbeatAt: Number(lease.heartbeatAt) || 0 } : undefined
  } catch {
    return undefined
  }
}

async function writeLease($: Api, me: string): Promise<void> {
  await $.fs.write(`${bridge.dir}/lease.json`, JSON.stringify({ sessionId: me, heartbeatAt: await $.clock.now() }))
}

/** Whether this session holds the lease afterwards. */
async function tryLead($: Api, isForced = false): Promise<boolean> {
  if (bridge.dir === undefined) return false
  const me = await $.session.id()
  const lease = await readLease($)
  const now = await $.clock.now()
  if (lease?.sessionId === me) {
    await writeLease($, me)
    if (timers.ticker === undefined) await becomeController($)

    return true
  }
  const isFree = lease === undefined || now - lease.heartbeatAt > LEASE_STALE_MS
  if (!isFree && !isForced) {
    if (timers.ticker !== undefined) await stepDown($)

    return false
  }
  await writeLease($, me)
  await $.clock.sleep(LEASE_SETTLE_MS)
  if ((await readLease($))?.sessionId !== me) return false
  await addLog($, isForced ? 'controller: taken by /session-control' : 'controller: this session')
  await noteCrash($)
  await becomeController($)

  return true
}

async function stepDown($: Api): Promise<void> {
  timers.ticker?.cancel()
  timers.commands?.cancel()
  timers.ticker = undefined
  timers.commands = undefined
  await update($, view, v => ({ ...v, isController: false }))
  await addLog($, 'controller: handed to another session')
}

async function becomeController($: Api): Promise<void> {
  await update($, view, v => ({ ...v, isController: true }))
  timers.ticker?.cancel()
  timers.commands?.cancel()
  timers.ticker = $.clock.every(POLL_MS, () => {
    void poll($)
  })
  timers.commands = $.clock.every(COMMAND_MS, () => {
    void checkCommand($)
  })
  await poll($)
}

async function noteCrash($: Api): Promise<void> {
  const heartbeat = Number((await $.store.get(KEY_HEARTBEAT)) ?? 0)
  const now = await $.clock.now()
  if (heartbeat <= 0 || now - heartbeat <= DEAD_AFTER_MS) return
  const crashed = ids(await $.store.get(KEY_LAST_RUNNING))
  await $.store.set(KEY_RECOVER, [...new Set([...ids(await $.store.get(KEY_RECOVER)), ...crashed])])
  if (crashed.length > 0) {
    await addLog($, `${crashed.length} were working when the controller last ran (${clockText(heartbeat)})`, now)
  }
}

function endsWithQuestion(text: string): boolean {
  const lines = text.split('\n').filter(line => line.trim() !== '')
  const last = (lines.at(-1) ?? '').trim().replace(/[*_`]+$/, '')

  return last.endsWith('?')
}

async function waitPath($: Api): Promise<string | undefined> {
  return bridge.dir === undefined ? undefined : `${bridge.dir}/waiting-${await $.session.id()}.json`
}

/** The oldest open wait, the end of the turn included; `kind` says which, so a restart keeps only the turn's. */
function earliest(): (Mark & { kind: 'turn' | 'call' }) | undefined {
  const calls = [...waits.calls.values()].map(m => ({ ...m, kind: 'call' as const }))
  const all = waits.turnEnd === undefined ? calls : [...calls, { ...waits.turnEnd, kind: 'turn' as const }]

  return all.sort((a, b) => a.since - b.since)[0]
}

/** Writes this session's waiting-<id>.json when it changed; writes run one at a time, in order. */
function writeWait($: Api): Promise<void> {
  waits.chain = waits.chain.then(async () => {
    const path = await waitPath($)
    if (path === undefined) return
    const text = JSON.stringify(earliest() ?? { since: null, reason: null })
    if (text === waits.written) return
    await $.fs.write(path, text)
    waits.written = text
  }).catch(err => addLog($, `waiting state not written: ${message(err)}`))

  return waits.chain
}

async function openWait($: Api, key: string, reason: string): Promise<void> {
  if (waits.calls.has(key)) return
  waits.calls.set(key, { since: await $.clock.now(), reason })
  await writeWait($)
}

/** A key of its own for each call, as two questions can be open at once in two loops. */
async function openCall($: Api, reason: string): Promise<string> {
  waits.seq += 1
  const key = `call:${waits.seq}`
  await openWait($, key, reason)

  return key
}

async function closeWait($: Api, key: string): Promise<void> {
  if (waits.calls.delete(key)) await writeWait($)
}

/**
 * A process that restarts keeps the turn's question; an open dialog did not survive it.
 * With no file yet (the first start under this version) it writes none: a file would make
 * the scanner trust this mod over the transcript, which may hold a question asked before.
 */
async function restoreWait($: Api): Promise<void> {
  const path = await waitPath($)
  waits.turnEnd = undefined
  if (path === undefined || !(await $.fs.exists(path))) return
  try {
    const saved: unknown = JSON.parse(String(await $.fs.read(path)))
    if (isObject(saved) && saved.kind === 'turn' && typeof saved.since === 'number' && typeof saved.reason === 'string') {
      waits.turnEnd = { since: saved.since, reason: saved.reason }
    }
  } catch {
    // A file cut short holds nothing to keep; the write below replaces it.
  }
  await writeWait($)
}

const loopOf = (agentId: string | undefined) => agentId ?? MAIN_LOOP

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const started = await next(e)
    await $.command.register({
      name: COMMAND,
      description: 'Make this session the controller of the Pause / Resume / Stop bar',
    })
    await $.tool.register({
      name: STATUS_TOOL,
      description: 'Session control diagnostics: runs one poll of the other sessions now and returns the bar state and the last error.',
    })
    await findBridge($)
    await restoreWait($)
    timers.lease?.cancel()
    timers.lease = $.clock.every(LEASE_MS, () => {
      void tryLead($)
    })
    await tryLead($)

    return started
  })

  on('turn.start', async ($, e, next) => {
    if (e.agentId === undefined) {
      ownTurn.id = e.turnId
      waits.turnEnd = undefined
      waits.asked = false
      await writeWait($)
    }

    return next(e)
  })

  // A model request means every dialog of that loop was answered: the person allowed or
  // denied, or the call ended. No event marks the click itself.
  on('turn.step', async function* ($, e, next) {
    await closeWait($, `permission:${loopOf(e.agentId)}`)

    return yield* next(e)
  })

  on('turn.complete', async ($, e, next) => {
    await closeWait($, `permission:${loopOf(e.agentId)}`)
    if (e.agentId !== undefined) return next(e)
    if (ownTurn.id === e.turnId) ownTurn.id = undefined
    if (e.reason === 'answer' && (waits.asked || endsWithQuestion(e.answer))) {
      waits.turnEnd = { since: await $.clock.now(), reason: waits.asked ? 'wrap-up' : 'reply' }
      await writeWait($)
    }

    return next(e)
  })

  // Raised only when a dialog is about to be shown to the person, after auto mode's classifier.
  on('classic.PermissionRequest', async ($, e, next) => {
    await openWait($, `permission:${loopOf(e.agent_id)}`, 'permission')

    return next(e)
  })

  on('classic.PostToolUse', async ($, e, next) => {
    await closeWait($, `permission:${loopOf(e.agent_id)}`)

    return next(e)
  })

  on('classic.PostToolUseFailure', async ($, e, next) => {
    await closeWait($, `permission:${loopOf(e.agent_id)}`)

    return next(e)
  })

  on('classic.PermissionDenied', async ($, e, next) => {
    await closeWait($, `permission:${loopOf(e.agent_id)}`)

    return next(e)
  })

  on('tool.call', { tool: 'AskUserQuestion' }, async ($, e, next) => {
    const key = await openCall($, PERSON_TOOLS.AskUserQuestion)
    try {
      return await next(e)
    } finally {
      await closeWait($, key)
    }
  })

  on('tool.call', { tool: 'ExitPlanMode' }, async ($, e, next) => {
    const key = await openCall($, PERSON_TOOLS.ExitPlanMode)
    try {
      return await next(e)
    } finally {
      await closeWait($, key)
    }
  })

  on('tool.call', { tool: WRAP_UP }, async (_, e, next) => {
    const given = e as unknown as { ask?: unknown; blocked?: unknown; agentId?: string }
    if (given.agentId === undefined) waits.asked = (typeof given.ask === 'string' && given.ask !== '') || given.blocked === true

    return next(e)
  })

  on('tool.call', { tool: `mcp__${PANE}__${STATUS_TOOL}` }, async $ => {
    await poll($)

    return {
      result: JSON.stringify({
        view: await read($, view),
        heartbeat: await $.store.get(KEY_HEARTBEAT),
        lastRunning: await $.store.get(KEY_LAST_RUNNING),
        bridge: bridge.dir,
        isWindowStarted: bridge.isWindowStarted === true,
      }),
    }
  })

  on('command.run', { command: COMMAND }, async $ => {
    await findBridge($)
    if (bridge.dir === undefined) return { text: 'Neither USERPROFILE nor HOME is set, so there is no ~/.claude/session-control folder for the bar.' }
    if (await tryLead($, true)) return { text: 'This session now controls the others. The bar sits in the title bar.' }

    return { text: 'Another session wrote the lease at the same moment and kept control; run /session-control again.' }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const v = await read($, view)
    const lines = v.log.slice(-(e.props.placement === 'widget' ? WIDGET_LOG_LINES : PANE_LOG_LINES))
    const resumeLabel = v.pending > 0 ? `Resume (${v.pending})` : 'Resume'
    const stopLabel = v.armed === 'stop' ? 'Confirm stop' : 'Stop'

    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="row" gap={1}>
          <Text color={v.working > 0 ? 'success' : 'subtle'}>●</Text>
          <Text bold>{String(v.working)}</Text>
          <Text dimColor>{`working${v.subagents > 0 ? `, ${v.subagents} subagent${v.subagents === 1 ? '' : 's'}` : ''}${v.busy !== null ? `, ${v.busy}…` : ''}`}</Text>
        </Box>
        <Box flexDirection="row" gap={1}>
          <Button key="pause" label="Pause" onPress={() => runAction($, 'pause')} />
          <Button
            key="resume"
            label={resumeLabel}
            onPress={() => runAction($, 'resume')}
          />
          <Button
            key="stop"
            label={stopLabel}
            variant={v.armed === 'stop' ? 'primary' : undefined}
            onPress={() => pressConfirmed($, 'stop')}
          />
        </Box>
        {v.error !== null && <Text color="error">{v.error}</Text>}
        <Box flexDirection="column">
          {lines.map(line => (
            <Text dimColor>{`${clockText(line.at)} ${line.text}`}</Text>
          ))}
        </Box>
        {!v.isController && <Text dimColor>Another session controls the bar; /session-control takes over.</Text>}
      </Box>
    )
  })
}
