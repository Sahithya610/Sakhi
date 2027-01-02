import { useTranslation } from '../../i18n/language'
import NavItems from './NavItems'

export default function MobileNavigation(props) {
  const t = useTranslation()
  return (
    <nav aria-label={t("Main")} className="sticky bottom-0 z-10 mt-auto grid grid-cols-5 border-t border-ink/15 bg-canvas p-2 pb-[calc(0.5rem+env(safe-area-inset-bottom))] lg:hidden">
      <NavItems {...props} />
    </nav>
  )
}
