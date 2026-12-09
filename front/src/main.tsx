import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import { aplicarTema, temaGuardado } from './components/Tema';
import './styles.css';

aplicarTema(temaGuardado());     // antes de pintar, para que no parpadee el tema claro

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
