import { texts } from "./texts";

// The animated walkthrough, published beside the app by deploy.sh --frontend.
const DEMO_PATH = "/demo.html";

/** The wa.me composer with the invite filled in, leaving only the pick of a contact or group.
 * An empty line separates the paragraphs. The page's own address sits right under the line that
 * says it is free, and the demo's under the line that announces it, so a reader who wants the
 * demo taps straight into it. Both are of whichever deployment sent the invite. */
export function whatsAppInviteUrl(): string {
  const { origin } = window.location;
  const message = [
    ...texts.inviteMessage.slice(0, -1),
    `${texts.inviteMessage.at(-1)} ${texts.inviteFree}\n${origin}`,
    `${texts.inviteDemo}\n${origin}${DEMO_PATH}`,
  ].join("\n\n");
  return `https://wa.me/?text=${encodeURIComponent(message)}`;
}
