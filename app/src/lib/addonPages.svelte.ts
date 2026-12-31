// The numbers addons put on the Addons tab, such as requests that wait for an answer.
import { addons, onAddonBadge } from "./engine";

class AddonBadges {
  by = $state<Record<string, number>>({});
  total = $derived(Object.values(this.by).reduce((a, b) => a + b, 0));

  async start() {
    await onAddonBadge((id, n) => { this.by[id] = n; });
    this.take((await addons.state().catch(() => null))?.addons ?? []);
  }

  /** The whole truth from the core: an addon that was turned off or stopped has no number. */
  take(list: { id: string; badge: number }[]) {
    this.by = Object.fromEntries(list.map((a) => [a.id, a.badge]));
  }
}

export const badges = new AddonBadges();
