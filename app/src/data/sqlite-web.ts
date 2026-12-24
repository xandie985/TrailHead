/** Talks to sqlite-worker.ts. Only one tab can hold the database, so the others are told. */
import type { Database } from './database';
import type { Reply, Request } from './sqlite-worker';

export class DatabaseBusyError extends Error {
  constructor() {
    super('Trailhead is already open in another tab. Close that tab, then reload this one.');
  }
}

/** Resolves once this tab holds the lock, which it keeps until it closes. */
async function claimDatabase(): Promise<void> {
  const claimed = await new Promise<boolean>((resolve) => {
    void navigator.locks.request('trailhead-db', { ifAvailable: true }, (lock) => {
      resolve(lock !== null);
      return lock ? new Promise(() => {}) : undefined;
    });
  });
  if (!claimed) throw new DatabaseBusyError();
}

export async function openWebDatabase(): Promise<Database> {
  await claimDatabase();
  const worker = new Worker(new URL('./sqlite-worker.ts', import.meta.url), { type: 'module' });
  const waiting = new Map<number, PromiseWithResolvers<unknown[]>>();
  let nextId = 0;

  worker.onmessage = ({ data }: MessageEvent<Reply>) => {
    const pending = waiting.get(data.id);
    waiting.delete(data.id);
    if ('error' in data) pending?.reject(new Error(data.error));
    else pending?.resolve(data.rows);
  };
  worker.onerror = (event) => {
    for (const pending of waiting.values()) {
      pending.reject(new Error(event.message || 'The database could not be started.'));
    }
    waiting.clear();
  };

  const send = (request: Request): Promise<unknown[]> => {
    const id = nextId++;
    const pending = Promise.withResolvers<unknown[]>();
    waiting.set(id, pending);
    worker.postMessage({ id, request });
    return pending.promise;
  };

  return {
    exec: async (script) => void (await send({ kind: 'exec', script })),
    all: async <Row>(sql: string, params = []) =>
      (await send({ kind: 'all', sql, params })) as Row[],
    batch: async (statements) => void (await send({ kind: 'batch', statements })),
  };
}
