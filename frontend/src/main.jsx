import React, { useCallback, useEffect, useState } from 'react';
import { ClerkProvider, SignIn as ClerkSignIn, SignUp as ClerkSignUp, UserProfile, useAuth, useClerk, useUser } from '@clerk/react';
import { createRoot } from 'react-dom/client';
import { EvidencePanel, Measures, Trend } from './panels.jsx';
import { downloadMeasures, monthLabel, readApi, currentResponse } from './evidence.js';
import { AccountMenu, AccountPage, readAccount, SignIn, TrustPicker } from './workspace.jsx';
import { Brand, Landing } from './landing.jsx';
import { MemoWorkspace } from './memo.jsx';
import { AmeriCreditShare } from './americredit-share.jsx';
import { LoanTape } from './loan-tape.jsx';
import { AskData } from './ask.jsx';
import { readClaimReport, storeClaimReport } from './ask-suggestions.js';
import { FilingUpdates, useFilingUpdates } from './filing-updates.jsx';
import { MonthReview, SnapshotDetails } from './month-review.jsx';
import './styles.css';

function useApi(path, getToken, revision) {
  const [request, setRequest] = useState(null);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    readApi(path, controller.signal, getToken).then(
      (data) => {
        if (!controller.signal.aborted) setRequest({ path, revision, data });
      },
      (error) => {
        if (!controller.signal.aborted) setRequest({ path, revision, error });
      },
    );
    return () => controller.abort();
  }, [path, getToken, revision]);
  return currentResponse(request, path, revision);
}

function DemoApp() {
  const [account, setAccount] = useState(readAccount);
  const [route, setRoute] = useState(() => window.location.hash);
  useEffect(() => {
    const onRoute = () => setRoute(window.location.hash);
    window.addEventListener('hashchange', onRoute);
    return () => window.removeEventListener('hashchange', onRoute);
  }, []);
  useEffect(() => {
    if (route === '#sign-in' || route === '#workspace' || !route) window.scrollTo(0, 0);
  }, [route]);
  const [theme, setTheme] = useTheme();

  if (route === '#sign-in' || route === '#workspace') {
    if (!account) return <SignIn onSignIn={(nextAccount) => {
      setAccount(nextAccount);
      window.location.hash = 'workspace';
    }} />;
  } else {
    return <Landing />;
  }
  return <Workspace account={account} theme={theme} setTheme={setTheme} signOut={() => {
    sessionStorage.removeItem('rtl.demo.account');
    setAccount(null);
    window.location.hash = 'home';
  }} />;
}

