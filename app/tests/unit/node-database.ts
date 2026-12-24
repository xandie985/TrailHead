/** The app's Database interface over Node's own SQLite, to test the real SQL. */
import { DatabaseSync } from 'node:sqlite';
import type { Database } from '../../src/data/database';

export function openTestDatabase(): Database {
  const db = new DatabaseSync(':memory:', { enableForeignKeyConstraints: true });
  const inTransaction = (work: () => void) => {
    db.exec('BEGIN');
    try {
      work();
      db.exec('COMMIT');
    } catch (error) {
      db.exec('ROLLBACK');
      throw error;
    }
  };
  return {
    exec: async (script) => inTransaction(() => db.exec(script)),
    all: async <Row>(sql: string, params = []) =>
      db
        .prepare(sql)
        .all(...params)
        .map((row) => ({ ...row })) as Row[],
    batch: async (statements) =>
      inTransaction(() => {
        for (const { sql, params = [] } of statements) db.prepare(sql).run(...params);
      }),
  };
}
