import { useTranslation } from '../../i18n/language'
export default function Logo({ iconOnly = false }) {
  const t = useTranslation()
  return (
    <span className="inline-flex items-center gap-1 font-heading text-3xl font-extrabold tracking-tight">
      <img width="48" height="48" src="/sakhi.svg" alt={t(iconOnly ? 'Sakhi' : '')} />
      {!iconOnly && <span>sakhi<span className="text-action">.</span></span>}
    </span>
  )
}
