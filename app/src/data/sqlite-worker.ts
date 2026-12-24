/** SQLite in the browser, kept in the origin private file system. Runs in a worker. */
import sqlite3InitModule, { type Database as SqliteDb } from '@sqlite.org/sqlite-wasm';
import type { SqlValue, Statement } from './database';

export type Request =
  | { readonly kind: 'exec'; readonly script: string }
  | { readonly kind: 'all'; readonly sql: string; readonly params: readonly SqlValue[] }
  | { readonly kind: 'batch'; readonly statements: readonly Statement[] };

export type Reply =
  { readonly id: number; readonly rows: unknown[] } | { id: number; error: string };

const opened: Promise<SqliteDb> = (async () => {
  const sqlite3 = await sqlite3InitModule();
  const pool = await sqlite3.installOpfsSAHPoolVfs({ name: 'trailhead' });
  const db = new pool.OpfsSAHPoolDb('/trailhead.db');
  db.exec('PRAGMA foreign_keys = ON');
  return db;
})();

function handle(db: SqliteDb, request: Request): unknown[] {
  switch (request.kind) {
    case 'exec':
      db.transaction(() => db.exec(request.script));
      return [];
    case 'all':
      return db.selectObjects(request.sql, [...request.params]);
    case 'batch':
      db.transaction(() => {
        for (const { sql, params = [] } of request.statements) {
          db.exec(params.length > 0 ? { sql, bind: [...params] } : { sql });
        }
      });
      return [];
  }
}

self.onmessage = async ({ data }: MessageEvent<{ id: number; request: Request }>) => {
  let reply: Reply;
  try {
    reply = { id: data.id, rows: handle(await opened, data.request) };
  } catch (error) {
    reply = { id: data.id, error: error instanceof Error ? error.message : String(error) };
  }
  self.postMessage(reply);
};
