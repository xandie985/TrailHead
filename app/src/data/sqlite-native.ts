/** SQLite on Android, through the Capacitor plugin. */
import { CapacitorSQLite, SQLiteConnection } from '@capacitor-community/sqlite';
import type { Database, SqlValue, Statement } from './database';

const NAME = 'trailhead';

export async function openNativeDatabase(): Promise<Database> {
  const sqlite = new SQLiteConnection(CapacitorSQLite);
  // The native side keeps its connection when the web page reloads.
  const known = (await sqlite.checkConnectionsConsistency()).result;
  const connection =
    known && (await sqlite.isConnection(NAME, false)).result
      ? await sqlite.retrieveConnection(NAME, false)
      : await sqlite.createConnection(NAME, false, 'no-encryption', 1, false);
  await connection.open();

  return {
    async exec(script) {
      await connection.execute(script, true);
    },
    async all<Row>(sql: string, params: readonly SqlValue[] = []) {
      return ((await connection.query(sql, [...params])).values ?? []) as Row[];
    },
    async batch(statements: readonly Statement[]) {
      const set = statements.map((s) => ({ statement: s.sql, values: [...(s.params ?? [])] }));
      await connection.executeSet(set, true);
    },
  };
}
