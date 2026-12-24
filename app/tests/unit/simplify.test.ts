import { describe, expect, it } from 'vitest';
import { douglasPeucker } from '../../src/core/simplify';

const M_PER_DEG = 111_195;

const path = (...northEast: [number, number][]) =>
  northEast.map(([n, e]) => ({ lat: 46 + n / M_PER_DEG, lon: 11 + e / 77_240 }));

describe('douglasPeucker', () => {
  it('keeps everything in trivial inputs', () => {
    expect(douglasPeucker([], 5)).toEqual([]);
    expect(douglasPeucker(path([0, 0]), 5)).toEqual([0]);
    expect(douglasPeucker(path([0, 0], [0, 0]), 5)).toEqual([0, 1]);
  });

  it('lets the tolerance decide what survives', () => {
    const points = path([0, 0], [50, 3], [100, 0], [150, 40], [200, 0]);
    expect(douglasPeucker(points, 10)).toEqual([0, 2, 3, 4]);
    expect(douglasPeucker(points, 100)).toEqual([0, 4]);
  });

  it('keeps the turnaround of an out-and-back', () => {
    expect(douglasPeucker(path([0, 0], [500, 0], [0, 0]), 5)).toEqual([0, 1, 2]);
    expect(douglasPeucker(path([0, 0], [500, 0], [100, 0]), 5)).toEqual([0, 1, 2]);
  });

  it('does not recurse on a long zigzag', () => {
    const points = path(
      ...Array.from({ length: 5000 }, (_, i): [number, number] => [i, (i % 2) * 10]),
    );
    expect(douglasPeucker(points, 1)).toHaveLength(5000);
  });

  it('rejects bad input', () => {
    expect(() => douglasPeucker(path([0, 0], [1, 1], [2, 2]), -1)).toThrow('toleranceM');
    const nan = { lat: Number.NaN, lon: 11 };
    expect(() => douglasPeucker([nan, nan, nan], 1)).toThrow('finite');
  });
});
