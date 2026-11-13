import { useEffect, useState } from 'react'
import { HistoryRequestError } from '../api/reviewHistory'

type State<T> = { key: string } & (
  | { status: 'loading'; data?: never; error?: never }
  | { status: 'ready'; data: T; error?: never }
  | { status: 'error'; error: HistoryRequestError; data?: never }
)

export default function useHistoryResource<T>(key: string, load: (signal: AbortSignal) => Promise<T>) {
  const [attempt, setAttempt] = useState(0)
  const requestKey = `${key}:${attempt}`
  const [state, setState] = useState<State<T>>({ key: requestKey, status: 'loading' })
  useEffect(() => {
    const controller = new AbortController()
    setState({ key: requestKey, status: 'loading' })
    void load(controller.signal).then(data => {
      if (!controller.signal.aborted) setState({ key: requestKey, status: 'ready', data })
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setState({ key: requestKey, status: 'error',
        error: failure instanceof HistoryRequestError ? failure : new HistoryRequestError('Could not load this saved review.') })
    })
    return () => controller.abort()
  }, [requestKey, load])
  const current: State<T> = state.key === requestKey ? state : { key: requestKey, status: 'loading' }
  return { state: current, refresh: () => setAttempt(value => value + 1) }
}
