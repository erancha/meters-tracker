import { describe, expect, it } from "vitest";
import { takenOn } from "./photoDate";

/** A JPEG holding only an EXIF segment: IFD0 with the given entries, and an Exif IFD with
 *  DateTimeOriginal when original is given. Little-endian, as most phones write it. */
function jpeg({ original, modified }: { original?: string; modified?: string }): File {
  const tiff: number[] = [];
  const u16 = (v: number) => tiff.push(v & 0xff, v >> 8);
  const u32 = (v: number) => { u16(v & 0xffff); u16(v >>> 16); };
  const ascii = (s: string) => [...s, "\0"].map((c) => c.charCodeAt(0));
  const ifd0Entries = (modified ? 1 : 0) + (original ? 1 : 0);
  const ifd0End = 8 + 2 + ifd0Entries * 12 + 4;
  const exifIfdEnd = ifd0End + (original ? 2 + 12 + 4 : 0);
  tiff.push(0x49, 0x49); u16(42); u32(8);
  u16(ifd0Entries);
  if (modified) { u16(0x0132); u16(2); u32(20); u32(exifIfdEnd + (original ? 20 : 0)); }
  if (original) { u16(0x8769); u16(4); u32(1); u32(ifd0End); }
  u32(0);
  if (original) { u16(1); u16(0x9003); u16(2); u32(20); u32(exifIfdEnd); u32(0); }
  if (original) tiff.push(...ascii(original));
  if (modified) tiff.push(...ascii(modified));
  const exif = [..."Exif\0\0"].map((c) => c.charCodeAt(0)).concat(tiff);
  const length = exif.length + 2;
  const bytes = [0xff, 0xd8, 0xff, 0xe1, length >> 8, length & 0xff, ...exif, 0xff, 0xd9];
  return new File([new Uint8Array(bytes)], "meter.jpg", { type: "image/jpeg" });
}

describe("takenOn", () => {
  it("reads the day the photo was taken", async () => {
    expect(await takenOn(jpeg({ original: "2026:12:03 13:17:21" }))).toBe("2026-12-03");
  });

  it("prefers the day taken to the day last changed", async () => {
    const file = jpeg({ original: "2026:12:03 13:17:21", modified: "2026:12:05 09:00:00" });
    expect(await takenOn(file)).toBe("2026-12-03");
  });

  it("falls back to the day last changed", async () => {
    expect(await takenOn(jpeg({ modified: "2026:12:05 09:00:00" }))).toBe("2026-12-05");
  });

  it("names no day for a photo with no date or no EXIF", async () => {
    expect(await takenOn(jpeg({}))).toBeNull();
    expect(await takenOn(new File(["not a jpeg"], "a.png", { type: "image/png" }))).toBeNull();
  });

  it("names no day for a malformed date", async () => {
    expect(await takenOn(jpeg({ original: "0000:00:00 00:00:00" }))).toBeNull();
  });
});
