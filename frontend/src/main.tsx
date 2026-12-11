import React from 'react'
import { createRoot } from 'react-dom/client'
import 'reactflow/dist/style.css'
import './style.css'
import App from './App'
import WikiWorkspace from './components/WikiWorkspace'
import IsolationDemo from './components/IsolationDemo'

const view = new URLSearchParams(window.location.search).get('view')
createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    {view === 'trajectory' ? <App /> : view === 'wiki' || view === 'demo' ? <WikiWorkspace /> : <IsolationDemo />}
  </React.StrictMode>
)
