import React, { useEffect, useRef, useState } from 'react';
import { formatValue } from './evidence.js';
import { chapters, direction, evidenceRun, example, scale } from './story-data.js';
import './story.css';

const reducedQuery = '(prefers-reduced-motion: reduce)';

function useReducedMotion() {
  const [reduced, setReduced] = useState(() => window.matchMedia?.(reducedQuery).matches ?? false);
  useEffect(() => {
    const query = window.matchMedia?.(reducedQuery);
    if (!query) return undefined;
    const update = () => setReduced(query.matches);
    query.addEventListener?.('change', update);
    return () => query.removeEventListener?.('change', update);
  }, []);
  return reduced;
}

// Counts from one number to another after a delay. With reduced motion it shows the final number at once.
function useCountUp(from, to, { delay = 0, duration = 1200, instant = false } = {}) {
  const [value, setValue] = useState(instant ? to : from);
  useEffect(() => {
    if (instant) {
      setValue(to);
      return undefined;
    }
    setValue(from);
    let frame = 0;
    const timer = setTimeout(() => {
      const start = performance.now();
      const tick = (now) => {
        const t = Math.min(1, (now - start) / duration);
        setValue(from + (to - from) * (1 - (1 - t) ** 3));
        if (t < 1) frame = requestAnimationFrame(tick);
      };
      frame = requestAnimationFrame(tick);
    }, delay);
    return () => {
      clearTimeout(timer);
      cancelAnimationFrame(frame);
    };
  }, [from, to, delay, duration, instant]);
  return value;
}

function Arrowhead({ id }) {
  return <marker id={id} viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
    <path d="M2 1L8 5L2 9" fill="none" stroke="#8aa0b8" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
  </marker>;
}

function MemoScene() {
  return <div className="scene scene-memo">
    <div className="memo-paper">
      <div className="memo-head"><span>Credit memo · draft</span><span>July 2022</span></div>
      <p className="memo-trust">{example.trust}</p>
      <span className="memo-line" /><span className="memo-line short" />
      <p className="memo-sentence">
        <span className="typed"><mark>Delinquency</mark> increased in July 2022.</span>
        <span className="caret" aria-hidden="true" />
      </p>
      <span className="memo-line" /><span className="memo-line shorter" />
    </div>
    <p className="memo-note">Sounds simple…</p>
  </div>;
}

const meanings = [['Late loan count', 'how many loans'], ['Late balance', 'how much they owe'], ['Late share', 'of the whole pool']];

function DoubtScene() {
  return <div className="scene scene-doubt">
    <p className="doubt-word"><mark>Delinquency</mark><span className="qmark" aria-hidden="true">?</span></p>
    <svg className="links" viewBox="0 0 300 64" aria-hidden="true">
      <defs><Arrowhead id="rtl-arrow-doubt" /></defs>
      <path className="link" pathLength="1" d="M150 4 C150 34 50 28 50 58" markerEnd="url(#rtl-arrow-doubt)" />
      <path className="link" pathLength="1" d="M150 4 L150 58" markerEnd="url(#rtl-arrow-doubt)" />
      <path className="link" pathLength="1" d="M150 4 C150 34 250 28 250 58" markerEnd="url(#rtl-arrow-doubt)" />
    </svg>
    <ul className="bubbles">
      {meanings.map(([title, note], i) => <li key={title} style={{ '--i': i }}><b>{title}</b><small>{note}</small></li>)}
    </ul>
  </div>;
}

