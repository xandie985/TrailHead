import { describe, expect, it } from 'vitest';
import {
  GAIN_THRESHOLD_M,
  gainLoss,
  SMOOTHING_WINDOW_M,
  smoothElevations,
} from '../../src/core/elevation';
import { goldenSuite } from './golden';

goldenSuite(
  'elevation',
  { SMOOTHING_WINDOW_M, GAIN_THRESHOLD_M },
  {
    smooth_elevations: (input: { dist_m: number[]; ele_m: number[]; window_m?: number }) => ({
      eleM: smoothElevations(input.dist_m, input.ele_m, input.window_m),
    }),
    gain_loss: (input: { ele_m: number[] }) => gainLoss(input.ele_m),
  },
);

describe('elevation input', () => {
  it('rejects unequal lengths, decreasing distance and non-finite values', () => {
    expect(() => smoothElevations([0, 1], [0])).toThrow('same length');
    expect(() => smoothElevations([0, 2, 1], [0, 0, 0])).toThrow('non-decreasing');
    expect(() => smoothElevations([0, 1, 2], [0, Number.NaN, 0])).toThrow('NaN');
    expect(() => gainLoss([0, Number.POSITIVE_INFINITY])).toThrow('infinite');
  });
});
