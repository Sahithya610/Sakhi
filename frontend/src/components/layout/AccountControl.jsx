import { useTranslation } from '../../i18n/language'
import { useId, useRef, useState } from 'react'
import { CircleUserRound, LogOut } from 'lucide-react'

export default function AccountControl({ name, pending, onLogout }) {
  const t = useTranslation()
  const [open, setOpen] = useState(false)
  const trigger = useRef(null)
  const id = useId()

  return (
    <div className="relative" onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false)
    }} onKeyDown={event => {
      if (event.key === 'Escape') {
        setOpen(false)
        trigger.current.focus()
      }
    }}>
      <button ref={trigger} type="button" aria-expanded={open} aria-controls={id}
        aria-label={t('Account, {name}', { name })} onClick={() => setOpen(!open)}
        className="flex min-h-12 min-w-12 cursor-pointer items-center justify-center gap-2 rounded-full bg-support px-3 font-bold hover:bg-accent">
        <CircleUserRound aria-hidden="true" size={22} />
        <span className="hidden max-w-32 truncate sm:block">{name}</span>
      </button>
      <div hidden={!open} id={id}
        className="absolute top-full right-0 z-30 mt-6 w-56 rounded-2xl border border-ink/15 bg-canvas p-3 shadow-panel">
        <p className="mb-2 px-2 font-bold wrap-anywhere">{name}</p>
        <button type="button" onClick={() => {
          setOpen(false)
          trigger.current.focus()
          onLogout()
        }} disabled={Boolean(pending)}
          className="flex min-h-12 w-full cursor-pointer items-center justify-center gap-2 rounded-xl bg-accent font-bold text-action hover:bg-action hover:text-white disabled:cursor-wait">
          <LogOut aria-hidden="true" size={18} />
          {t(pending === 'logout' ? 'Logging out...' : 'Log out')}
        </button>
      </div>
    </div>
  )
}