function FilingsScene({ instant }) {
  const trusts = useCountUp(0, scale.trusts, { delay: 1500, duration: 900, instant });
  const gigabytes = useCountUp(0, scale.xmlGigabytes, { delay: 1650, duration: 1300, instant });
  const records = useCountUp(0, scale.loanMonthRecordsMillions, { delay: 1800, duration: 1500, instant });
  return <div className="scene scene-filings">
    <div className="edgar"><span className="edgar-dot" aria-hidden="true" />SEC EDGAR<small>new filings every month</small></div>
    <svg className="links" viewBox="0 0 300 44" aria-hidden="true">
      <defs><Arrowhead id="rtl-arrow-filings" /></defs>
      <path className="link" pathLength="1" d="M150 2 C150 24 76 18 76 40" markerEnd="url(#rtl-arrow-filings)" />
      <path className="link" pathLength="1" d="M150 2 C150 24 224 18 224 40" markerEnd="url(#rtl-arrow-filings)" />
    </svg>
    <div className="docs">
      <article className="doc" style={{ '--i': 0, '--r': '-6deg' }}>
        <span className="doc-type">Servicer report</span><b>Totals for the month</b><small>late loans, balances, pool size</small>
        <span className="doc-lines" aria-hidden="true"><i /><i /><i /></span>
      </article>
      <article className="doc doc-xml" style={{ '--i': 1, '--r': '6deg' }}>
        <span className="doc-type">Loan file · XML</span><b>Every single loan</b><small>about {scale.loanFileMegabytes} MB a month</small>
        <span className="doc-lines" aria-hidden="true"><i /><i /><i /></span>
      </article>
    </div>
    <div className="stats">
      <div className="stat" style={{ '--i': 0 }}><strong>{Math.round(trusts)}</strong><small>trusts</small></div>
      <div className="stat" style={{ '--i': 1 }}><strong>{gigabytes.toFixed(1)} GB</strong><small>of XML</small></div>
      <div className="stat" style={{ '--i': 2 }}><strong>{records.toFixed(1)}M</strong><small>loan-month records</small></div>
    </div>
  </div>;
}

const stations = [['Download', 'new filings'], ['Convert', 'XML to Parquet'], ['Check', 'against the report'], ['Publish', 'to S3']];

function PipelineScene({ instant }) {
  const passed = useCountUp(0, evidenceRun.passed, { delay: 700, duration: 1600, instant });
  const share = (100 * evidenceRun.passed / evidenceRun.months).toFixed(2) + '%';
  return <div className="scene scene-pipeline">
    <div className="stations">
      {stations.map(([name, note], i) => <span className="station" key={name} style={{ '--i': i }}>{name}<small>{note}</small></span>)}
    </div>
    <div className="track" aria-hidden="true">
      {[0, 1, 2, 3].map((i) => <span className="chip" key={i} style={{ '--i': i }}><span>XML</span><span className="parquet">Parquet</span></span>)}
    </div>
    <div className="tally">
      <div className="tally-top"><span><strong>{Math.round(passed)}</strong> of {evidenceRun.months} months</span><span>match the servicer report</span></div>
      <div className="tally-bar"><span style={{ width: share }} /></div>
      <p className="tally-note">The other {evidenceRun.months - evidenceRun.passed} are flagged with a reason, never hidden.</p>
    </div>
    <div className="tags">
      {['EC2', 'Docker', 'S3', 'Athena', 'Daily timer'].map((tag, i) => <span key={tag} style={{ '--i': i }}>{tag}</span>)}
    </div>
  </div>;
}

// A mouse pointer that moves in, clicks and fades. It is hidden when motion is reduced.
function Pointer({ className }) {
  return <svg className={'pointer ' + className} viewBox="0 0 24 24" aria-hidden="true">
    <path d="M5 3l14 8-6.4 1.7L9.6 19z" fill="#182438" stroke="#fff" strokeWidth="1.6" strokeLinejoin="round" />
  </svg>;
}

// One row per measure. The July value counts up from the June value after the row slides in.
function MeasureRow({ measure, index, instant, clicked }) {
  const after = useCountUp(measure.before, measure.after, { delay: 1300 + index * 350, duration: 1000, instant });
  const move = direction(measure);
  return <li className={'measure' + (clicked ? ' clicked' : '')} style={{ '--i': index }}>
    <b>{measure.label}</b>
    <span className="line-tag">SEC line {measure.line}</span>
    <span className="measure-values">{formatValue(measure.before, measure.unit)} → <span className="tap-target">{formatValue(after, measure.unit)}{clicked && <Pointer className="tap-1" />}</span></span>
    <span className={'move ' + move} role="img" aria-label={move === 'up' ? 'went up' : 'went down'}>{move === 'up' ? '▲' : '▼'}</span>
  </li>;
}

