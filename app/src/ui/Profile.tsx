import { useMemo } from 'preact/hooks';
import type { Route } from '../core/types';
import { km, metres } from './format';

const WIDTH = 600;
const HEIGHT = 140;
const MAX_VERTICES = 600;
/** Positions of the slider, whatever the length of the route. */
const STEPS = 500;

interface Props {
  readonly route: Route;
  readonly distM: number | null;
  readonly describePosition: string;
  readonly onMove: (distM: number) => void;
}

/** The elevation chart. A range input covers it, so touch, mouse and keyboard all work. */
export function Profile({ route, distM, describePosition, onMove }: Props) {
  const length = route.stats.distanceM;
  const chart = useMemo(() => {
    const { points } = route;
    const step = Math.max(1, Math.ceil(points.length / MAX_VERTICES));
    const shown = points.filter((_, i) => i % step === 0 || i === points.length - 1);
    let low = Number.POSITIVE_INFINITY;
    let high = Number.NEGATIVE_INFINITY;
    for (const { ele } of shown) {
      low = Math.min(low, ele);
      high = Math.max(high, ele);
    }
    // At least 100 m of height, so that a flat walk does not look like a mountain.
    const margin = Math.max((100 - (high - low)) / 2, (high - low) * 0.08);
    const bottom = low - margin;
    const range = high + margin - bottom;
    const line = shown
      .map((p) => {
        const x = (p.distM / length) * WIDTH;
        const y = HEIGHT - ((p.ele - bottom) / range) * HEIGHT;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(' ');
    return { line, low, high };
  }, [route, length]);

  return (
    <figure class="profile">
      <div class="profile-plot">
        <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} preserveAspectRatio="none" aria-hidden="true">
          <polygon points={`0,${HEIGHT} ${chart.line} ${WIDTH},${HEIGHT}`} />
          <polyline points={chart.line} />
          {distM !== null && (
            <line x1={(distM / length) * WIDTH} x2={(distM / length) * WIDTH} y1="0" y2={HEIGHT} />
          )}
        </svg>
        <input
          type="range"
          min="0"
          max={STEPS}
          value={((distM ?? 0) / length) * STEPS}
          aria-label="Position along the route"
          aria-valuetext={describePosition}
          onInput={(event) => onMove((event.currentTarget.valueAsNumber / STEPS) * length)}
        />
      </div>
      <figcaption>
        <span>
          {metres(chart.low)} to {metres(chart.high)}
        </span>
        <span>{km(length)}</span>
      </figcaption>
    </figure>
  );
}
