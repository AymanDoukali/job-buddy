import React from 'react';
import ReactDOM from 'react-dom/client';
import { App } from './App';
import '../../src/ui/theme.css';
import './style.css';
import { initTheme } from '../../src/ui/theme';

initTheme();
ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
