import { readFileSync } from 'node:fs';
import { test as base, expect, type Locator, type Page } from '@playwright/test';

/** Every test also fails on a page error, or on any request that leaves the app. */
const test = base.extend<{ guard: undefined }>({
  guard: [
    async ({ context }, use) => {
      const problems: string[] = [];
      context.on('request', (request) => {
        if (/^https?:/.test(request.url()) && new URL(request.url()).hostname !== 'localhost') {
          problems.push(`left the app: ${request.url()}`);
        }
      });
      context.on('weberror', (error) => problems.push(String(error.error())));
      context.on('console', (message) => {
        if (message.type() === 'error') problems.push(message.text());
      });
      await use(undefined);
      expect(problems).toEqual([]);
    },
    { auto: true },
  ],
});

const gpx = (name: string, points: [lat: number, lon: number, ele?: number][]) => ({
  name: `${name}.gpx`,
  mimeType: 'application/gpx+xml',
  buffer: Buffer.from(
    `<gpx><trk><name>${name}</name><trkseg>${points
      .map(([lat, lon, ele]) =>
        ele === undefined
          ? `<trkpt lat="${lat}" lon="${lon}"/>`
          : `<trkpt lat="${lat}" lon="${lon}"><ele>${ele}</ele></trkpt>`,
      )
      .join('')}</trkseg></trk></gpx>`,
  ),
});

const importFile = (page: Page, file: ReturnType<typeof gpx>) =>
  page.getByTestId('gpx-input').setInputFiles(file);

const openExample = async (page: Page) => {
  await page.goto('/');
  await page.getByRole('link', { name: /Trento loop/ }).click();
  await expect(page.getByRole('heading', { name: 'Trento loop' })).toBeVisible();
};

/** Number of clearly different colours in the element, sampled from a screenshot. */
async function coloursIn(page: Page, element: Locator): Promise<number> {
  const png = (await element.screenshot()).toString('base64');
  return page.evaluate(async (data) => {
    const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
    const image = await createImageBitmap(new Blob([bytes]));
    const canvas = new OffscreenCanvas(image.width, image.height);
    const context = canvas.getContext('2d')!;
    context.drawImage(image, 0, 0);
    const { data: pixels } = context.getImageData(0, 0, image.width, image.height);
    const seen = new Set<number>();
    for (let i = 0; i < pixels.length; i += 4) {
      seen.add(((pixels[i]! >> 4) << 8) | ((pixels[i + 1]! >> 4) << 4) | (pixels[i + 2]! >> 4));
    }
    return seen.size;
  }, png);
}

const expectMapDrawn = (page: Page) =>
  expect
    .poll(() => coloursIn(page, page.locator('.map canvas')), { timeout: 15_000 })
    .toBeGreaterThan(40);

const appIsStored = (page: Page) =>
  page.evaluate(async () => {
    await navigator.serviceWorker.ready;
  });

test('opens the example route with its statistics, places and map', async ({ page }) => {
  await openExample(page);
  const stats = page.locator('.stats');
  await expect(stats).toContainText('3.5 km');
  await expect(stats).toContainText('1 h 55');
  await expect(stats).toContainText('363 m');
  await expect(page.getByText('Celvet')).toBeVisible();
  await expect(page.locator('.map-note')).toHaveCount(0);
  await expectMapDrawn(page);
});

test('works with no signal after one visit: reopen, map, import, reload', async ({
  page,
  context,
}) => {
  await page.goto('/');
  await appIsStored(page);
  await context.setOffline(true);

  await page.reload();
  await openExample(page);
  await expectMapDrawn(page);

  await page.getByRole('link', { name: 'Treks' }).click();
  await importFile(
    page,
    gpx('Offline walk', [
      [46.07, 11.17, 600],
      [46.08, 11.17, 700],
    ]),
  );
  await expect(page.getByRole('heading', { name: 'Offline walk' })).toBeVisible();
  await expect(page.locator('.stats')).toContainText('1.1 km');
  await expect(page.locator('.stats')).toContainText('100 m');
  await expectMapDrawn(page);

  await page.reload();
  await expect(page.getByRole('heading', { name: 'Offline walk' })).toBeVisible();

  await page.getByRole('link', { name: 'Offline', exact: true }).click();
  await expect(page.locator('.status-ok')).toHaveCount(3);
});

