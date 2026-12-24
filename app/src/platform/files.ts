import { Capacitor } from '@capacitor/core';
import { Directory, Encoding, Filesystem } from '@capacitor/filesystem';
import { Share } from '@capacitor/share';

export const isNative = (): boolean => Capacitor.isNativePlatform();

/** A file name every platform accepts, whatever the trek is called. */
export function fileNameFor(name: string, extension: string): string {
  const base = name
    .normalize('NFKD')
    .replace(/[^\p{Letter}\p{Number}]+/gu, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 60);
  return `${base || 'trek'}.${extension}`;
}

/** Downloads in a browser. On Android, opens the share sheet, which can also save to a folder. */
export async function saveTextFile(name: string, text: string, mimeType: string): Promise<void> {
  if (isNative()) {
    const { uri } = await Filesystem.writeFile({
      path: `export/${name}`,
      data: text,
      directory: Directory.Cache,
      encoding: Encoding.UTF8,
      recursive: true,
    });
    await Share.share({ title: name, files: [uri] }).catch((error: unknown) => {
      // Closing the share sheet is reported as an error.
      if (!/cancel/i.test(String(error))) throw error;
    });
    return;
  }
  const url = URL.createObjectURL(new Blob([text], { type: mimeType }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
