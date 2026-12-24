/** Measures how smoothly this device draws the map while it moves. */
import { createMap } from './map';
import type { Pack } from './pack';

export interface SpeedResult {
  readonly framesPerSecond: number;
  /** Share of frames that took longer than 50 ms, which is felt as a stutter. */
  readonly slowShare: number;
}

const DURATION_MS = 6000;
const SLOW_FRAME_MS = 50;

export async function measureMapSpeed(container: HTMLElement, pack: Pack): Promise<SpeedResult> {
  const [west, south, east, north] = pack.manifest.bbox;
  const map = createMap(container, pack);
  try {
    map.jumpTo({ center: [west, south], zoom: 14 });
    await new Promise<void>((resolve) => void map.once('idle', () => resolve()));
    const frames: number[] = [];
    await new Promise<void>((resolve) => {
      const start = performance.now();
      let previous = start;
      const step = (now: number) => {
        frames.push(now - previous);
        previous = now;
        const t = Math.min((now - start) / DURATION_MS, 1);
        const swing = Math.sin(t * Math.PI);
        map.jumpTo({
          center: [west + (east - west) * t, south + (north - south) * swing],
          zoom: 13 + 3 * swing,
        });
        if (t < 1) requestAnimationFrame(step);
        else resolve();
      };
      requestAnimationFrame(step);
    });
    const total = frames.reduce((sum, ms) => sum + ms, 0);
    return {
      framesPerSecond: (1000 * frames.length) / total,
      slowShare: frames.filter((ms) => ms > SLOW_FRAME_MS).length / frames.length,
    };
  } finally {
    map.remove();
  }
}
