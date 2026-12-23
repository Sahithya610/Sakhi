import { useRef, useState } from 'react'
import AppLayout from './components/layout/AppLayout'
import Home from './pages/Home'
import Understand from './pages/Understand'
import Placeholder from './pages/Placeholder'
import { navigation } from './constants/navigation'

export default function App() {
  const [{ page, entry }, setView] = useState({ page: 'Home' })
  const [locale, setLocale] = useState('en-IN')
  const main = useRef(null)

  function navigate(name, entry) {
    setView({ page: name, entry })
    window.scrollTo(0, 0)
    main.current.focus({ preventScroll: true })
  }

  function renderPage() {
    if (page === 'Home') return <Home navigate={navigate} />
    if (page === 'Understand') return <Understand entry={entry} locale={locale} onHome={() => navigate('Home')} />
    return <Placeholder item={navigation.find(item => item.name === page)} navigate={navigate} />
  }

  return (
    <AppLayout page={page} navigate={navigate} mainRef={main} locale={locale} onLocaleChange={setLocale}>
      {renderPage()}
    </AppLayout>
  )
}
