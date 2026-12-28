import { useTranslation } from '../../i18n/language'
import Logo from '../ui/Logo'
import NavItems from './NavItems'

export default function Sidebar(props) {
  const t = useTranslation()
  return (
    <aside className="sticky top-0 hidden h-dvh overflow-auto border-r border-ink/10 bg-white/60 px-5 py-7 lg:block">
      <div className="pl-2"><Logo /></div>
      <nav aria-label={t("Main")} className="mt-12 grid gap-2">
        <NavItems {...props} />
      </nav>
    </aside>
  )
}
