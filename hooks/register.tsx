import { atom, read, update } from 'claude-code'
import type { Hook, Register } from 'claude-code'

import type { Action, Armed, Bridge, LogLine, View } from '../types'

const PANE = 'session-control'
const TITLE = 'Session control'
const POLL_MS = 5000
const COMMAND_MS = 1000
const CONFIRM_MS = 3000
const LOG_MAX = 50
const DEAD_AFTER_MS = 30000
const COMMAND_TTL_MS = 15000
const ACTIVITY_FRESH_MS = 15000
const LEASE_MS = 5000
const LEASE_STALE_MS = 15000
const BAR_ALIVE_MS = 5000

// list_sessions answers about 730 characters per session; past the tool-output cap the
// app replaces the whole list with an "exceeds maximum allowed tokens" error (measured
// 2026-11-29: limit 200 gave 73,459 characters and that error). The list is newest first,
// so a running session is always near its top.
const LIST_LIMIT = 50

const LIST = 'mcp__ccd_session_mgmt__list_sessions'
const SEND = 'mcp__ccd_session_mgmt__send_message'
const STOP = 'mcp__ccd_session_mgmt__stop_session'

const KEY_HEARTBEAT = 'heartbeat'
const KEY_LAST_RUNNING = 'lastRunning'
const KEY_PAUSED = 'paused'
const KEY_RECOVER = 'recover'
const KEY_LAST_COMMAND = 'lastCommand'

const INITIAL: View = {
  working: 0,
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
  shape: 'view-4',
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

type Activity = { sessionId: string; cliIds: string[]; subagents: number; reasons: string[] }

type Working = { ids: string[]; turns: Set<string>; inScope: (id: string) => boolean; subagents: number; isScanned: boolean }

const timers: { ticker?: Timer; commands?: Timer; disarm?: Timer; lease?: Timer } = {}
const lastAction: { startedAt?: number; endedAt?: number } = {}
const bridge: { dir?: string; isWindowStarted?: boolean } = {}

function pauseText(id: string): string {
  return [
    '[Session control] PAUSE requested by the user.',
    'Do not start any new step, subagent or background task.',
    'Subagents and background tasks already running may finish; record what they were doing.',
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
    subagents: v.subagents,
    isScanned: v.isScanned,
    pending: v.pending,
    busy: v.busy,
    error: v.error,
    log: v.log.slice(-20),
    lastCommand: String((await $.store.get(KEY_LAST_COMMAND)) ?? ''),
  }
  await $.fs.write(`${bridge.dir}/status.json`, JSON.stringify(status))
}

async function readScope($: Api): Promise<string | undefined> {
  if (bridge.dir === undefined || !(await $.fs.exists(`${bridge.dir}/config.json`))) return undefined
  let group: unknown
  try {
    group = JSON.parse(String(await $.fs.read(`${bridge.dir}/config.json`))).group
  } catch (err) {
    throw new Error(`config.json: ${message(err)}`)
  }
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
    throw new Error(`list_sessions: ${text.slice(0, 300)}`)
  }
  const rows: unknown = JSON.parse(text)
  if (!Array.isArray(rows)) throw new Error('list_sessions did not answer a list')

  return rows.filter((r): r is SessionRow => typeof r?.sessionId === 'string' && !r.isArchived)
}

async function sendOrThrow($: Api, sessionId: string, text: string): Promise<void> {
  const out = await $.tool.call({ tool: SEND, session_id: sessionId, message: text })
  if ('deny' in out && out.deny) throw new Error(out.deny)
  if (out.isError === true) throw new Error(out.text ?? 'send_message failed')
}

async function stopOrThrow($: Api, sessionId: string): Promise<void> {
  const out = await $.tool.call({ tool: STOP, session_id: sessionId })
  if ('deny' in out && out.deny) throw new Error(out.deny)
  if (out.isError === true) throw new Error(out.text ?? 'stop_session failed')
}

type Scanned = { list: Activity[]; isFresh: boolean; known?: Map<string, string[]> }

