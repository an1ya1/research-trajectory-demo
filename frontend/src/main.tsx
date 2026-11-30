import React from 'react'
import { createRoot } from 'react-dom/client'
import 'reactflow/dist/style.css'
import './style.css'
import App from './App'
import WikiWorkspace from './components/WikiWorkspace'

createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    {new URLSearchParams(window.location.search).get('view') === 'trajectory'
      ? <App />
      : <WikiWorkspace />}
  </React.StrictMode>
)
