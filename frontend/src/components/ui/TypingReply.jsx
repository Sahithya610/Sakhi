import { useTranslation } from '../../i18n/language'
import { useEffect, useLayoutEffect, useState } from 'react'
import MessageBubble from './MessageBubble'

export default function TypingReply({ text, onFinish, log }) {
  const t = useTranslation()
  const [length, setLength] = useState(0)

  useEffect(() => {
    if (!text) return
    let count = 0
    const step = Math.max(1, Math.ceil(text.length / 40))
    function reveal() {
      count += step
      if (count >= text.length) {
        onFinish()
        return
      }
      setLength(count)
      timer = setTimeout(reveal, 35)
    }
    let timer = setTimeout(reveal, 0)
    return () => clearTimeout(timer)
  }, [text, onFinish])

  useLayoutEffect(() => {
    log.current?.scrollTo({ top: log.current.scrollHeight })
  }, [length, log])

  const dots = (
    <span className="inline-flex items-center gap-1 text-sm">
      {[0, 1, 2].map(index => (
        <span key={index} className="size-2 rounded-full bg-primary motion-safe:animate-pulse"
          style={{ animationDelay: index * 160 + 'ms' }} />
      ))}
      <span className="ml-2">{t("Sakhi is typing...")}</span>
    </span>
  )

  return (
    <div aria-hidden="true">
      <MessageBubble role="assistant" text={length ? text.slice(0, length) : dots} />
    </div>
  )
}
