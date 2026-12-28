import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'

const root = createRoot(document.getElementById('root'))

// Select the isolated preview before App mounts or starts session restoration.
if (import.meta.env.DEV && new URLSearchParams(window.location.search).get('preview') === 'my-business') {
  import('./previews/MyBusinessPreview.jsx').then(({ default: Preview }) => {
    root.render(<StrictMode><Preview /></StrictMode>)
  })
} else if (import.meta.env.DEV && new URLSearchParams(window.location.search).get('preview') === 'reconcile') {
  import('./previews/ReconcilePreview.jsx').then(({ default: Preview }) => {
    root.render(<StrictMode><Preview /></StrictMode>)
  })
} else if (import.meta.env.DEV && new URLSearchParams(window.location.search).get('preview') === 'decide') {
  import('./previews/DecidePreview.jsx').then(({ default: Preview }) => {
    root.render(<StrictMode><Preview /></StrictMode>)
  })
} else if (import.meta.env.DEV && new URLSearchParams(window.location.search).get('preview') === 'voice') {
  import('./previews/VoicePreview.jsx').then(({ default: Preview }) => {
    root.render(<StrictMode><Preview /></StrictMode>)
  })
} else {
  root.render(<StrictMode><App /></StrictMode>)
}