/** `known`: every unarchived session the scan read, with its transcript ids; only from a fresh scan. */
async function readActivity($: Api): Promise<Scanned> {
  if (bridge.dir === undefined) return { list: [], isFresh: false }
  try {
    const raw = JSON.parse(String(await $.fs.read(`${bridge.dir}/activity.json`)))
    const isFresh = (await $.clock.now()) - Number(raw.scannedAt ?? 0) <= ACTIVITY_FRESH_MS
    const isEntry = (a: Activity) => typeof a?.sessionId === 'string' && Array.isArray(a.cliIds)
    const list: Activity[] = Array.isArray(raw.working) ? raw.working.filter(isEntry) : []
    const known = isFresh && Array.isArray(raw.sessions)
      ? new Map<string, string[]>(raw.sessions.filter(isEntry).map((a: Activity) => [a.sessionId, a.cliIds]))
      : undefined

    return { list: isFresh ? list : [], isFresh, known }
  } catch {
    return { list: [], isFresh: false }
  }
}

async function findWorking($: Api): Promise<Working> {
  const group = await readScope($)
  const rows = await listSessions($, group)
  const me = await $.session.id()
  const activity = await readActivity($)
  const listed = new Set(rows.map(r => r.sessionId))
  // The list stops at LIST_LIMIT rows and leaves out this session; with no group, the scan's
  // records name every other unarchived session.
  const isScannedOther = (id: string) => activity.known?.get(id)?.includes(me) === false
  const inScope = (id: string) => listed.has(id) || (group === undefined && isScannedOther(id))
  const turns = new Set(rows.filter(r => r.isRunning).map(r => r.sessionId))
  const others = activity.list.filter(a => !a.cliIds.includes(me) && inScope(a.sessionId))
  const ids = [...new Set([...turns, ...others.map(a => a.sessionId)])]
  const subagents = others.reduce((n, a) => n + (Number(a.subagents) || 0), 0)

  return { ids, turns, inScope, subagents, isScanned: activity.isFresh }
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
    const before = await read($, view)
    await update($, view, v => ({
      ...v,
      working: running.length,
      subagents: working.subagents,
      isScanned: working.isScanned,
      pending,
      error: null,
    }))
    if (before.working !== running.length || before.log.length === 0) {
      await addLog($, `${running.length} working`, now)
    }
  } catch (err) {
    await update($, view, v => ({ ...v, error: message(err) }))
  }
  await writeBridge($)
  await startWindow($)
}

async function eachSession($: Api, targets: string[], kind: Action, turns: Set<string> = new Set()): Promise<Outcome> {
  const outcome: Outcome = { done: [], failed: [] }
  for (const id of targets) {
    try {
      if (kind === 'stop') {
        if (turns.has(id)) await stopOrThrow($, id)
        await sendOrThrow($, id, stopText())
      } else await sendOrThrow($, id, kind === 'pause' ? pauseText(id) : resumeText(id))
      outcome.done.push(id)
    } catch (err) {
      outcome.failed.push(`${id.slice(6, 14)}: ${message(err)}`)
    }
  }

  return outcome
}

async function doPause($: Api): Promise<string> {
  const running = (await findWorking($)).ids
  const outcome = await eachSession($, running, 'pause')
  await $.store.set(KEY_PAUSED, [...new Set([...ids(await $.store.get(KEY_PAUSED)), ...outcome.done])])

  return summary('paused', outcome)
}

async function doResume($: Api): Promise<string> {
  const working = await findWorking($)
  const running = new Set(working.ids)
  const all = [...(await resumeTargets($))].filter(id => working.inScope(id))
  const outcome = await eachSession($, all.filter(id => !running.has(id)), 'resume')
  const resumed = new Set(outcome.done)
  await $.store.set(KEY_PAUSED, ids(await $.store.get(KEY_PAUSED)).filter(id => !resumed.has(id)))
  await $.store.set(KEY_RECOVER, ids(await $.store.get(KEY_RECOVER)).filter(id => !resumed.has(id)))
  const waiting = all.filter(id => running.has(id)).length

  return summary('resumed', outcome) + (waiting > 0 ? `; ${waiting} still working, kept paused` : '')
}

async function doStop($: Api): Promise<string> {
  const working = await findWorking($)

  return summary('stopped', await eachSession($, working.ids, 'stop', working.turns))
}

async function act($: Api, name: Action): Promise<string> {
  if (name === 'pause') return doPause($)
  if (name === 'resume') return doResume($)

  return doStop($)
}

