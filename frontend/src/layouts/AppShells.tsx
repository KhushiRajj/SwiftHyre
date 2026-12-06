import { useEffect, useRef, useState, type ReactNode } from 'react';
import type { RefObject } from 'react';
import { gsap } from 'gsap';
import BrandMark from '../components/BrandMark';

function readTheme() {
  try { return localStorage.getItem('swifthire-theme') === 'dark'; } catch { return false; }
}

export function ThemeToggle() {
  const [dark, setDark] = useState(readTheme);
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    try { localStorage.setItem('swifthire-theme', dark ? 'dark' : 'light'); } catch { /* Theme still works for this session. */ }
  }, [dark]);
  return (
    <button type="button" className="button button-secondary button-small theme-toggle" aria-label={`Switch to ${dark ? 'light' : 'dark'} mode`} aria-pressed={dark} onClick={() => setDark((value) => !value)}>
      <span aria-hidden="true">{dark ? '☼' : '◐'}</span><span>{dark ? 'Light' : 'Dark'} mode</span>
    </button>
  );
}

function usePortalEntrance(ref: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const container = ref.current;
    if (!container || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const targets = Array.from(container.children);
    const context = gsap.context(() => {
      gsap.fromTo(targets, { autoAlpha: 0, y: 8 }, {
        autoAlpha: 1, y: 0, duration: 0.36, stagger: 0.045, ease: 'power2.out', clearProps: 'transform,opacity,visibility',
      });
    }, container);
    return () => context.revert();
  }, [ref]);
}

async function signOut(redirectTo: string) {
  try {
    await fetch('/api/auth/logout', { method: 'POST', credentials: 'include' });
  } finally {
    window.location.assign(redirectTo);
  }
}

function getInitials(label: string) {
  const words = label.trim().split(/\s+/).filter(Boolean);
  if (words.length >= 2) {
    return `${words[0][0]}${words[1][0]}`.toUpperCase();
  }
  if (words.length === 1 && words[0].length >= 2) {
    return words[0].slice(0, 2).toUpperCase();
  }
  return 'SH';
}

type RecruiterShellProps = {
  children: ReactNode;
  active: 'overview' | 'jobs' | 'new-job';
  profileName?: string;
  profileSubtitle?: string;
};

export function RecruiterShell({ children, active, profileName, profileSubtitle }: RecruiterShellProps) {
  const contentRef = useRef<HTMLElement>(null);
  usePortalEntrance(contentRef);
  const companyDisplay = (profileName || '').trim() || 'Company workspace';
  const initials = getInitials(companyDisplay);

  return (
    <div className="workspace-shell">
      <aside className="workspace-sidebar">
        <a className="brand-lockup" href="/recruiter" aria-label="SwiftHyre Recruiter Portal">
          <span className="brand-mark"><BrandMark size={38} /></span>
          <span><strong>SwiftHyre</strong><small>Recruiter portal</small></span>
        </a>
        <div className="sidebar-label">WORKSPACE</div>
        <nav className="workspace-nav" aria-label="Recruiter navigation">
          <a className={active === 'overview' ? 'active' : ''} href="/recruiter"><span className="nav-glyph">O</span>Overview</a>
          <a className={active === 'jobs' ? 'active' : ''} href="/recruiter/jobs"><span className="nav-glyph">J</span>Jobs</a>
          <a className={active === 'new-job' ? 'active' : ''} href="/recruiter/jobs/new"><span className="nav-glyph">+</span>Create a job</a>
        </nav>
        <div className="sidebar-bottom">
          <div className="sidebar-user">
            <div className="sidebar-avatar">{initials}</div>
            <div><strong>{companyDisplay}</strong><small>{profileSubtitle || 'Hiring workspace'}</small></div>
          </div>
          <button type="button" className="portal-signout-btn" onClick={() => { void signOut('/recruiter/login'); }}>Log out</button>
        </div>
      </aside>
      <div className="workspace-main">
        <header className="workspace-topbar">
          <div className="topbar-crumb"><span>Recruiter portal</span><b>/</b><strong>{active === 'new-job' ? 'Create a job' : active === 'overview' ? 'Overview' : 'Jobs'}</strong></div>
          <div className="topbar-actions">
            <ThemeToggle />
            <a className="button button-primary button-small" href="/recruiter/jobs/new">+ <span>New job</span></a>
            <button type="button" className="button button-secondary button-small topbar-logout" onClick={() => { void signOut('/recruiter/login'); }}>Log out</button>
          </div>
        </header>
        <main className="workspace-content" ref={contentRef}>{children}</main>
      </div>
    </div>
  );
}

export function CandidateShell({ children }: { children: ReactNode }) {
  const contentRef = useRef<HTMLElement>(null);
  usePortalEntrance(contentRef);
  return (
    <div className="candidate-shell">
      <header className="candidate-topbar">
        <div className="brand-lockup brand-lockup-light">
          <span className="brand-mark"><BrandMark size={38} /></span>
          <span><strong>SwiftHyre</strong><small>Candidate portal</small></span>
        </div>
        <div className="candidate-topbar-actions">
          <ThemeToggle />
          <button type="button" className="button button-secondary button-small portal-signout" onClick={() => { void signOut('/applicants/login'); }}>Log out</button>
        </div>
      </header>
      <main className="candidate-content" ref={contentRef}>{children}</main>
      <footer className="candidate-footer">SwiftHyre - Candidate portal</footer>
    </div>
  );
}
