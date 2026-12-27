// Android's back gesture: closes what is open on top, before it leaves the app. The Android app
// asks window.mydjBack() first (MainActivity.onBackPressed).
const open: (() => void)[] = [];

/** Something that back should close. Returns the undo, for when it closes by itself. */
export function onBack(close: () => void): () => void {
  open.push(close);
  return () => { const i = open.lastIndexOf(close); if (i >= 0) open.splice(i, 1); };
}

/** True when back had something to close. */
export function goBack(): boolean {
  const top = open[open.length - 1];
  top?.();
  return !!top;
}
