// Reads the day a photo was taken from its EXIF metadata, before downscale re-encodes the photo
// and drops it, so a reading is dated the day its photo was taken rather than the day it is sent.

// A phone's EXIF segment sits at the start of the file, well within this many bytes.
const HEAD_BYTES = 256 * 1024;
const EXIF_IFD_POINTER = 0x8769;
const DATE_TIME_ORIGINAL = 0x9003;
const DATE_TIME = 0x0132;

/** The YYYY-MM-DD day the photo's EXIF says it was taken, else the day it was last changed;
 *  null for a photo that is no JPEG or names no valid day. */
export async function takenOn(file: File): Promise<string | null> {
  const view = new DataView(await file.slice(0, HEAD_BYTES).arrayBuffer());
  const tiff = exifStart(view);
  if (tiff === null) return null;
  try {
    return dayOf(readDate(view, tiff));
  } catch {
    // A truncated or malformed segment reads past the slice; such a photo names no day.
    return null;
  }
}

/** The offset of the TIFF header inside the JPEG's EXIF segment, or null when there is none. */
function exifStart(view: DataView): number | null {
  if (view.byteLength < 4 || view.getUint16(0) !== 0xffd8) return null;
  let at = 2;
  while (at + 4 <= view.byteLength && view.getUint8(at) === 0xff) {
    const marker = view.getUint8(at + 1);
    const length = view.getUint16(at + 2);
    if (marker === 0xe1 && at + 10 <= view.byteLength && view.getUint32(at + 4) === 0x45786966) {
      return at + 10;
    }
    if (marker === 0xda) return null;
    at += 2 + length;
  }
  return null;
}

function readDate(view: DataView, tiff: number): string | null {
  const little = view.getUint16(tiff) === 0x4949;
  const u16 = (at: number) => view.getUint16(at, little);
  const u32 = (at: number) => view.getUint32(at, little);
  const entries = (ifd: number) =>
    Array.from({ length: u16(tiff + ifd) }, (_, i) => tiff + ifd + 2 + i * 12);
  const ascii = (entry: number) => {
    const count = u32(entry + 4);
    const start = count > 4 ? tiff + u32(entry + 8) : entry + 8;
    const bytes = Array.from({ length: count - 1 }, (_, i) => view.getUint8(start + i));
    return String.fromCharCode(...bytes);
  };
  const ifd0 = entries(u32(tiff + 4));
  const exifPointer = ifd0.find((entry) => u16(entry) === EXIF_IFD_POINTER);
  const original = exifPointer === undefined
    ? undefined
    : entries(u32(exifPointer + 8)).find((entry) => u16(entry) === DATE_TIME_ORIGINAL);
  if (original !== undefined) return ascii(original);
  const changed = ifd0.find((entry) => u16(entry) === DATE_TIME);
  return changed === undefined ? null : ascii(changed);
}

/** "YYYY:MM:DD HH:MM:SS" as the YYYY-MM-DD day, or null when it is no real day. */
function dayOf(stamp: string | null): string | null {
  const match = stamp === null ? null : /^(\d{4}):(\d{2}):(\d{2})/.exec(stamp);
  if (match === null) return null;
  const day = `${match[1]}-${match[2]}-${match[3]}`;
  const parsed = new Date(`${day}T00:00:00Z`);
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().startsWith(day) ? day : null;
}
