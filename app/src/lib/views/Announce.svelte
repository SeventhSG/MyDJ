<script lang="ts">
  // Announcements: write something, then say it now or pick when it plays. Scheduled ones are
  // listed with when they play next; song intros name the next song between songs.
  import { OWN_VOICE } from "../platform";
  import { app } from "../state.svelte";
  import { TOKENS, describe, today, type AnnounceWhen, type Announcement } from "../announce.svelte";
  import { voiceShort } from "../voices";
  import TrashIcon from "phosphor-svelte/lib/TrashIcon";
  import PlayIcon from "phosphor-svelte/lib/PlayIcon";
  import PencilSimpleIcon from "phosphor-svelte/lib/PencilSimpleIcon";

  type Kind = "now" | AnnounceWhen["kind"];
  const KINDS: { id: Kind; label: string }[] = [
    { id: "now", label: "Now" },
    { id: "next", label: "Next song" },
    { id: "songs", label: "Every few songs" },
    { id: "every", label: "Every few minutes" },
    { id: "at", label: "At a time" },
  ];

  let text = $state("");
  let kind = $state<Kind>("now");
  let everySongs = $state(3);
  let everyMin = $state(15);
  let atTime = $state(nextHour());
  let atDate = $state(today());
  let daily = $state(false);
  let editing = $state<string | null>(null);
  let busy = $state(false);
  let error = $state("");
  let area: HTMLTextAreaElement | undefined = $state();

  // Hints like "in 4 min" are worked out from the clock: redraw them once a second.
  let tick = $state(0);
  $effect(() => {
    const id = setInterval(() => tick++, 1000);
    return () => clearInterval(id);
  });

  function nextHour(): string {
    const d = new Date();
    d.setHours(d.getHours() + 1, 0, 0, 0);
    return `${String(d.getHours()).padStart(2, "0")}:00`;
  }

  const voice = $derived(
    app.settings.ttsProvider === "edge" ? voiceShort(app.settings.ttsVoiceEdge)
      : app.settings.ttsProvider === "windows" ? OWN_VOICE
      : app.settings.ttsVoice || "the provider's default voice",
  );
  const list = $derived(app.settings.announcements);
  const when = $derived.by((): AnnounceWhen | null => {
    switch (kind) {
      case "next": return { kind: "next" };
      case "songs": return { kind: "songs", every: Math.max(1, Math.round(everySongs) || 1) };
      case "every": return { kind: "every", minutes: Math.max(1, Math.round(everyMin) || 1) };
      case "at": return { kind: "at", time: atTime, date: atDate, daily };
      default: return null;
    }
  });
  // A one-time clock announcement in the past would never play: say so before it is saved.
  const inPast = $derived.by(() => {
    void tick;
    if (kind !== "at" || daily) return false;
    const [h, m] = atTime.split(":").map(Number);
    const [y, mo, d] = atDate.split("-").map(Number);
    return new Date(y, mo - 1, d, h, m).getTime() < Date.now();
  });

  // In December, one tap sets up the New Year's announcement at midnight.
  const nyYear = $derived.by(() => {
    void tick;
    const d = new Date();
    return d.getMonth() === 11 ? d.getFullYear() + 1 : null;
  });
  function newYearPreset() {
    if (!nyYear) return;
    editing = null;
    text = `Happy New Year, everyone! Welcome to ${nyYear}.`;
    kind = "at";
    atTime = "00:00";
    atDate = `${nyYear}-01-01`;
    daily = false;
    area?.focus();
  }

  function insert(token: string) {
    const el = area;
    const at = el ? el.selectionStart : text.length;
    const end = el ? el.selectionEnd : text.length;
    const pad = at > 0 && !/\s$/.test(text.slice(0, at)) ? " " : "";
    text = (text.slice(0, at) + pad + token + text.slice(end)).slice(0, 400);
    queueMicrotask(() => {
      el?.focus();
      const p = at + pad.length + token.length;
      el?.setSelectionRange(p, p);
    });
  }

  async function sayNow(t = text) {
    if (!t.trim()) return;
    busy = true;
    error = "";
    try {
      await app.announcer.sayNow(t);
    } catch (e) {
      error = String(e);
    }
    busy = false;
  }

  function save() {
    if (!text.trim() || !when) return;
    error = "";
    if (editing) {
      const a = app.settings.announcements.find((x) => x.id === editing);
      if (a) Object.assign(a, { text: text.trim(), when, on: true, missed: false, last: 0 });
    } else {
      app.settings.announcements = [
        ...app.settings.announcements,
        { id: crypto.randomUUID(), text: text.trim(), when, on: true, last: 0 },
      ];
    }
    app.save();
    reset();
  }

  function reset() {
    editing = null;
    text = "";
    kind = "now";
    error = "";
  }

  function edit(a: Announcement) {
    editing = a.id;
    text = a.text;
    kind = a.when.kind;
    if (a.when.kind === "songs") everySongs = a.when.every;
    if (a.when.kind === "every") everyMin = a.when.minutes;
    if (a.when.kind === "at") {
      atTime = a.when.time;
      atDate = a.when.date;
      daily = a.when.daily;
    }
    area?.focus();
  }

  function toggle(a: Announcement) {
    a.on = !a.on;
    if (a.on) {
      a.missed = false;
      // Switching a played one-time announcement back on means: play it again.
      if (a.when.kind === "next" || (a.when.kind === "at" && !a.when.daily)) a.last = 0;
    }
    app.save();
  }

  function remove(id: string) {
    app.settings.announcements = app.settings.announcements.filter((x) => x.id !== id);
    if (editing === id) reset();
    app.save();
  }

  function setIntro(patch: Partial<typeof app.settings.intro>) {
    app.settings.intro = { ...app.settings.intro, ...patch };
    app.save();
  }

  // `_tick` only makes the hint redraw each second.
  const hint = (a: Announcement, _tick: number) => app.announcer.hint(a);
  const time = (ms: number) => new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
