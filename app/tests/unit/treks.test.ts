// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from 'vitest';
import type { Database } from '../../src/data/database';
import { MIGRATIONS, migrate } from '../../src/data/schema';
import { TrekStore } from '../../src/data/treks';
import { readRepoFile } from './golden';
import { openTestDatabase } from './node-database';

const example = new Uint8Array(readRepoFile('trailhead/data/routes/trento-loop.gpx'));

let db: Database;
let store: TrekStore;
beforeEach(async () => {
  db = openTestDatabase();
  await migrate(db);
  store = new TrekStore(db);
});

const count = async (table: string) =>
  (await db.all<{ n: number }>(`SELECT count(*) AS n FROM ${table}`))[0]!.n;

const longTrack = (points: number) =>
  new TextEncoder().encode(
    `<gpx><trk><trkseg>${Array.from(
      { length: points },
      (_, i) => `<trkpt lat="${46 + i * 1e-5}" lon="11.123456789"/>`,
    ).join('')}</trkseg></trk></gpx>`,
  );

describe('schema', () => {
  it('can be migrated twice', async () => {
    await migrate(db);
    expect(await db.all('SELECT value FROM meta')).toEqual([{ value: String(MIGRATIONS.length) }]);
  });

  it('refuses a database from a newer version instead of damaging it', async () => {
    await db.batch([{ sql: "UPDATE meta SET value = '99' WHERE key = 'schema'" }]);
    await expect(migrate(db)).rejects.toThrow(/newer version/);
  });

  it('ends every statement the way the Android plugin needs', () => {
    for (const script of MIGRATIONS) {
      expect(script.split(';').slice(0, -1)).toHaveLength(script.split(';\n').length - 1);
      expect(script).toMatch(/;\n$/);
    }
  });
});

describe('TrekStore', () => {
  it('stores a file and rebuilds the same route', async () => {
    const { id } = await store.importGpx(example, 'x.gpx');
    const route = (await store.load(id))!;
    const [summary] = await store.list();
    expect(route.name).toBe('Trento loop');
    expect(route.points).toHaveLength(252);
    expect(route.pois).toHaveLength(4);
    expect(summary).toMatchObject({
      id,
      distanceM: route.stats.distanceM,
      gainM: route.stats.gainM,
      movingTimeS: route.stats.movingTimeS,
    });
  });

  it('keeps one copy of a file that is imported twice', async () => {
    const first = await store.importGpx(example, 'a.gpx');
    const second = await store.importGpx(example, 'b.gpx');
    expect(second).toEqual({ id: first.id, alreadySaved: true });
    expect(await store.list()).toHaveLength(1);
  });

  it('keeps long tracks whole and exact across chunks', async () => {
    const { id } = await store.importGpx(longTrack(12_001), 'long.gpx');
    const route = (await store.load(id))!;
    expect(await count('route_chunks')).toBe(3);
    expect(route.name).toBe('long');
    expect(route.points).toHaveLength(12_001);
    expect(route.points[7000]!.lon).toBe(11.123456789);
    expect(route.warnings.join()).toMatch(/No elevation/);
    expect((await store.list())[0]!.gainM).toBeNull();
  });

  it('stores nothing when the file is refused', async () => {
    await expect(store.importGpx(new TextEncoder().encode('<kml/>'), 'x')).rejects.toThrow(/GPX/);
    expect(await count('treks')).toBe(0);
  });

  it('removes everything that belongs to a deleted trek', async () => {
    const { id } = await store.importGpx(example, 'x.gpx');
    await store.remove(id);
    expect(await store.load(id)).toBeNull();
    expect(await count('route_chunks')).toBe(0);
    expect(await count('waypoints')).toBe(0);
  });

  it('does not store half of a failed batch', async () => {
    const insert = "INSERT INTO meta VALUES ('k', 'v')";
    await expect(db.batch([{ sql: insert }, { sql: insert }])).rejects.toThrow();
    expect(await count('meta')).toBe(1);
  });
});
