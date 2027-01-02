import { useEffect, useState } from 'react'
import { getProducts } from '../../services/understand'

// Share one lookup between overview rows and registered-unit controls.
export default function useProducts(sourceId) {
  const [result, setResult] = useState(null)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!sourceId) return
    const controller = new AbortController()
    const { signal } = controller
    const timer = setTimeout(async () => {
      try {
        const items = await getProducts({ signal })
        const products = items.filter(item => item.id && item.unit && item.name)
        if (!signal.aborted) setResult({ sourceId, products })
      } catch {
        if (!signal.aborted) setResult({ sourceId, products: [] })
      }
    }, 0)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [sourceId, attempt])

  function reload() {
    setResult(null)
    setAttempt(count => count + 1)
  }

  return { products: sourceId && result?.sourceId === sourceId ? result.products : null, reload }
}
