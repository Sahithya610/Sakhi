import { useRef, useState } from 'react'
import AppLayout from './components/layout/AppLayout'
import Home from './pages/Home'
import Placeholder from './pages/Placeholder'
import { navigation } from './constants/navigation'

export default function App() {
  const [page, setPage] = useState('Home')
  const main = useRef(null)

  function navigate(name) {
    setPage(name)
    window.scrollTo(0, 0)
    main.current.focus({ preventScroll: true })
  }

  return (
    <AppLayout page={page} navigate={navigate} mainRef={main}>
      {page === 'Home'
        ? <Home navigate={navigate} />
        : <Placeholder item={navigation.find(item => item.name === page)} navigate={navigate} />}
    </AppLayout>
  )
}
