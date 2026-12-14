import React, { useState } from 'react';

export function Brand() {
  return <span className="brand"><span className="brand-mark" aria-hidden="true">▤</span>Read the Loans</span>;
}

const example = {
  reportedBalance: '234,449,903.54',
  loanBalance: '234,466,608.75',
  lateBalance: '14,018,770.88',
  share: '5.9794%',
  reportUrl: 'https://www.sec.gov/Archives/edgar/data/1762278/000176227822000043/a2019-1ex991081522.htm',
};

export function Landing({ signInUrl = '#sign-in' }) {
  const [showEvidence, setShowEvidence] = useState(false);
  return <div className="landing">
    <header className="public-nav">
      <a href="#home" aria-label="Read the Loans home"><Brand /></a>
      <nav aria-label="Product"><a href="#workflow">How it works</a><a className="link-button secondary" href={signInUrl}>Sign in</a></nav>
    </header>
    <main className="public-main" id="home">
      <section className="hero">
        <div>
          <p className="eyebrow">Auto-loan ABS research</p>
          <h1>Trace the numbers in your credit memo.</h1>
          <p className="hero-copy">Review monthly auto-loan trust performance and follow a figure back to its calculation and SEC filing. Give the next reviewer the same evidence you used.</p>
          <div className="hero-actions"><a href={signInUrl} className="link-button primary">Open the workspace</a><a href="#example" className="text-link">Explore an example ↓</a></div>
        </div>
        <div className="landing-example" id="example">
          <header><span>CarMax Auto Owner Trust 2019-1</span><small>July 2022 · Saved filing example</small></header>
          <div className="example-rate">
            <p className="eyebrow">Late balance share</p>
            <button type="button" className="figure" aria-expanded={showEvidence} aria-controls="example-evidence"
              onClick={() => setShowEvidence(!showEvidence)}>{example.share} <span aria-hidden="true">↗</span></button>
            <p className="muted">Select the figure to inspect the evidence.</p>
          </div>
          <div className="example-evidence" id="example-evidence" hidden={!showEvidence}>
            <dl>
              <div><dt>Late loan balance</dt><dd>${example.lateBalance}</dd></div>
              <div><dt>Pool balance used in the filing</dt><dd>${example.reportedBalance}</dd></div>
              <div><dt>Pool balance from the loan file</dt><dd>${example.loanBalance}</dd></div>
            </dl>
            <p>The share reconciles on the reported basis. The two pool balances differ.</p>
            <a href={example.reportUrl} target="_blank" rel="noreferrer">Open the SEC servicer report · lines 5 and 74f ↗</a>
          </div>
        </div>
      </section>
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
