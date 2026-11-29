export type Action = 'pause' | 'resume' | 'stop'

export type Armed = 'stop'

export type LogLine = { at: number; text: string }

export type View = {
  working: number
  log: LogLine[]
  armed: Armed | null
  busy: string | null
  error: string | null
  pending: number
  subagents: number
  isScanned: boolean
  isController: boolean
}

export type Bridge = {
  updatedAt: number
  working: number
  pending: number
  subagents: number
  isScanned: boolean
  busy: string | null
  error: string | null
  log: LogLine[]
  lastCommand: string
}

declare module 'claude-code' {
  interface PluginState {
    'session-control': { view: Shaped<View> }
  }
}