// The same three moves as the dashboard: click a figure, click one of its inputs, read the filing line.
function CheckScene({ instant }) {
  const share = example.measures.find((measure) => measure.id === 'share');
  const balance = example.measures.find((measure) => measure.id === 'balance');
  return <div className="scene scene-check">
    <div className="evidence-card">
      <header className="evidence-head"><span>CarMax 2019-1 · June → July 2022</span><span className="match">✓ Matches the servicer report</span></header>
      <ul className="measures">
        {example.measures.map((measure, i) => <MeasureRow key={measure.id} measure={measure} index={i} instant={instant} clicked={measure === share} />)}
      </ul>
      <div className="formula">
        <span className="formula-title">{share.label} · July 2022</span>
        <div className="formula-row">
          <span className="input picked">
            <span className="input-figure tap-target">{formatValue(balance.after, 'USD')}<Pointer className="tap-2" /></span>
            <small>Late loan balance</small>
            <a href={example.loanUrl} target="_blank" rel="noreferrer">Loan-level XML ↗</a>
          </span>
          <span className="operator" aria-label="divided by">÷</span>
          <span className="input">
            <span className="input-figure">{formatValue(example.poolBalance.value, 'USD')}</span>
            <small>Ending pool balance · line {example.poolBalance.line}</small>
          </span>
          <span className="operator">× 100</span>
        </div>
      </div>
    </div>
    <div className="filing">
      <div className="filing-head"><span>SEC servicer report · Ex. 99.1</span><a href={example.reportUrl} target="_blank" rel="noreferrer">Open on SEC ↗</a></div>
      <div className="filing-body">
        <div className="filing-scroll">
          {['74a', '74b', '74c', '74d'].map((line) => <p className="filing-line blank" key={line}><b>{line}</b><i aria-hidden="true" /></p>)}
          {example.filingLines.map((row) => <p className="filing-line" key={row.line}>
            <b>{row.line}</b>
            <span>{row.text}</span>
            <span className="cells">{row.cells.map((cell, i) => i === row.marked ? <mark key={cell}>{cell}</mark> : <span key={cell}>{cell}</span>)}</span>
          </p>)}
        </div>
      </div>
    </div>
  </div>;
}

const confettiColors = ['#38846a', '#d78e2d', '#204e77', '#f2c94c', '#e2725b'];
const confetti = Array.from({ length: 16 }, (_, i) => {
  const angle = (-160 + (140 * i) / 15) * (Math.PI / 180);
  const reach = 70 + (i % 4) * 22;
  return {
    '--x': Math.round(Math.cos(angle) * reach) + 'px',
    '--y': Math.round(Math.sin(angle) * reach) + 'px',
    '--rot': (i * 67) % 360 + 'deg',
    '--c': confettiColors[i % confettiColors.length],
  };
});

// The labels match the Credit memo screen: "Filing evidence", "Awaiting review", "Approved", "Export to Word".
function ReviewScene() {
  return <div className="scene scene-review">
    <div className="memo-paper review-paper">
      <div className="memo-head"><span>Credit memo · revised</span><span>July 2022</span></div>
      <p className="old-sentence"><s>{example.sentence}</s></p>
      <p className="new-sentence">{example.revised}</p>
      <p className="attached-label">Filing evidence</p>
      <div className="attached">
        {example.measures.map((measure, i) => <span key={measure.id} style={{ '--i': i }}>{measure.label} · {formatValue(measure.after, measure.unit)}</span>)}
      </div>
    </div>
    <ol className="review-flow">
      <li style={{ '--i': 0 }}>Awaiting review</li>
      <li className="approved" style={{ '--i': 1 }}>✓ Approved</li>
      <li className="word" style={{ '--i': 2 }}>⤓ Export to Word</li>
    </ol>
    <div className="confetti" aria-hidden="true">{confetti.map((style, i) => <i key={i} style={style} />)}</div>
  </div>;
}

