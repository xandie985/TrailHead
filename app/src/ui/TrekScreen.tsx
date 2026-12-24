import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import { describe } from '../core/taxonomy';
import { RouteTimer } from '../core/timing';
import type { Route } from '../core/types';
import { routeToGpx } from '../data/gpx';
import { type RouteMap, showRoute } from '../map/map';
import { coverageOf, type Pack } from '../map/pack';
import { fileNameFor, saveTextFile } from '../platform/files';
import { deleteTrek, type Loadable, loadTrek, notice, pack } from '../state';
import { duration, km, metres } from './format';
import { Profile } from './Profile';

/** The point `distM` along the route, between the two track points around it. */
function positionAt(route: Route, distM: number): { lat: number; lon: number; ele: number } {
  const { points } = route;
  let low = 0;
  let high = points.length - 1;
  while (high - low > 1) {
    const middle = (low + high) >> 1;
    if (points[middle]!.distM <= distM) low = middle;
    else high = middle;
  }
  const a = points[low]!;
  const b = points[high]!;
  const t = b.distM > a.distM ? (distM - a.distM) / (b.distM - a.distM) : 0;
  return {
    lat: a.lat + (b.lat - a.lat) * t,
    lon: a.lon + (b.lon - a.lon) * t,
    ele: a.ele + (b.ele - a.ele) * t,
  };
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div class="stat">
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

function MapPanel({
  route,
  mapPack,
  distM,
}: {
  route: Route;
  mapPack: Pack | null;
  distM: number | null;
}) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<RouteMap | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const coverage = mapPack ? coverageOf(mapPack.manifest, route.points) : 'none';

  useEffect(() => {
    try {
      map.current = showRoute(container.current!, coverage === 'none' ? null : mapPack, route);
      setFailure(null);
    } catch (error) {
      console.error(error);
      setFailure('This device cannot draw the map. The rest of the trek still works.');
    }
    return () => {
      map.current?.destroy();
      map.current = null;
    };
  }, [route, mapPack, coverage]);

  useEffect(() => {
    map.current?.showPosition(distM === null ? null : positionAt(route, distM));
  }, [route, distM]);

  const note =
    failure ??
    (coverage === 'whole'
      ? null
      : coverage === 'part'
        ? 'The offline map covers only part of this route.'
        : 'No offline map for this area yet, so only your route is drawn.');
  return (
    <section class="map-panel" aria-label="Map">
      <div ref={container} class="map" />
      {note && <p class="map-note">{note}</p>}
    </section>
  );
}

function Places({ route }: { route: Route }) {
  if (route.pois.length === 0) {
    return <p class="muted">This file has no marked places, such as water or huts.</p>;
  }
  return (
    <ul class="rows">
      {route.pois.map((poi) => {
        const type = describe(poi.type);
        return (
          <li key={poi.id}>
            <span class={`pin pin-${type.category}`} aria-hidden="true">
              {type.icon}
            </span>
            <span class="row-main">
              <strong>{poi.name}</strong>
              <span class="muted">
                {type.label}, {metres(poi.offsetM)} from the route
              </span>
            </span>
            <span class="row-end">
              {(poi.passesM.length > 0 ? poi.passesM : [poi.distM]).map(km).join(' and ')}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function TrekDetails({ id, route }: { id: string; route: Route }) {
  const [distM, setDistM] = useState<number | null>(null);
  const timer = useMemo(() => new RouteTimer(route.points), [route]);
  const { stats } = route;
  const hasElevation = route.elevationSource !== 'none';

  const describePosition = (at: number): string => {
    const height = hasElevation ? `, ${metres(positionAt(route, at).ele)} high` : '';
    return `${km(at)}${height}, ${duration(timer.timeAt(at))} from the start`;
  };

  const exportGpx = async () => {
    try {
      await saveTextFile(fileNameFor(route.name, 'gpx'), routeToGpx(route), 'application/gpx+xml');
    } catch (error) {
      notice.value = { kind: 'error', text: `Could not export the trek: ${error}` };
    }
  };
  const remove = async () => {
    if (!confirm(`Delete “${route.name}” from this device?`)) return;
    if (await deleteTrek(id)) location.hash = '#/';
  };

  const mapState = pack.value;
  return (
    <main class="trek">
      {mapState.status === 'loading' ? (
        <section class="map-panel">
          <p class="map-note">Opening the offline map…</p>
        </section>
      ) : (
        <MapPanel
          route={route}
          mapPack={mapState.status === 'ready' ? mapState.value : null}
          distM={distM}
        />
      )}
      <div class="trek-details">
        <h1>{route.name}</h1>
        <dl class="stats">
          <Stat label="Distance" value={km(stats.distanceM)} />
          <Stat label="Walking time" value={duration(stats.movingTimeS)} />
          {hasElevation && <Stat label="Climb" value={metres(stats.gainM)} />}
          {hasElevation && <Stat label="Descent" value={metres(stats.lossM)} />}
        </dl>
        <p class="muted">Walking time has no breaks in it. Allow extra for rests and weather.</p>
        {route.warnings.map((warning) => (
          <p key={warning} class="warning">
            {warning}
          </p>
        ))}
        {hasElevation && (
          <section>
            <h2>Elevation</h2>
            <Profile
              route={route}
              distM={distM}
              describePosition={describePosition(distM ?? 0)}
              onMove={setDistM}
            />
            <p class="readout">
              {distM === null
                ? 'Slide along the chart to see where you would be.'
                : describePosition(distM)}
            </p>
          </section>
        )}
        <section>
          <h2>Places</h2>
          <Places route={route} />
        </section>
        <div class="actions">
          <button type="button" onClick={exportGpx}>
            Export GPX
          </button>
          <button type="button" class="danger" onClick={remove}>
            Delete trek
          </button>
        </div>
      </div>
    </main>
  );
}

export function TrekScreen({ id }: { id: string }) {
  const [route, setRoute] = useState<Loadable<Route | null>>({ status: 'loading' });
  useEffect(() => {
    let current = true;
    setRoute({ status: 'loading' });
    loadTrek(id).then(
      (value) => current && setRoute({ status: 'ready', value }),
      (error: unknown) => current && setRoute({ status: 'failed', message: String(error) }),
    );
    return () => {
      current = false;
    };
  }, [id]);

  if (route.status === 'ready' && route.value) return <TrekDetails id={id} route={route.value} />;
  return (
    <main class="page">
      <p>
        {route.status === 'loading'
          ? 'Opening the trek…'
          : route.status === 'failed'
            ? `The trek could not be opened. ${route.message}`
            : 'This trek is no longer on this device.'}
      </p>
      {route.status !== 'loading' && <a href="#/">Back to your treks</a>}
    </main>
  );
}
