import type { Database } from './database';

/**
 * One script per schema version. Never edit a released script; add another.
 *
 * The version lives in `meta` and not in `PRAGMA user_version`, which the Android plugin sets
 * itself. Route points are split into chunks because Android limits the size of one row.
 */
export const MIGRATIONS: readonly string[] = [
  `CREATE TABLE treks (
     id TEXT PRIMARY KEY NOT NULL,
     name TEXT NOT NULL,
     origin TEXT NOT NULL CHECK (origin IN ('example', 'import')),
     content_hash TEXT NOT NULL UNIQUE,
     created_at INTEGER NOT NULL,
     distance_m REAL NOT NULL,
     gain_m REAL,
     loss_m REAL,
     moving_time_s REAL NOT NULL,
     import_notes TEXT NOT NULL
   );
   CREATE TABLE route_chunks (
     trek_id TEXT NOT NULL REFERENCES treks(id) ON DELETE CASCADE,
     seq INTEGER NOT NULL,
     points TEXT NOT NULL,
     PRIMARY KEY (trek_id, seq)
   );
   CREATE TABLE waypoints (
     id TEXT NOT NULL,
     trek_id TEXT NOT NULL REFERENCES treks(id) ON DELETE CASCADE,
     seq INTEGER NOT NULL,
     lat REAL NOT NULL,
     lon REAL NOT NULL,
     type TEXT NOT NULL,
     name TEXT NOT NULL,
     source TEXT NOT NULL CHECK (source IN ('osm', 'gpx', 'user')),
     PRIMARY KEY (trek_id, id)
   );
   CREATE TABLE tracks (
     id TEXT PRIMARY KEY NOT NULL,
     trek_id TEXT REFERENCES treks(id) ON DELETE SET NULL,
     name TEXT NOT NULL,
     started_at INTEGER NOT NULL,
     ended_at INTEGER
   );
   CREATE TABLE track_points (
     track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
     seq INTEGER NOT NULL,
     time_ms INTEGER NOT NULL,
     lat REAL NOT NULL,
     lon REAL NOT NULL,
     ele REAL,
     accuracy_m REAL,
     PRIMARY KEY (track_id, seq)
   );
   CREATE TABLE packs (
     id TEXT PRIMARY KEY NOT NULL,
     sha256 TEXT NOT NULL,
     size_bytes INTEGER NOT NULL,
     verified_at INTEGER NOT NULL
   );
`,
];

export async function migrate(db: Database): Promise<void> {
  await db.exec(
    'CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL);\n',
  );
  const rows = await db.all<{ value: string }>("SELECT value FROM meta WHERE key = 'schema'");
  const current = Number(rows[0]?.value ?? 0);
  if (current > MIGRATIONS.length) {
    throw new Error('Your saved treks come from a newer version of Trailhead. Update the app.');
  }
  for (let version = current + 1; version <= MIGRATIONS.length; version++) {
    await db.exec(
      `${MIGRATIONS[version - 1]}INSERT OR REPLACE INTO meta VALUES ('schema', '${version}');\n`,
    );
  }
}
