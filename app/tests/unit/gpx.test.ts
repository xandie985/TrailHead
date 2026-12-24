// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { buildRoute } from '../../src/core/route';
import { MAX_WAYPOINTS, parseGpx, routeToGpx } from '../../src/data/gpx';
import { loadFixture, readRepoFile } from './golden';

const encode = (text: string) => new TextEncoder().encode(text);
const gpx = (body: string, attributes = '') => encode(`<gpx ${attributes}>${body}</gpx>`);
const TRACK = '<trk><trkseg><trkpt lat="46" lon="11"/><trkpt lat="46.01" lon="11"/></trkseg></trk>';

const example = new Uint8Array(readRepoFile('trailhead/data/routes/trento-loop.gpx'));

describe('parseGpx', () => {
  it('gives the same route statistics as the Python reference for the example file', () => {
    const parsed = parseGpx(example);
    const route = buildRoute(parsed.name, parsed.points, parsed.waypoints);
    const reference = loadFixture('gpx_stats').cases.find((c) => c.name === 'bundled_trento_loop')!
      .expected as { stats: Record<string, number>; pois: { dist_m: number }[] };
    expect(route.name).toBe('Trento loop');
    expect(route.stats.distanceM).toBeCloseTo(reference.stats.distance_m!, 3);
    expect(route.stats.gainM).toBeCloseTo(reference.stats.gain_m!, 3);
    expect(route.stats.lossM).toBeCloseTo(reference.stats.loss_m!, 3);
    expect(route.stats.movingTimeS).toBeCloseTo(reference.stats.moving_time_s!, 3);
    expect(route.pois.map((p) => p.distM.toFixed(2))).toEqual(
      reference.pois.map((p) => p.dist_m.toFixed(2)),
    );
  });

  it('reads prefixed names, GPX 1.0 names and routes', () => {
    const prefixed = encode(
      '<g:gpx xmlns:g="http://www.topografix.com/GPX/1/0"><g:name>Old</g:name><g:rte>' +
        '<g:rtept lat="46" lon="11"><g:ele>5</g:ele></g:rtept><g:rtept lat="46.1" lon="11"/>' +
        '</g:rte></g:gpx>',
    );
    const parsed = parseGpx(prefixed);
    expect(parsed.name).toBe('Old');
    expect(parsed.points).toEqual([
      [46, 11, 5],
      [46.1, 11, null],
    ]);
  });

  it('honours the declared encoding', () => {
    const latin1 = Uint8Array.from(
      `<?xml version="1.0" encoding="ISO-8859-1"?><gpx><trk><name>Forc\xe8lla</name><trkseg><trkpt lat="1" lon="1"/></trkseg></trk></gpx>`,
      (c) => c.charCodeAt(0),
    );
    expect(parseGpx(latin1).name).toBe('Forcèlla');
  });

  it('never guesses what a place is from its name', () => {
    const parsed = parseGpx(gpx(`${TRACK}<wpt lat="46" lon="11"><name>Water spring</name></wpt>`));
    expect(parsed.waypoints[0]).toMatchObject({ type: 'waypoint', source: 'gpx' });
  });

  it('warns about joined tracks and gaps', () => {
    const far = TRACK.replaceAll('46', '47');
    expect(parseGpx(gpx(TRACK + far)).warnings).toHaveLength(2);
  });

  it.each([
    ['an entity attack', '<!DOCTYPE gpx [<!ENTITY a "b">]><gpx/>', /DTD/],
    ['broken XML', '<gpx><trk></gpx>', /not valid XML/],
    ['another format', '<kml/>', /not a GPX/],
    ['no track', '<gpx><wpt lat="1" lon="1"/></gpx>', /only has waypoints/],
    [
      'a latitude out of range',
      '<gpx><trk><trkseg><trkpt lat="91" lon="1"/></trkseg></trk></gpx>',
      /out of range/,
    ],
    ['a missing longitude', '<gpx><trk><trkseg><trkpt lat="1"/></trkseg></trk></gpx>', /longitude/],
    [
      'a hexadecimal number',
      '<gpx><trk><trkseg><trkpt lat="0x1" lon="1"/></trkseg></trk></gpx>',
      /latitude/,
    ],
    [
      'too many waypoints',
      `<gpx>${TRACK}${'<wpt lat="1" lon="1"/>'.repeat(MAX_WAYPOINTS + 1)}</gpx>`,
      /waypoints/,
    ],
    ['nothing', '', /not valid XML/],
  ])('refuses %s', (_, text, message) => {
    expect(() => parseGpx(encode(text))).toThrow(message);
  });
});

describe('routeToGpx', () => {
  it('survives a round trip, including awkward names', () => {
    const route = buildRoute(
      'Up & <over> "it"',
      [
        [46, 11, 100.25],
        [46.0012345, 11.5, 120],
      ],
      [{ id: 'a', lat: 46, lon: 11.2, type: 'spring', name: '<b>&', source: 'osm' }],
    );
    const again = parseGpx(encode(routeToGpx(route)));
    expect(again.name).toBe(route.name);
    expect(again.points).toEqual([
      [46, 11, 100.25],
      [46.0012345, 11.5, 120],
    ]);
    expect(again.waypoints[0]).toMatchObject({ name: '<b>&', type: 'spring', source: 'osm' });
  });

  it('refuses a huge malformed number at once', () => {
    const digits = '1'.repeat(1_000_000);
    const file = `<gpx><trk><trkseg><trkpt lat="${digits}x" lon="1"/></trkseg></trk></gpx>`;
    expect(() => parseGpx(new TextEncoder().encode(file))).toThrow('non-numeric latitude');
  });

  it('writes no heights when none are known', () => {
    const route = buildRoute('Flat', [
      [46, 11, null],
      [46.1, 11, null],
    ]);
    expect(routeToGpx(route)).not.toContain('<ele>');
  });
});