test('says when a route has no heights and no offline map', async ({ page }) => {
  await page.goto('/');
  await importFile(
    page,
    gpx('Far away', [
      [10, 20],
      [10.1, 20],
    ]),
  );
  await expect(page.getByText(/No offline map for this area/)).toBeVisible();
  await expect(page.getByText(/No elevation data/)).toBeVisible();
  await expect(page.getByText('Climb', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('slider')).toHaveCount(0);
});

test('explains a file it cannot use and keeps the list', async ({ page }) => {
  await page.goto('/');
  await importFile(page, { ...gpx('x', []), buffer: Buffer.from('<kml/>') });
  await expect(page.getByRole('alert')).toContainText('file is not a GPX document');
  await expect(page.getByRole('link', { name: /Trento loop/ })).toBeVisible();
});

test('shows the position on the route from the keyboard', async ({ page }) => {
  await openExample(page);
  const slider = page.getByRole('slider', { name: 'Position along the route' });
  await slider.press('End');
  await expect(page.locator('.readout')).toHaveText(
    '3.5 km, 624 m high, 1 h 55 min from the start',
  );
});

test('opens a place on the map from the keyboard', async ({ page }) => {
  await openExample(page);
  await page.getByRole('button', { name: 'Celvet, peak' }).press('Enter');
  await expect(page.locator('.maplibregl-popup')).toHaveText('Celvet, peak');
});

test('stays on the screen someone moved to during an import', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('link', { name: /Trento loop/ })).toBeVisible();
  const line = Array.from({ length: 20_000 }, (_, i): [number, number, number] => [
    46 + i * 1e-5,
    11,
    500,
  ]);
  await importFile(page, gpx('Long walk', line));
  await page.getByRole('link', { name: 'About' }).click();
  await page.waitForTimeout(1500);
  await expect(page.getByRole('heading', { name: 'About Trailhead' })).toBeVisible();
  await page.getByRole('link', { name: 'Treks' }).click();
  await expect(page.getByRole('link', { name: /Long walk/ })).toBeVisible();
});

test('exports a GPX file that imports again', async ({ page }) => {
  await openExample(page);
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export GPX' }).click();
  const file = await download;
  expect(file.suggestedFilename()).toBe('Trento-loop.gpx');
  const buffer = readFileSync(await file.path());
  await page.goto('/#/');
  await importFile(page, { name: 'again.gpx', mimeType: 'application/gpx+xml', buffer });
  await expect(page.locator('.stats')).toContainText('3.5 km');
  await expect(page.getByText('Celvet')).toBeVisible();
});

test('deletes a trek for good, the example included', async ({ page }) => {
  await openExample(page);
  page.on('dialog', (dialog) => void dialog.accept());
  await page.getByRole('button', { name: 'Delete trek' }).click();
  await expect(page.getByText(/Nothing here yet/)).toBeVisible();
  await page.reload();
  await expect(page.getByText(/Nothing here yet/)).toBeVisible();
});

test('tells a second tab that the app is already open', async ({ page, context }) => {
  await page.goto('/');
  await expect(page.getByRole('link', { name: /Trento loop/ })).toBeVisible();
  const second = await context.newPage();
  await second.goto('/');
  await expect(second.getByRole('alert')).toContainText('already open in another tab');
});

test('fits the screen without sideways scrolling', async ({ page }) => {
  await openExample(page);
  for (const hash of ['', '#/', '#/offline', '#/about']) {
    if (hash) await page.goto(`/${hash}`);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow, hash || 'trek').toBeLessThanOrEqual(0);
  }
});