function Workspace({ account, theme, setTheme, signOut, getToken }) {
  const [page, setPage] = useState(() => ['memo', 'ask'].includes(sessionStorage.getItem('rtl.workspace.page')) ? sessionStorage.getItem('rtl.workspace.page') : 'dashboard');
  useEffect(() => { sessionStorage.setItem('rtl.workspace.page', page); }, [page]);
  const [memoTarget, setMemoTarget] = useState(null);
  // The last Claim check feeds Ask the Data's suggested questions; "Ask about this" opens Ask with a
  // question filled in, never run (#80). The request is cleared when Ask is left.
  const [claimReport, setClaimReport] = useState(readClaimReport);
  const [askRequest, setAskRequest] = useState(null);
  useEffect(() => { if (page !== 'ask') setAskRequest(null); }, [page]);
  const rememberClaimReport = useCallback((report) => setClaimReport(storeClaimReport(report)), []);
  const askAbout = useCallback((question) => { setAskRequest({ question }); setPage('ask'); }, []);
  const [trustId, setTrustId] = useState('');
  const [period, setPeriod] = useState('');
  const [selection, setSelection] = useState(null);
  const { data: filings, revision: filingRevision } = useFilingUpdates(getToken);
  const trustRequest = useApi('/trusts', getToken, filingRevision);
  const trusts = trustRequest?.data ?? [];
  const trust = trusts.find((item) => item.trust_id === trustId) ?? trusts[0];
  const selectedPeriod = trust?.periods.includes(period) ? period : trust?.periods.at(-1);
  const measuresRequest = useApi(trust && '/trusts/' + encodeURIComponent(trust.trust_id) + '/measures', getToken, filingRevision);
  const payload = measuresRequest?.data;
  const monthlyRows = payload?.measures.filter((row) => row.period === selectedPeriod) ?? [];
  const evidenceRequest = useApi(selection && '/evidence/' + encodeURIComponent(selection.id), getToken, filingRevision);
  const closeEvidence = useCallback(() => {
    selection?.trigger?.focus();
    setSelection(null);
  }, [selection]);

  function openEvidence(id, trigger) {
    setSelection((current) => ({ id, trigger: current?.trigger ?? trigger }));
  }

  return (
    <div className="workspace">
      <header className="workspace-bar">
        <a className="workspace-brand" href={getToken ? "/" : "#home"} aria-label="Read the Loans home"><Brand /></a>
        <nav aria-label="Workspace">
          <button type="button" aria-current={page === 'dashboard' ? 'page' : undefined} onClick={() => setPage('dashboard')}>Trust dashboard</button>
          <button type="button" aria-current={page === 'memo' ? 'page' : undefined} onClick={() => setPage('memo')}>Credit memo</button>
          <button type="button" aria-current={page === 'ask' ? 'page' : undefined} onClick={() => setPage('ask')}>Ask the Data</button>
        </nav>
        <div className="workspace-account-tools">
          {getToken && <MemoNotifications account={account} getToken={getToken}
            filings={filings} onOpenFiling={(item) => {
              setTrustId(item.trust_id);
              setPeriod(item.period ?? '');
              setSelection(null);
              setPage('dashboard');
            }}
            onOpen={(item) => { setMemoTarget(item); setPage('memo'); }} />}
          <AccountMenu account={account} onNavigate={setPage} signOut={signOut} />
        </div>

      </header>
      <main className="workspace-content">
        {page === 'ask' ? <AskData freshness={payload?.freshness} getToken={getToken} openEvidence={openEvidence} trust={trust} period={selectedPeriod}
          claimReport={claimReport} askRequest={askRequest} /> :
        page === 'memo' ? <MemoPage account={account} measures={payload?.measures} openEvidence={openEvidence} trust={trust} period={selectedPeriod}
          onClaimReport={rememberClaimReport} onAsk={askAbout}
          target={memoTarget} getToken={getToken} /> :
        page === 'profile' && getToken ? <UserProfile routing="hash" /> :
        page !== 'dashboard' ? <AccountPage page={page} account={account} theme={theme}
          onTheme={setTheme} onBack={() => setPage('dashboard')} /> : <>
        <header className="page-header">
          <div><p className="eyebrow">Portfolio surveillance</p><h1>Trust dashboard</h1>
            <p>Review monthly performance and trace each figure back to its filing.</p></div>
          {payload && <div className="dashboard-data-status">
            <span className={'freshness ' + payload.freshness.status}>
              {{ snapshot: 'Saved notebook snapshot', stale: 'Stale data', fresh: 'Current data' }[payload.freshness.status]}
            </span>
            <SnapshotDetails payload={payload} />
          </div>}
        </header>
        {trustRequest?.error && <p role="alert">{trustRequest.error.message} Start the local API and reload.</p>}
        {!trustRequest && <p role="status">Loading trusts…</p>}
        {trustRequest?.data && !trust && <p>No trusts are available.</p>}
        {trust && <section className="filters" aria-label="Dashboard filters">
          <TrustPicker trusts={trusts} trust={trust} onSelect={(id) => {
            setTrustId(id);
            setPeriod('');
            setSelection(null);
          }} />
          <label>Reporting month<select value={selectedPeriod ?? ''} disabled={!trust.periods.length} onChange={(event) => {
            setPeriod(event.target.value);
            setSelection(null);
          }}>{trust.periods.map((item) => <option key={item} value={item}>{monthLabel(item)}</option>)}</select></label>
          <button type="button" className="secondary" disabled={!monthlyRows.length}
            onClick={() => downloadMeasures(trust.trust_id, selectedPeriod, monthlyRows)}>Download CSV</button>
          {payload && <div className="snapshot">Latest available period<strong>{monthLabel(payload.freshness.latest_period)}</strong></div>}
        </section>}
        {trust && !measuresRequest && <p role="status">Loading measures…</p>}
        {measuresRequest?.error && <p role="alert">{measuresRequest.error.message}</p>}
        {payload && <>
          {selectedPeriod && <MonthReview period={selectedPeriod} rows={payload.measures} openEvidence={openEvidence} />}
          <Trend key={trust.trust_id} periods={trust.periods} rows={payload.measures} selected={selectedPeriod} openEvidence={openEvidence} />
          <Measures rows={monthlyRows} openEvidence={openEvidence} />
          {selectedPeriod && trust.name.startsWith("AmeriCredit") && <AmeriCreditShare
            key={trust.trust_id + ":" + selectedPeriod} cik={trust.trust_id} period={selectedPeriod} getToken={getToken} />}
          {selectedPeriod && <LoanTape key={trust.trust_id + ":" + selectedPeriod}
            cik={trust.trust_id} period={selectedPeriod} getToken={getToken} />}
        </>}
        </>}
      </main>
      {selection && <EvidencePanel key={filingRevision} request={evidenceRequest} close={closeEvidence} getToken={getToken} />}
    </div>
  );
}

