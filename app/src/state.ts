/** App-wide state. Screens read the signals; only the functions here change them. */
import { signal } from '@preact/signals';
import { RouteError } from './core/route';
import type { Database } from './data/database';
import { MAX_GPX_BYTES } from './data/gpx';
import { migrate } from './data/schema';
import { TrekStore, type TrekSummary } from './data/treks';
import { loadBundledPack, type Pack, recordVerified } from './map/pack';
import { isNative } from './platform/files';

export type Loadable<T> =
  | { readonly status: 'loading' }
  | { readonly status: 'ready'; readonly value: T }
  | { readonly status: 'failed'; readonly message: string };

export const treks = signal<Loadable<readonly TrekSummary[]>>({ status: 'loading' });
export const pack = signal<Loadable<Pack>>({ status: 'loading' });
export const notice = signal<{ readonly kind: 'info' | 'error'; readonly text: string } | null>(
  null,
);

/** Kept here because an import goes on when its screen is left. */
export const importing = signal(false);

const messageOf = (error: unknown): string =>
  error instanceof Error ? error.message : String(error);

async function openDatabase(): Promise<Database> {
  const db = isNative()
    ? await (await import('./data/sqlite-native')).openNativeDatabase()
    : await (await import('./data/sqlite-web')).openWebDatabase();
  await migrate(db);
  return db;
}

const database = openDatabase();
const store = database.then((db) => new TrekStore(db));

const EXAMPLE = 'trento-loop.gpx';

async function addExample(trekStore: TrekStore): Promise<void> {
  if (await trekStore.wasSeeded()) return;
  const response = await fetch(`examples/${EXAMPLE}`);
  if (!response.ok) return;
  const bytes = new Uint8Array(await response.arrayBuffer());
  await trekStore.importGpx(bytes, EXAMPLE, 'example');
  await trekStore.markSeeded();
}

const refresh = async (): Promise<void> => {
  treks.value = { status: 'ready', value: await (await store).list() };
};

export async function start(): Promise<void> {
  const loadTreks = async () => {
    try {
      await addExample(await store);
      await refresh();
    } catch (error) {
      treks.value = { status: 'failed', message: messageOf(error) };
    }
  };
  const loadPack = async () => {
    try {
      pack.value = { status: 'ready', value: await loadBundledPack() };
    } catch (error) {
      pack.value = { status: 'failed', message: messageOf(error) };
      return;
    }
    // The map works without this record, so a storage problem is reported by loadTreks alone.
    await database.then(
      (db) => {
        if (pack.value.status === 'ready') return recordVerified(db, pack.value.value);
      },
      () => {},
    );
  };
  await Promise.all([loadTreks(), loadPack()]);
}

export const loadTrek = async (id: string) => (await store).load(id);

/** Returns the trek to open, or null after telling the user what is wrong with the file. */
export async function importFile(file: File): Promise<string | null> {
  importing.value = true;
  try {
    if (file.size > MAX_GPX_BYTES) {
      throw new RouteError(`file is larger than the ${MAX_GPX_BYTES / 1024 ** 2} MB limit`);
    }
    const bytes = new Uint8Array(await file.arrayBuffer());
    const { id, alreadySaved } = await (await store).importGpx(bytes, file.name);
    if (alreadySaved) notice.value = { kind: 'info', text: 'You already have this trek.' };
    await refresh();
    // Asks the browser not to clear saved treks when the disk fills up.
    if (!isNative()) void navigator.storage?.persist?.();
    return id;
  } catch (error) {
    if (!(error instanceof RouteError)) console.error(error);
    notice.value = { kind: 'error', text: `Could not import ${file.name}: ${messageOf(error)}.` };
    return null;
  } finally {
    importing.value = false;
  }
}

export async function deleteTrek(id: string): Promise<boolean> {
  try {
    await (await store).remove(id);
    await refresh();
    return true;
  } catch (error) {
    notice.value = { kind: 'error', text: `Could not delete the trek: ${messageOf(error)}` };
    return false;
  }
}
