import { useTranslation } from '../../i18n/language'
import { motion, useReducedMotion } from 'motion/react'

export default function Verified({ identity, pending, error, onLogout }) {
  const t = useTranslation()
  const reduced = useReducedMotion()
  return (
    <main className="mx-auto my-auto w-full max-w-sm text-center">
      <svg viewBox="0 0 100 100" width="112" height="112" className="mx-auto mb-6" aria-hidden="true">
        <circle cx="50" cy="50" r="50" fill="#DCEBDD" />
        <motion.path d="M27 51l15 15 31-33" fill="none" stroke="#34463D" strokeWidth="6"
          strokeLinecap="round" strokeLinejoin="round" initial={reduced ? false : { pathLength: 0 }}
          animate={{ pathLength: 1 }} transition={{ duration: 0.45, ease: 'easeOut' }} />
      </svg>
      <div role="status" className="success-copy">
        <h1 className="text-3xl font-extrabold tracking-tight sm:text-4xl">{t("You're verified!")}</h1>
        <p className="mt-3 text-balance sm:text-lg">{t("You're one step closer to growing your business with Sakhi.")}</p>
        {identity.onboarding_required && <p className="mt-4 font-bold">{t("Next step: set up your business.")}</p>}
      </div>
      <button type="button" disabled={pending} onClick={onLogout}
        className="mt-6 min-h-12 cursor-pointer rounded-full border border-ink px-6 font-bold hover:bg-support disabled:cursor-wait">
        {t(pending ? 'Logging out...' : 'Log out')}
      </button>
      <p role="alert" className="mt-3 text-sm text-action">{t(error)}</p>
    </main>
  )
}
