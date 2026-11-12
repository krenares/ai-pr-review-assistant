import { useEffect, useState } from 'react'
import { checkBackendHealth } from '../api/health'

type ConnectionStatus = 'checking' | 'connected' | 'unavailable'

const statusLabels: Record<ConnectionStatus, string> = {
  checking: 'Checking backend connection…',
  connected: 'Backend Connected',
  unavailable: 'Backend Unavailable',
}

export default function BackendStatus() {
  const [status, setStatus] = useState<ConnectionStatus>('checking')

  useEffect(() => {
    const controller = new AbortController()
    let active = true
    // A stalled request should become unavailable rather than load indefinitely.
    const timeout = window.setTimeout(() => controller.abort(), 5000)

    async function checkConnection() {
      try {
        const healthy = await checkBackendHealth(controller.signal)
        if (active) setStatus(healthy ? 'connected' : 'unavailable')
      } catch {
        if (active) setStatus('unavailable')
      } finally {
        window.clearTimeout(timeout)
      }
    }

    void checkConnection()

    return () => {
      active = false
      window.clearTimeout(timeout)
      controller.abort()
    }
  }, [])

  return (
    <p className={`backend-status backend-status--${status}`} role="status">
      <span className="backend-status-dot" aria-hidden="true" />
      {statusLabels[status]}
    </p>
  )
}