function MemoNotifications({ account, getToken, onOpen, filings, onOpenFiling }) {
  const [items, setItems] = useState([]);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    const refresh = () => readApi('/memo/notifications', undefined, getToken)
      .then(rows => { if (active) { setItems(rows); setError(''); } })
      .catch(failure => { if (active) setError(failure.message); });
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => { active = false; clearInterval(timer); };
  }, [getToken]);
  useEffect(() => {
    if (account.roleId === 'reviewer') {
      readApi('/memo/reviewers', undefined, getToken, { name: account.name })
        .catch(failure => setError(failure.message));
    }
  }, [account.roleId, account.name, getToken]);
  const unread = items.filter(item => !item.seen).length;
  return <details className="memo-notifications">
    <summary aria-label={`Inbox, ${unread} unread memos${filings?.events.length ? ", EDGAR updates available" : ""}`}>
      {filings?.events.length ? "Inbox · EDGAR" : "Inbox"} {unread > 0 && <span className="memo-unread" aria-hidden="true">{unread}</span>}
    </summary>
    <div className="card memo-inbox"><strong>Notifications</strong>
      {error && <p role="alert">{error}</p>}
      {!items.length && !filings?.enabled && !error && <p>No notifications yet.</p>}
      {filings?.enabled && <FilingUpdates data={filings} getToken={getToken}
        canCheck={account.roleId === 'analyst'} onOpen={onOpenFiling} />}
      {items.map(item => <button key={item.id} type="button" className="secondary" onClick={async (event) => {
        try {
          await readApi(`/memo/notifications/${item.id}/read`, undefined, getToken, {});
          setItems(current => current.map(row => row.id === item.id ? { ...row, seen: true } : row));
        } catch (failure) { setError(failure.message); }
        event.target.closest('details')?.removeAttribute('open');
        onOpen(item);
      }}>{item.seen ? '' : 'Unread · '}{item.message} · Revision {item.revision}</button>)}
    </div>
  </details>;
}

function MemoPage({ account, measures, openEvidence, getToken, target, trust, period, onClaimReport, onAsk }) {
  const [selected, select] = useState(target?.memo_id || '');
  const [memos, setMemos] = useState([]);
  const [error, setError] = useState('');
  const [creating, setCreating] = useState(false);
  const request = useApi(getToken && selected ? (selected === 'legacy' ? '/memo' : '/memo/items/' + selected) : null, getToken);
  const legacy = useApi(getToken ? '/memo' : null, getToken);
  const directory = useApi(getToken ? '/memo/reviewers' : null, getToken);
  useEffect(() => { if (target) select(target.memo_id); }, [target]);
  useEffect(() => {
    if (!getToken) return;
    const controller = new AbortController();
    readApi('/memo/items', controller.signal, getToken).then(setMemos)
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [getToken, selected]);
  if (!getToken) return <MemoWorkspace account={account} measures={measures} openEvidence={openEvidence} trust={trust} period={period}
    onClaimReport={onClaimReport} onAsk={onAsk} />;
  return <>
    <div className="memo-actions memo-selector">
      <label>Memo <select value={selected} onChange={event => select(event.target.value)}>
        <option value="">Select a memo</option>
        {legacy?.data?.title && <option value="legacy">{legacy.data.title} (existing memo)</option>}
        {memos.map(item => <option key={item.id} value={item.id}>{item.title || 'Untitled memo'}</option>)}
      </select></label>
      {account.roleId === 'analyst' && <button type="button" className="secondary" disabled={creating} onClick={async () => {
        setCreating(true);
        setError('');
        try {
          const memo = await readApi('/memo/items', undefined, getToken, {});
          select(memo.id);
        } catch (failure) { setError(failure.message); }
        finally { setCreating(false); }
      }}>New memo</button>}
    </div>
    {(error || request?.error || directory?.error) && <p role="alert">{error || request?.error?.message || directory?.error?.message}</p>}
    {selected && !request && <p role="status">Loading credit memo…</p>}
    {request?.data && <MemoWorkspace key={selected} account={selected === 'legacy' ? { ...account, roleId: 'viewer' } : account} measures={measures}
      openEvidence={openEvidence} initialMemo={request.data} getToken={getToken} reviewers={directory?.data ?? []} trust={trust} period={period}
      onClaimReport={onClaimReport} onAsk={onAsk}
      requestedRevision={target?.memo_id === selected ? target.revision : undefined}
      onUpdate={memo => setMemos(items => items.map(item => item.id === memo.id ? memo : item))} />}
  </>;
}

function useTheme() {
  const [theme, setTheme] = useState(() => localStorage.getItem('rtl.theme') === 'dark' ? 'dark' : 'light');
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem('rtl.theme', theme);
  }, [theme]);
  return [theme, setTheme];
}

