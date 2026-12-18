import React from 'react';
import { Story } from './story.jsx';
import { evidenceRun, scale } from './story-data.js';

export function Brand() {
  return <span className="brand"><span className="brand-mark" aria-hidden="true">▤</span>Read the Loans</span>;
}

// The three workspace screens, named as they appear in the workspace menu.
const screens = [
  { icon: '▦', name: 'Trust dashboard', text: 'Monthly late-loan figures for each trust. Click a figure to see its formula and open the SEC filing line it came from.' },
  { icon: '✎', name: 'Credit memo', text: 'Write the memo, attach filing evidence, and send it to a reviewer. After approval, export it to Word.' },
  { icon: '?', name: 'Ask the Data', text: 'Ask a question in plain English. The answer comes from the same checked data and lists its filing evidence.' },
];

export function Landing({ signInUrl = '#sign-in' }) {
  return <div className="landing">
    <header className="public-nav">
      <a href="#home" aria-label="Read the Loans home"><Brand /></a>
      <nav aria-label="Product"><a href="#story">The story</a><a href="#workflow">How it works</a><a className="link-button secondary" href={signInUrl}>Sign in</a></nav>
    </header>
    <main className="public-main" id="home">
      <section className="hero">
        <div>
          <p className="eyebrow">Auto-loan ABS research</p>
          <h1>Trace the numbers in your credit memo.</h1>
          <p className="hero-copy">Review monthly auto-loan trust performance and follow a figure back to its calculation and SEC filing. Give the next reviewer the same evidence you used.</p>
          <div className="hero-actions"><a href={signInUrl} className="link-button primary">Open the workspace</a><a href="#story" className="text-link">Watch the story ↓</a></div>
        </div>
        <div className="landing-example">
          <header><span>What's inside</span><small>Three screens, one set of checked SEC evidence</small></header>
          <ul className="inside-list">
            {screens.map((screen) => <li key={screen.name}>
              <span className="inside-icon" aria-hidden="true">{screen.icon}</span>
              <div><h3>{screen.name}</h3><p>{screen.text}</p></div>
            </li>)}
          </ul>
          <p className="inside-facts"><b>{scale.trusts}</b> trusts · <b>{evidenceRun.months}</b> months checked · <b>{evidenceRun.passed}</b> match the servicer report</p>
        </div>
      </section>
      <Story signInUrl={signInUrl} />
      <section className="problem" aria-labelledby="problem-title">
        <h2 id="problem-title">The same measure can depend on a different input.</h2>
        <p>A reviewer can see a late-payment percentage in a memo and still have to ask which pool balance the analyst used. Read the Loans puts the period, the calculation, and the filing alongside the figure so the team can check the claim.</p>
      </section>
      <section className="public-workflow" id="workflow" aria-labelledby="workflow-title">
        <h2 id="workflow-title">From filing to review</h2>
        <ol>
          <li><h3>Choose a trust and month</h3><p>See monthly measures and whether reported and calculated figures agree.</p></li>
          <li><h3>Open the evidence</h3><p>Inspect the formula, its inputs, and the links to SEC filings.</p></li>
          <li><h3>Carry the evidence into review</h3><p>Download the monthly figures with evidence IDs so the reviewer can trace them.</p></li>
        </ol>
        <a href={signInUrl} className="link-button primary">Sign in to the workspace</a>
      </section>
    </main>
  </div>;
}
