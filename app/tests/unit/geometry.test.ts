import {
  bearingDeg,
  compassPoint,
  EARTH_RADIUS_M,
  haversineM,
  LocalProjection,
} from '../../src/core/geo';
import { goldenSuite } from './golden';

type Point = [lat: number, lon: number];

goldenSuite(
  'geometry',
  { EARTH_RADIUS_M },
  {
    haversine: ({ a, b }: { a: Point; b: Point }) => ({ distanceM: haversineM(...a, ...b) }),
    bearing: ({ a, b }: { a: Point; b: Point }) => {
      const bearing = bearingDeg(...a, ...b);
      return { bearingDeg: bearing, compass: compassPoint(bearing) };
    },
    compass_point: (input: { bearings_deg: number[] }) => ({
      compass: input.bearings_deg.map(compassPoint),
    }),
    local_projection: ({ origin, points }: { origin: Point; points: Point[] }) => {
      const projection = new LocalProjection(...origin);
      const xyM = points.map((p) => projection.toXy(...p));
      return { xyM, latlon: xyM.map((xy) => projection.toLatLon(...xy)) };
    },
  },
);