const roleLabels = { analyst: 'Credit analyst', reviewer: 'Memo reviewer', viewer: 'Read-only stakeholder' };
const clerkAuthAppearance = {
  elements: {
    rootBox: 'clerk-auth-width',
    cardBox: 'clerk-auth-width',
    formFieldInput: 'clerk-auth-width',
  },
};
const publishableKey = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY?.trim();

function HostedApp() {
  const { isLoaded, isSignedIn, getToken } = useAuth();
  const { user } = useUser();
  const { signOut } = useClerk();
  const [theme, setTheme] = useTheme();
  const path = window.location.pathname;
  const session = useApi(path === '/workspace' && isSignedIn ? '/session' : null, getToken);

  if (!['/sign-in', '/sign-up', '/workspace'].includes(path)) {
    return <Landing signInUrl={isSignedIn ? '/workspace' : '/sign-in'} />;
  }
  if (!isLoaded) return <main className="workspace-content" role="status">Loading session…</main>;
  if (path === '/sign-in' || path === '/sign-up') {
    return <main className="sign-in hosted-sign-in"><div className="clerk-auth-shell"><p><a href="/">← Back to Read the Loans</a></p>
      {isSignedIn ? <a className="primary link-button" href="/workspace">Open the workspace</a>
        : path === '/sign-up'
          ? <ClerkSignUp appearance={clerkAuthAppearance} signInUrl="/sign-in" forceRedirectUrl="/workspace" />
          : <ClerkSignIn appearance={clerkAuthAppearance} signUpUrl="/sign-up" forceRedirectUrl="/workspace" signUpForceRedirectUrl="/workspace" />}
    </div></main>;
  }
  if (!isSignedIn) return <main className="workspace-content"><a href="/sign-in">Sign in to open the workspace</a></main>;
  if (session?.error) return <main className="workspace-content">
    <p role="alert">Unable to verify workspace access. {session.error.message}</p>
    <button className="secondary" onClick={() => signOut({ redirectUrl: '/' })}>Sign out</button>
  </main>;
  if (!session?.data) return <main className="workspace-content" role="status">Verifying workspace access…</main>;
  const role = session.data.role;
  return <Workspace account={{ name: user?.fullName || user?.firstName || 'Account', role: roleLabels[role], roleId: role, userId: user?.id }}
    getToken={getToken} theme={theme} setTheme={setTheme} signOut={() => signOut({ redirectUrl: '/' })} />;
}

function App() {
  if (publishableKey) {
    return <ClerkProvider publishableKey={publishableKey} signInUrl="/sign-in" signUpUrl="/sign-up"
      signInFallbackRedirectUrl="/workspace" signUpFallbackRedirectUrl="/workspace">
      <HostedApp />
    </ClerkProvider>;
  }
  if (import.meta.env.DEV && ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname)) return <DemoApp />;
  if (window.location.pathname === '/') return <Landing signInUrl="/sign-in" />;
  return <main className="workspace-content"><p role="alert">Sign-in is unavailable. Clerk needs to be configured.</p><a href="/">Back to Read the Loans</a></main>;
}

createRoot(document.getElementById('root')).render(<App />);
