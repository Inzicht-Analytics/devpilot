import React from 'react';
import { createRoot } from 'react-dom/client';
import { NeonConnection } from './NeonConnection';
import './style.css';

function App() {
  return (
    <main>
      <header>
        <small>SUPERVISED DEVELOPMENT</small>
        <h1>DevPilot</h1>
        <p>Autonomous development with human approval for consequential actions.</p>
      </header>
      <section className="notice">
        <strong>Foundation mode</strong>
        <p>Execution and GitHub writes are disabled.</p>
      </section>
      <NeonConnection />
      <footer>CodeRabbit review required · No automatic merge or production deployment</footer>
    </main>
  );
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><App /></React.StrictMode>);
