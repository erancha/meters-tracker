/**
 * Tells whether this browser is opening the landing page for the first time, which decides the
 * order of the page's flashes. The fact lives in localStorage, so each device and browser has its
 * own first visit.
 */

const VISITED_KEY = "landing-visited";

/** Reads whether the storage holds no earlier visit, and records this one. */
export function recordVisit(storage: Storage): boolean {
  const first = storage.getItem(VISITED_KEY) === null;
  storage.setItem(VISITED_KEY, "1");
  return first;
}

// Decided once per page load, so a remount of the landing page (React's development double
// render, a sign-out) does not turn a first visit into a later one.
let pageLoad: { first: boolean } | undefined;

/**
 * Whether this page load is the browser's first visit. A browser that blocks site storage throws
 * a DOMException on access; every visit of its is a first one.
 */
export function isFirstLandingVisit(): boolean {
  if (pageLoad === undefined) {
    let first = true;
    try {
      first = recordVisit(window.localStorage);
    } catch (error) {
      if (!(error instanceof DOMException)) throw error;
    }
    pageLoad = { first };
  }
  return pageLoad.first;
}
