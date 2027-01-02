import { useTranslation } from '../../i18n/language'
import { navigation } from '../../constants/navigation'

export default function NavItems({ page, navigate }) {
  const t = useTranslation()
  return navigation.map(({ name, icon: Icon }) => (
    <button
      type="button"
      key={name}
      aria-current={page === name ? 'page' : undefined}
      onClick={() => navigate(name)}
      className="flex min-w-0 [overflow-wrap:anywhere] min-h-14 cursor-pointer flex-col items-center justify-center gap-1 rounded-xl text-[clamp(0.625rem,3vw,0.875rem)] font-medium motion-safe:transition-colors hover:bg-accent aria-[current=page]:bg-ink aria-[current=page]:font-bold aria-[current=page]:text-canvas lg:flex-row lg:justify-start lg:gap-3 lg:px-4 lg:text-base"
    >
      <span aria-hidden="true" className="nav-icon inline-flex shrink-0">
        <Icon size={21} />
      </span>
      {t(name)}
    </button>
  ))
}
