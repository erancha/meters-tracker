/**
 * The file names of the photos sent from this page, by the key the server stored each under.
 * The server never learns a photo's file name, so a name lives only for the page's life: a
 * photo from an earlier visit, or sent from another device, has none.
 */
const names = new Map<string, string>();

export const rememberPhotoName = (imageKey: string, name: string) => names.set(imageKey, name);

export const photoName = (imageKey: string): string | undefined => names.get(imageKey);