</script>

<section class="ann">
  <div class="head">
    <h1 class="h1">Announcements</h1>
    <p class="muted">Spoken over the music, with the music turned down under the voice.</p>
    <button class="voice" onclick={() => (app.view = "settings")} title="Change the voice in Settings">
      <span class="silk">Voice</span><span class="v">{voice}</span><span class="chg">Change</span>
    </button>
  </div>

  <div class="cols">
    <div class="stack">
    <div class="panel compose">
      <div class="phead"><span class="ptitle">{editing ? "Edit announcement" : "New announcement"}</span></div>
      <div class="pbody form">
      <label class="field">
        <span class="label">What to say</span>
        <textarea bind:this={area} class="input ta" rows="3" maxlength="400" bind:value={text}
          placeholder={"Happy New Year, everyone. Here is {next}."}></textarea>
      </label>
      <div class="tokens">
        <span class="label">Add</span>
        {#each TOKENS as t}<button class="chip" onclick={() => insert(t.token)}>{t.label}</button>{/each}
        {#if nyYear}<button class="chip ny" onclick={newYearPreset}>New Year at midnight</button>{/if}
        <span class="count mono muted">{text.length}/400</span>
      </div>

      <div class="field">
        <span class="label">When</span>
        <div class="seg">
          {#each KINDS as k}
            <button class:on={kind === k.id} onclick={() => (kind = k.id)}>{k.label}</button>
          {/each}
        </div>
      </div>

      {#if kind === "songs"}
        <label class="inline">Every <input class="input num" type="number" min="1" max="50" bind:value={everySongs} /> songs, as the next one comes in</label>
      {:else if kind === "every"}
        <label class="inline">Every <input class="input num" type="number" min="1" max="240" bind:value={everyMin} /> minutes while a set plays</label>
      {:else if kind === "at"}
        <div class="inline">
          <input class="input" type="time" bind:value={atTime} aria-label="Time" />
          {#if !daily}<input class="input" type="date" bind:value={atDate} aria-label="Date" />{/if}
          <label class="check"><input type="checkbox" bind:checked={daily} /> Every day</label>
        </div>
        {#if inPast}<p class="small err">That time has passed. Pick a later one.</p>{/if}
      {:else if kind === "next"}
        <p class="small muted">Said once, as the next song comes in.</p>
      {/if}

      <div class="row">
        {#if kind === "now"}
          <button class="btn primary" disabled={!text.trim() || busy} onclick={() => sayNow()}>{busy ? "Speaking" : "Say it now"}</button>
        {:else}
          <button class="btn primary" disabled={!text.trim() || inPast} onclick={save}>{editing ? "Save changes" : "Schedule"}</button>
          <button class="btn ghost" disabled={!text.trim() || busy} onclick={() => sayNow()}>{busy ? "Speaking" : "Try it now"}</button>
        {/if}
        {#if editing}<button class="btn ghost" onclick={reset}>Cancel</button>{/if}
      </div>
      {#if error}<p class="small err">{error}</p>{/if}
      </div>
    </div>

      <div class="panel intro">
        <div class="phead">
          <span class="ptitle">Song intros</span>
          <label class="switch ih">
            <input type="checkbox" checked={app.settings.intro.on} onchange={(e) => setIntro({ on: (e.currentTarget as HTMLInputElement).checked })} />
            <span class="tg"></span><span>{app.settings.intro.on ? "On" : "Off"}</span>
          </label>
        </div>
        <div class="pbody form">
        <p class="small muted">MyDJ names the next song as it comes in.</p>
        <div class="inline">
          <input class="input grow" maxlength="200" value={app.settings.intro.text} aria-label="Song intro text"
            onchange={(e) => setIntro({ text: (e.currentTarget as HTMLInputElement).value.trim() || "Up next, {next}." })} />
          <select class="input" value={app.settings.intro.every} aria-label="How often"
            onchange={(e) => setIntro({ every: +(e.currentTarget as HTMLSelectElement).value })}>
            {#each [1, 2, 3, 4, 5, 8] as n}<option value={n}>{n === 1 ? "Every song" : `Every ${n} songs`}</option>{/each}
          </select>
        </div>
        </div>
      </div>
    </div>

    <div class="stack">
    <div class="panel">
      <div class="phead"><span class="ptitle">Scheduled</span><span class="pmeta">{list.length || ""}</span></div>
      <div class="pbody">
      {#if list.length === 0}
        <p class="empty muted">Nothing scheduled. Write something, pick when, and press Schedule.</p>
      {:else}
        <ul class="items">
          {#each list as a (a.id)}
            <li class="item" class:off={!a.on} class:editing={editing === a.id}>
              <div class="body">
                <p class="text">{a.text}</p>
                <p class="small muted">{describe(a.when)}<span class="sep">,</span>
                  <span class:err={a.missed}>{hint(a, tick)}</span></p>
              </div>
              <div class="acts">
                <label class="switch sm" title={a.on ? "On" : "Off"}>
                  <input type="checkbox" checked={a.on} onchange={() => toggle(a)} aria-label="On" />
                  <span class="tg"></span>
                </label>
                <button class="icon" onclick={() => sayNow(a.text)} disabled={busy} aria-label="Say it now" title="Say it now"><PlayIcon size={15} /></button>
                <button class="icon" onclick={() => edit(a)} aria-label="Edit" title="Edit"><PencilSimpleIcon size={15} /></button>
                <button class="icon" onclick={() => remove(a.id)} aria-label="Delete" title="Delete"><TrashIcon size={15} /></button>
              </div>
            </li>
          {/each}
        </ul>
      {/if}

      </div>
    </div>
    <div class="panel">
      <div class="phead"><span class="ptitle">Said this session</span><span class="pmeta">{app.announcer.log.length || ""}</span></div>
      <div class="pbody">
      {#if app.announcer.log.length === 0}
        <p class="empty muted">Nothing said yet.</p>
      {:else}
        <ul class="log">
          {#each app.announcer.log as s}
            <li>
              <span class="mono muted">{time(s.at)}</span>
              <span class="lt">{s.text}{#if s.error}<span class="err"> Not said: {s.error}</span>{/if}</span>
              <span class="muted src">{s.source}</span>
            </li>
          {/each}
        </ul>
      {/if}
      </div>
    </div>
    </div>
  </div>
</section>

<style>
  .ann { flex: 1; min-height: 0; overflow: auto; padding: 24px 32px 48px; display: grid; align-content: start; gap: 20px; }
  .head { display: grid; grid-template-columns: minmax(0, 1fr) auto; grid-template-rows: auto auto; column-gap: 24px; align-items: end; max-width: 1240px; }
  .head p { margin: 6px 0 0; grid-column: 1; }
  .voice { grid-column: 2; grid-row: 1 / 3; align-self: end; display: flex; align-items: center; gap: 10px; height: 32px; padding: 0 12px; border-radius: var(--radius-sm); border: 1px solid var(--line-hi); background: var(--raise); font-size: 13px; }
  .voice .v { color: var(--text); }
  .voice .chg { color: var(--muted); font-size: 12px; }
  .voice:hover .chg { color: var(--text); }
  .cols { display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr); gap: 16px; align-items: start; max-width: 1240px; }
  @media (max-width: 1050px) { .cols { grid-template-columns: minmax(0, 1fr); } }
  @media (max-width: 640px), (max-height: 500px) {
    .ann { padding: 16px 12px 32px; gap: 14px; }
    .head { grid-template-columns: minmax(0, 1fr); row-gap: 10px; }
    .head p { grid-column: 1; }
    .voice { grid-column: 1; grid-row: auto; justify-self: stretch; height: auto; min-height: 36px; padding: 6px 12px; }
    .voice .v { flex: 1; min-width: 0; }
    .grow { min-width: 0; flex-basis: 100%; }
    .seg { width: auto; }
    .form, .field { grid-template-columns: minmax(0, 1fr); min-width: 0; }
    .ta { width: 100%; box-sizing: border-box; }
  }
  .stack { display: grid; gap: 16px; align-content: start; min-width: 0; }
  .form { display: grid; gap: 14px; }
  .field { display: grid; gap: 6px; }
  .ta { min-height: 96px; font: inherit; }
  .tokens { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .tokens .label { margin-right: 4px; }
  button.chip { border: 0; height: 24px; cursor: pointer; transition: color 120ms var(--ease-out), box-shadow 120ms var(--ease-out); }
  button.chip:hover { color: var(--text); box-shadow: inset 0 0 0 1px var(--line-hi); }
  .chip.ny { margin-left: 8px; color: var(--accent); box-shadow: inset 0 0 0 1px color-mix(in oklab, var(--accent) 45%, var(--line)); }
  .count { margin-left: auto; font-size: 11px; }
  .seg { flex-wrap: wrap; width: max-content; max-width: 100%; }
  .inline { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 13px; color: var(--text-2); }
  .num { width: 72px; }
  .grow { flex: 1; min-width: 200px; }
  .check { display: inline-flex; gap: 8px; align-items: center; }
  .row { display: flex; gap: 8px; flex-wrap: wrap; padding-top: 2px; }
  .ih { margin-left: auto; font-size: 12px; }
  .small { font-size: 12px; margin: 0; }
  .err { color: var(--danger); }
  .empty { margin: 0; font-size: 12px; }
  .items, .log { list-style: none; margin: 0; padding: 0; display: grid; }
  .item { display: flex; gap: 12px; align-items: center; padding: 10px 0; border-bottom: 1px solid var(--line); }
  .item:first-child { padding-top: 0; }
  .item:last-child { border-bottom: 0; padding-bottom: 0; }
  .item.off .text { color: var(--muted); }
  .item.editing { box-shadow: inset 2px 0 0 var(--accent); padding-left: 10px; }
  .body { flex: 1; min-width: 0; display: grid; gap: 4px; }
  .text { margin: 0; font-size: 13px; color: var(--text); overflow-wrap: anywhere; }
  .sep { margin-right: 4px; }
  .acts { display: flex; align-items: center; gap: 2px; flex: none; }
  .acts .switch { margin-right: 6px; }
  .icon { width: 28px; height: 28px; display: grid; place-items: center; border: 1px solid transparent; border-radius: var(--radius-sm); background: none; color: var(--muted); }
  .icon:hover:not(:disabled) { color: var(--text); background: var(--raise); border-color: var(--line); }
  .log li { display: grid; grid-template-columns: 48px minmax(0, 1fr) auto; gap: 12px; padding: 6px 0; font-size: 12px; border-bottom: 1px solid var(--line); }
  .log li:last-child { border-bottom: 0; }
  .lt { color: var(--text-2); overflow-wrap: anywhere; }
  .src { font-size: 11px; }
</style>