async function runAction($: Api, name: Action): Promise<void> {
  if ((await read($, view)).busy !== null) return
  await update($, view, v => ({ ...v, busy: name, armed: null }))
  lastAction.startedAt = await $.clock.now()
  await writeBridge($)
  try {
    await addLog($, await act($, name))
  } catch (err) {
    await addLog($, `${name} failed: ${message(err)}`)
  } finally {
    lastAction.endedAt = await $.clock.now()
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
  let command: { id?: unknown; action?: unknown; at?: unknown }
  try {
    command = JSON.parse(String(await $.fs.read(path)))
  } catch {
    return
  }
  if ((await readLease($))?.sessionId !== (await $.session.id())) return
  const id = typeof command.id === 'string' ? command.id : ''
  if (id === '' || id === (await $.store.get(KEY_LAST_COMMAND))) return
  if ((await read($, view)).busy !== null) return
  await $.store.set(KEY_LAST_COMMAND, id)
  const at = typeof command.at === 'number' ? command.at : 0
  // A command written while an action ran has waited for it: its age counts from the end.
  const isWaiting = lastAction.startedAt !== undefined && lastAction.endedAt !== undefined && at >= lastAction.startedAt
  const since = isWaiting ? Math.max(at, lastAction.endedAt ?? at) : at
  if (!isAction(command.action) || (await $.clock.now()) - since > COMMAND_TTL_MS) return
  await runAction($, command.action)
}

type WindowStream = AsyncIterator<{ stream?: string; text?: string }>

async function followWindow(
  $: Api,
  child: WindowStream,
  first: IteratorResult<{ stream?: string; text?: string }>,
): Promise<void> {
  try {
    for (let piece = first; piece.done !== true; piece = await child.next()) {
      if (piece.value.stream === 'stderr' && piece.value.text !== undefined) {
        await addLog($, `window: ${piece.value.text.trim().slice(0, 200)}`)
      }
    }
  } finally {
    bridge.isWindowStarted = false
  }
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
  if (bridge.dir === undefined || bridge.isWindowStarted === true || (await isBarAlive($))) return
  bridge.isWindowStarted = true
  const fallback = (await $.env.get('OS')) === 'Windows_NT' ? 'pythonw' : 'python3'
  const python = String((await $.store.get('python')) ?? fallback)
  const child = $.process.spawn({ argv: [python, `${$.plugin.root}/window/titlebar.pyw`, bridge.dir] })[
    Symbol.asyncIterator
  ]() as WindowStream
  let first: IteratorResult<{ stream?: string; text?: string }>
  try {
    first = await child.next()
  } catch (err) {
    bridge.isWindowStarted = false
    await addLog($, `window did not start: ${message(err)}`)

    return
  }
  if (first.done === true) {
    bridge.isWindowStarted = false

    return
  }
  // After a good start the stream ends only with the bar or with this module's unload
  // (the engine kills the child then), so the follower reports nothing on its way out.
  void followWindow($, child, first).catch(() => undefined)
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

async function tryLead($: Api, isForced = false): Promise<void> {
  if (bridge.dir === undefined) return
  const me = await $.session.id()
  const lease = await readLease($)
  const now = await $.clock.now()
  if (lease?.sessionId === me) {
    await writeLease($, me)
    if (timers.ticker === undefined) await becomeController($)

    return
  }
  const isFree = lease === undefined || now - lease.heartbeatAt > LEASE_STALE_MS
  if (!isFree && !isForced) {
    if (timers.ticker !== undefined) await stepDown($)

    return
  }
  await writeLease($, me)
  await $.clock.sleep(300)
  if ((await readLease($))?.sessionId !== me) return
  await addLog($, isForced ? 'controller: taken by /session-control' : 'controller: this session')
  await noteCrash($)
  await becomeController($)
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

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const started = await next(e)
    await $.command.register({
      name: 'session-control',
      description: 'Make this session the controller of the Pause / Resume / Stop bar',
    })
    await $.tool.register({
      name: 'status',
      description: 'Session control diagnostics: runs one poll of the other sessions now and returns the bar state and the last error.',
    })
    await findBridge($)
    timers.lease?.cancel()
    timers.lease = $.clock.every(LEASE_MS, () => {
      void tryLead($)
    })
    await tryLead($)

    return started
  })

  on('tool.call', { tool: 'mcp__session-control__status' }, async $ => {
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

  on('command.run', { command: 'session-control' }, async $ => {
    await findBridge($)
    await tryLead($, true)

    return { text: 'This session now controls the others. The bar sits in the title bar.' }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const v = await read($, view)
    const lines = v.log.slice(e.props.placement === 'widget' ? -2 : -12)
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
