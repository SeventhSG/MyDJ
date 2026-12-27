// The words that differ between Windows and a Mac. The phone app shows its PC's settings, so it
// keeps the general ones.
import { onPhone } from "./phone.svelte";

export const isMac = !onPhone && /Macintosh/.test(navigator.userAgent);
export const OWN_VOICE = isMac ? "Mac voice" : "Windows voice";
export const KEY_STORE = isMac ? "the Mac's Keychain" : "Windows Credential Manager";
