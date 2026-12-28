import { useEffect, useState } from 'react'

// Only the latest mounted reader may publish. Shared reads live until session
// cleanup, while page-specific requests also receive this cancellation signal.
export function useRead(load, version = 0) {
  const [result, setResult] = useState({})
  const [attempt, retry] = useState(0)
  useEffect(() => {
    if (!load) return
    const controller = new AbortController()
    const { signal } = controller
    const timer = setTimeout(async () => {
      try {
        const data = await load(signal)
        if (!signal.aborted) setResult({ load, version, attempt, data })
      } catch {
        if (!signal.aborted) setResult({ load, version, attempt, failed: true })
      }
    }, 0)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [load, version, attempt])

  const same = result.load === load
  const loading = Boolean(load && (!same || version !== result.version || attempt !== result.attempt))
  return { data: same ? result.data : undefined, loading, failed: same && !loading && result.failed,
    retry: () => retry(n => n + 1) }
}