const scenes = { memo: MemoScene, doubt: DoubtScene, filings: FilingsScene, pipeline: PipelineScene, check: CheckScene, review: ReviewScene };

// The workspace opens on the page saved under this key (see Workspace in main.jsx).
function openAskTheData() {
  try {
    sessionStorage.setItem('rtl.workspace.page', 'ask');
  } catch {
    // Storage can be blocked; the link still opens the workspace.
  }
}

export function Story({ signInUrl = '#sign-in' }) {
  const reduced = useReducedMotion();
  const sectionRef = useRef(null);
  const [step, setStep] = useState(0);
  const [run, setRun] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [inView, setInView] = useState(false);

  useEffect(() => {
    const node = sectionRef.current;
    if (!node || typeof IntersectionObserver === 'undefined') {
      setInView(true);
      return undefined;
    }
    const observer = new IntersectionObserver(([entry]) => {
      setInView(entry.isIntersecting);
      // Replay the current step from its start whenever the story scrolls back into view.
      if (entry.isIntersecting) setRun((n) => n + 1);
    }, { threshold: 0.3 });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const chapter = chapters[step];
  const running = playing && inView && !reduced;

  useEffect(() => {
    if (!running) return undefined;
    const timer = setTimeout(() => setStep((current) => (current + 1) % chapters.length), chapter.duration);
    return () => clearTimeout(timer);
  }, [running, step, run, chapter.duration]);

  function show(next) {
    setStep((next + chapters.length) % chapters.length);
    setRun((n) => n + 1);
  }

  function togglePlaying() {
    if (!playing) setRun((n) => n + 1);
    setPlaying(!playing);
  }

  const Scene = scenes[chapter.id];
  return <section className="story" id="story" ref={sectionRef} aria-labelledby="story-title">
    <div className="story-head">
      <div>
        <p className="eyebrow">The story</p>
        <h2 id="story-title">One memo sentence, checked against 29.7 million loan records</h2>
      </div>
      <p>Follow a real claim from a credit memo to the SEC filings and back, in six steps.</p>
    </div>

    <ol className="story-rail">
      {chapters.map((item, i) => {
        const state = [i < step && 'done', i === step && 'active', i === step - 1 && 'feeding'].filter(Boolean).join(' ');
        return <li key={item.id} className={state}>
          <button type="button" onClick={() => show(i)} aria-current={i === step ? 'step' : undefined} aria-label={`Step ${i + 1}: ${item.title}`}>
            <span className="rail-num" aria-hidden="true">{i < step ? '✓' : i + 1}</span>
            <span className="rail-label" aria-hidden="true">{item.kicker}</span>
          </button>
          {i < chapters.length - 1 && <span className="rail-link" aria-hidden="true">
            <i className="packet" key={i === step - 1 ? `${step}-${run}` : 'idle'} />
          </span>}
        </li>;
      })}
    </ol>

    <div className="story-stage">
      <div className="stage-copy" key={`copy-${step}`}>
        <p className="stage-kicker">{String(step + 1).padStart(2, '0')} / {String(chapters.length).padStart(2, '0')} · {chapter.kicker}</p>
        <h3>{chapter.title}</h3>
        <p>{chapter.caption}</p>
        {chapter.id === 'review' && <div className="story-ask">
          <span className="ask-icon" aria-hidden="true">?</span>
          <div>
            <h4>Still have doubts?</h4>
            <p>Ask the Data answers plain-English questions about a trust, a month, or why a figure was held. Each answer lists its filing evidence. Sign-in needed.</p>
          </div>
          <a className="link-button primary" href={signInUrl} onClick={openAskTheData}>Ask our agent →</a>
        </div>}
        <div className="stage-controls">
          {!reduced && <button type="button" className="round play" onClick={togglePlaying} aria-label={playing ? 'Pause the story' : 'Play the story'}>{playing ? '❚❚' : '▶'}</button>}
          <a className="stage-cta" href={signInUrl}>Try it in the workspace</a>
        </div>
      </div>
      <div className="stage-scene" key={`scene-${step}-${run}`}><Scene instant={reduced} /></div>
    </div>
  </section>;
}
