import { useSignal } from '@preact/signals';
import { useEffect } from 'preact/hooks';
import { notice } from '../state';
import { AboutScreen } from './AboutScreen';
import { LibraryScreen } from './LibraryScreen';
import { OfflineScreen } from './OfflineScreen';
import { TrekScreen } from './TrekScreen';

const TABS = [
  ['#/', 'Treks'],
  ['#/offline', 'Offline'],
  ['#/about', 'About'],
] as const;

function Screen({ hash }: { hash: string }) {
  const trek = /^#\/trek\/([\w-]+)$/.exec(hash)?.[1];
  if (trek) return <TrekScreen key={trek} id={trek} />;
  if (hash === '#/offline') return <OfflineScreen />;
  if (hash === '#/about') return <AboutScreen />;
  return <LibraryScreen />;
}

function Notice() {
  const current = notice.value;
  if (!current) return null;
  return (
    <div
      class={`notice notice-${current.kind}`}
      role={current.kind === 'error' ? 'alert' : 'status'}
    >
      <span>{current.text}</span>
      <button type="button" onClick={() => (notice.value = null)}>
        Close
      </button>
    </div>
  );
}

export function App() {
  const hash = useSignal(location.hash || '#/');
  useEffect(() => {
    const onHashChange = () => {
      hash.value = location.hash || '#/';
      if (notice.value?.kind === 'error') notice.value = null;
      scrollTo(0, 0);
    };
    addEventListener('hashchange', onHashChange);
    return () => removeEventListener('hashchange', onHashChange);
  }, [hash]);

  const isTab = (href: string) =>
    hash.value === href || (href === '#/' && hash.value.startsWith('#/trek/'));
  return (
    <>
      <header class="bar">
        <a href="#/" class="brand">
          Trailhead
        </a>
        <nav aria-label="Main">
          {TABS.map(([href, label]) => (
            <a key={href} href={href} aria-current={isTab(href) ? 'page' : undefined}>
              {label}
            </a>
          ))}
        </nav>
      </header>
      <Notice />
      <Screen hash={hash.value} />
    </>
  );
}
