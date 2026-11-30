export type Action = 'pause' | 'resume' | 'stop'

export type Armed = 'stop'

export type LogLine = { at: number; text: string }

/** A session waiting on the user since `since` (epoch ms): `question`, `plan`, `permission`, `wrap-up` or `reply`. */
export type Waiting = { sessionId: string; title: string; since: number; reason: string }

export type View = {
  working: number
  waiting: Waiting[]
  log: LogLine[]
  armed: Armed | null
  busy: Action | null
  error: string | null
  pending: number
  subagents: number
  isScanned: boolean
  isController: boolean
}

/**
 * status.json, written by the mod on every poll and read by the bar (window/titlebar.pyw).
 * `updatedAt` is epoch milliseconds; the bar reads the controller as offline past 15 s.
 * `pending` counts paused or recovered sessions in scope that are not working.
 * `waiting` lists the sessions in scope waiting on the user, oldest first; `working` leaves them out.
 * `isScanned` is false when activity.json is missing or stale, so only turns are counted.
 * `log` holds the last 20 lines; `lastCommand` is the id of the last command.json taken.
 */
export type Bridge = Pick<View, 'working' | 'waiting' | 'pending' | 'subagents' | 'isScanned' | 'busy' | 'error' | 'log'> & {
  updatedAt: number
  lastCommand: string
}

declare module 'claude-code' {
  interface PluginState {
    'session-control': { view: Shaped<View> }
  }
}
