/**
 * Drives the installed APK on an emulator or phone with the radios off:
 *
 *   npm run test:android
 *
 * It clears the app's data first, so do not point it at a phone whose treks matter.
 */
import assert from 'node:assert/strict';
import { writeFileSync } from 'node:fs';
import { type AndroidDevice, _android as android, expect, type Page } from '@playwright/test';

const APP = 'io.github.xandie985.trailhead';
const GPX = `<gpx><trk><name>Airplane walk</name><trkseg>
  <trkpt lat="46.07" lon="11.17"><ele>600</ele></trkpt>
  <trkpt lat="46.08" lon="11.17"><ele>700</ele></trkpt>
</trkseg></trk></gpx>`;

const shell = async (device: AndroidDevice, command: string): Promise<string> =>
  (await device.shell(command)).toString().trim();

async function launch(device: AndroidDevice): Promise<Page> {
  await shell(device, `am force-stop ${APP}`);
  await shell(device, `am start -W -n ${APP}/.MainActivity`);
  const webView = await device.webView({ pkg: APP }, { timeout: 60_000 });
  return webView.page();
}

const [device] = await android.devices();
assert(device, 'no Android device or emulator is connected');
device.setDefaultTimeout(60_000);
const slow = { timeout: 60_000 };
try {
  await shell(device, `pm clear ${APP}`);
  await shell(device, 'cmd connectivity airplane-mode enable');
  // The WebView cannot tell: without a permission the app does not need, it always says "online".
  await expect
    .poll(() => shell(device, 'dumpsys connectivity | grep "Active default network"'), slow)
    .toBe('Active default network: none');

  let page = await launch(device);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(String(error)));

  await page.getByRole('link', { name: /Trento loop/ }).click(slow);
  await expect(page.locator('.stats')).toContainText('3.5 km', slow);
  await expect(page.locator('.map canvas')).toBeVisible(slow);
  await expect(page.locator('.map-note')).toHaveCount(0);
  await page.waitForTimeout(5000);
  writeFileSync('test-results/android-trek.png', await device.screenshot());

  await shell(device, 'input keyevent KEYCODE_BACK');
  await expect(page.getByRole('heading', { name: 'Your treks' })).toBeVisible(slow);
  // The system file picker cannot be driven here, so the file is handed to the same input.
  await page.getByTestId('gpx-input').evaluate((element, text) => {
    const transfer = new DataTransfer();
    transfer.items.add(new File([text], 'walk.gpx'));
    (element as HTMLInputElement).files = transfer.files;
    element.dispatchEvent(new Event('change', { bubbles: true }));
  }, GPX);
  await expect(page.getByRole('heading', { name: 'Airplane walk' })).toBeVisible(slow);
  await expect(page.locator('.stats')).toContainText('1.1 km');

  page = await launch(device);
  await expect(page.getByRole('link', { name: /Airplane walk/ })).toBeVisible(slow);
  await page.getByRole('link', { name: 'Offline', exact: true }).click();
  await expect(page.locator('.status-ok')).toHaveCount(3, slow);
  writeFileSync('test-results/android-offline.png', await device.screenshot());

  assert.deepEqual(errors, []);
  console.log('Passed: map, import and stored treks work in airplane mode.');
} catch (error) {
  writeFileSync('test-results/android-failure.png', await device.screenshot());
  throw error;
} finally {
  await shell(device, 'cmd connectivity airplane-mode disable');
  await device.close();
}
