import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './design-system/index.css';
import './styles/homepage.css';
import './styles/upload.css';
import './styles/review.css';
import './styles/queue.css';
import './styles/premium-dark.css';
import './styles/responsive.css';
import App from './App';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>
);
