import { useTranslation } from '../../i18n/language'
import { navigation } from '../../constants/navigation'
import { motion, useReducedMotion } from 'motion/react'

export default function NavItems({ page, navigate }) {
  const t = useTranslation()
  const reduced = useReducedMotion()
  return navigation.map(({ name, icon: Icon }) => (
    <button
      type="button"
      key={name}
      aria-current={page === name ? 'page' : undefined}
      onClick={() => navigate(name)}
      className="flex min-h-14 cursor-pointer flex-col items-center justify-center gap-1 rounded-xl text-[clamp(0.625rem,3vw,0.875rem)] font-medium motion-safe:transition-colors hover:bg-accent aria-[current=page]:bg-ink aria-[current=page]:font-bold aria-[current=page]:text-canvas lg:flex-row lg:justify-start lg:gap-3 lg:px-4 lg:text-base"
    >
      <motion.span aria-hidden="true" className="inline-flex shrink-0" initial={false}
        animate={{ scale: page === name && !reduced ? [1, 1.14, 1] : 1 }}
        transition={{ duration: reduced ? 0 : 0.28, ease: 'easeOut' }}>
        <Icon size={21} />
      </motion.span>
      {t(name)}
    </button>
  ))
}
