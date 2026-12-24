import { useEffect, useRef, useState } from 'preact/hooks';
import type { Pack } from '../map/pack';
import { measureMapSpeed, type SpeedResult } from '../map/speed';
import { isNative } from '../platform/files';
import { pack, treks } from '../state';
import { megabytes } from './format';

type Status = 'ok' | 'wait' | 'missing';

function Item({ status, label, detail }: { status: Status; label: string; detail: string }) {
  const word = { ok: 'Ready', wait: 'Checking', missing: 'Not ready' }[status];
  return (
    <li>
      <span class={`status status-${status}`}>{word}</span>
      <span class="row-main">
        <strong>{label}</strong>
        <span class="muted">{detail}</span>
      </span>
    </li>
  );
}

/** Whether the browser holds the whole app, so that it opens without a signal. */
function useAppSaved(): Status {
  const [saved, setSaved] = useState<Status>(isNative() ? 'ok' : 'wait');
  useEffect(() => {
    if (isNative()) return;
    if (!('serviceWorker' in navigator)) {
      setSaved('missing');
      return;
    }
    // Resolves only when every file has been stored and the worker is active.
    void navigator.serviceWorker.ready.then(() => setSaved('ok'));
  }, []);
  return saved;
}

const buildDate = (build: string): string =>
  new Date(`${build.slice(0, 4)}-${build.slice(4, 6)}-${build.slice(6, 8)}`).toLocaleDateString(
    undefined,
    { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' },
  );

function SpeedTest({ mapPack }: { mapPack: Pack }) {
  const container = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<'idle' | 'running' | 'failed' | SpeedResult>('idle');
  const run = async () => {
    setState('running');
    try {
      setState(await measureMapSpeed(container.current!, mapPack));
    } catch (error) {
      console.error(error);
      setState('failed');
    }
  };
  const result = typeof state === 'object' ? state : null;
  return (
    <section>
      <h2>Map speed</h2>
      <p class="muted">Flies over the map for a few seconds and counts the frames drawn.</p>
      <div ref={container} class={state === 'running' ? 'speed-map' : 'speed-map idle'} />
      <button type="button" disabled={state === 'running'} onClick={run}>
        {state === 'running' ? 'Measuring…' : 'Test map speed'}
      </button>
      <p class="readout" aria-live="polite">
        {state === 'failed' && 'This device could not draw the map.'}
        {result &&
          `${result.framesPerSecond.toFixed(0)} frames per second; ${(100 * result.slowShare).toFixed(0)} % of frames stuttered.`}
      </p>
    </section>
  );
}

export function OfflineScreen() {
  const appSaved = useAppSaved();
  const mapState = pack.value;
  const list = treks.value;
  return (
    <main class="page">
      <h1>What works without a signal</h1>
      <ul class="rows">
        <Item
          status={appSaved}
          label="The app"
          detail={
            appSaved === 'ok'
              ? 'Stored on this device.'
              : appSaved === 'wait'
                ? 'Being stored. Stay online until this says Ready.'
                : 'This browser cannot store it, so it needs a connection to open.'
          }
        />
        <Item
          status={list.status === 'ready' ? 'ok' : list.status === 'loading' ? 'wait' : 'missing'}
          label="Your treks"
          detail={
            list.status === 'ready'
              ? `${list.value.length === 1 ? '1 trek is' : `${list.value.length} treks are`} stored on this device.`
              : list.status === 'failed'
                ? list.message
                : 'Opening…'
          }
        />
        <Item
          status={
            mapState.status === 'ready' ? 'ok' : mapState.status === 'loading' ? 'wait' : 'missing'
          }
          label={mapState.status === 'ready' ? `Map of ${mapState.value.title}` : 'Offline map'}
          detail={
            mapState.status === 'ready'
              ? `${megabytes(mapState.value.data.size)}, checksum verified, map data from ${buildDate(mapState.value.manifest.build)}.`
              : mapState.status === 'failed'
                ? mapState.message
                : 'Verifying…'
          }
        />
      </ul>
      <p class="muted">
        This version includes one small map. Downloading a map for any region comes next.
      </p>
      {mapState.status === 'ready' && <SpeedTest mapPack={mapState.value} />}
    </main>
  );
}
