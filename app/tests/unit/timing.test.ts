import { describe, expect, it } from 'vitest';
import {
  ASCENT_S_PER_M,
  calibratePace,
  FLAT_SPEED_MPS,
  LANGMUIR_S_PER_M,
  legTimeS,
  MAX_ABS_SLOPE,
  MIN_WINDOWS,
  OFF_PATH_FACTOR,
  PACE_BOUNDS,
  RouteTimer,
  toblerSpeedMps,
  type WalkingModel,
  WINDOW_S,
} from '../../src/core/timing';
import type { TrackPoint } from '../../src/core/types';
import { goldenSuite } from './golden';

type Row = [lat: number, lon: number, ele: number, distM: number];

const points = (rows: Row[]): TrackPoint[] =>
  rows.map(([lat, lon, ele, distM]) => ({ lat, lon, ele, distM }));

goldenSuite(
  'timing',
  {
    FLAT_SPEED_MPS,
    ASCENT_S_PER_M,
    LANGMUIR_S_PER_M,
    OFF_PATH_FACTOR,
    MAX_ABS_SLOPE,
    _WINDOW_S: WINDOW_S,
    _MIN_WINDOWS: MIN_WINDOWS,
    _PACE_BOUNDS: PACE_BOUNDS,
  },
  {
    tobler_speed: (input: { slopes: number[]; off_path: boolean }) => ({
      speedMps: input.slopes.map((s) => toblerSpeedMps(s, input.off_path)),
    }),
    leg_time: (input: { model: WalkingModel; legs: [number, number, number][] }) => ({
      timeS: input.legs.map((leg) => legTimeS(...leg, input.model)),
    }),
    route_timer: (input: {
      points: Row[];
      model: WalkingModel;
      pace_factor: number;
      time_at_m: number[];
      eta_m: [number, number][];
    }) => {
      const timer = new RouteTimer(points(input.points), input.model, input.pace_factor);
      return {
        eleM: timer.eleM,
        cumulativeS: timer.cumulativeS,
        timeAtS: input.time_at_m.map((d) => timer.timeAt(d)),
        etaS: input.eta_m.map(([a, b]) => timer.etaS(a, b)),
      };
    },
    calibrate_pace: (input: {
      points: Row[];
      pace_factor: number;
      observed: [number, number][];
    }) => ({
      paceFactor: calibratePace(
        input.observed,
        new RouteTimer(points(input.points), 'tobler', input.pace_factor),
      ),
    }),
  },
);

describe('timing input', () => {
  const route = points([
    [46, 11, 0, 0],
    [46.001, 11, 0, 111],
  ]);

  it('rejects bad arguments', () => {
    expect(() => toblerSpeedMps(Number.NaN)).toThrow('finite');
    expect(() => legTimeS(-1, 0, 0, 'tobler')).toThrow('non-negative');
    expect(() => legTimeS(1, 0, 0, 'run' as WalkingModel)).toThrow('unknown time model');
    expect(() => new RouteTimer([])).toThrow('empty');
    expect(() => new RouteTimer(route, 'tobler', 0)).toThrow('positive');
    expect(() => new RouteTimer(route).timeAt(Number.NaN)).toThrow('NaN');
  });
});
