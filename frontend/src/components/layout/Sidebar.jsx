import Logo from '../ui/Logo'
import NavItems from './NavItems'

export default function Sidebar(props) {
  return (
    <aside className="sticky top-0 hidden h-dvh overflow-auto border-r border-ink/10 bg-white/60 px-5 py-7 lg:block">
      <div className="pl-2"><Logo /></div>
      <nav aria-label="Main" className="mt-12 grid gap-2">
        <NavItems {...props} />
      </nav>
    </aside>
  )
}
