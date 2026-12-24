import { useRef } from 'preact/hooks';
import type { TrekSummary } from '../data/treks';
import { isNative } from '../platform/files';
import { importFile, importing, treks } from '../state';
import { day, duration, km, metres } from './format';

function ImportButton() {
  const input = useRef<HTMLInputElement>(null);
  const busy = importing.value;

  const onChange = async () => {
    const element = input.current;
    const file = element?.files?.[0];
    if (!file) return;
    const id = await importFile(file);
    element.value = '';
    // Someone who has moved on to another screen stays there; the trek is in the list.
    if (id && input.current) location.hash = `#/trek/${id}`;
  };
  return (
    <>
      <button type="button" class="primary" disabled={busy} onClick={() => input.current?.click()}>
        {busy ? 'Importing…' : 'Import GPX file'}
      </button>
      {/* Android has no type for .gpx files and would grey them out, so there it accepts all. */}
      <input
        ref={input}
        type="file"
        hidden
        data-testid="gpx-input"
        {...(isNative() ? {} : { accept: '.gpx,application/gpx+xml' })}
        onChange={onChange}
      />
    </>
  );
}

function TrekRow({ trek }: { trek: TrekSummary }) {
  const climb = trek.gainM === null ? 'no heights' : `${metres(trek.gainM)} climb`;
  return (
    <li>
      <a href={`#/trek/${trek.id}`} class="trek-row">
        <strong>{trek.name}</strong>
        <span class="muted">
          {trek.origin === 'example' ? 'Example route' : `Added ${day(trek.createdAt)}`}
        </span>
        <span class="figures">
          <span>{km(trek.distanceM)}</span>
          <span>{climb}</span>
          <span>{duration(trek.movingTimeS)}</span>
        </span>
      </a>
    </li>
  );
}

export function LibraryScreen() {
  const list = treks.value;
  return (
    <main class="page">
      <div class="page-head">
        <h1>Your treks</h1>
        {list.status === 'ready' && <ImportButton />}
      </div>
      {list.status === 'loading' && <p class="muted">Opening your treks…</p>}
      {list.status === 'failed' && (
        <p class="warning" role="alert">
          Your treks could not be opened. {list.message}
        </p>
      )}
      {list.status === 'ready' && list.value.length === 0 && (
        <p>
          Nothing here yet. Import a GPX file from your planner, club or guidebook. It stays on this
          device.
        </p>
      )}
      {list.status === 'ready' && list.value.length > 0 && (
        <ul class="trek-list">
          {list.value.map((trek) => (
            <TrekRow key={trek.id} trek={trek} />
          ))}
        </ul>
      )}
    </main>
  );
}
