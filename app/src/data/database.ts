/** The one interface to SQLite. Each platform provides an implementation; the SQL is shared. */

export type SqlValue = string | number | null;

export interface Statement {
  readonly sql: string;
  readonly params?: readonly SqlValue[];
}

export interface Database {
  /** Runs schema statements, each ending in ";\n", in one transaction. */
  exec(script: string): Promise<void>;
  all<Row>(sql: string, params?: readonly SqlValue[]): Promise<Row[]>;
  /** Runs all statements in one transaction: either every one is stored or none is. */
  batch(statements: readonly Statement[]): Promise<void>;
}
