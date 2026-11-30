<script lang="ts">
  // Small "ⓘ" icon that shows a glossary popup on hover or keyboard focus.
  // The popup is position: fixed so the scrolling side panel can't clip it.

  export interface Term {
    term: string;
    def: string;
  }

  interface Props {
    terms: Term[];
    label?: string; // accessible name for the icon
  }

  let { terms, label = "Definitions" }: Props = $props();

  const WIDTH = 300;
  const id = `infotip-${Math.random().toString(36).slice(2, 9)}`;
  let btn: HTMLButtonElement;
  let pos = $state<{ left: number; top: number } | null>(null);

  function show() {
    const r = btn.getBoundingClientRect();
    const left = Math.max(8, Math.min(r.left, window.innerWidth - WIDTH - 8));
    pos = { left, top: r.bottom + 4 };
  }
  function hide() {
    pos = null;
  }
  function onKey(e: KeyboardEvent) {
    if (e.key === "Escape") hide();
  }

  // Hide on any scroll so the fixed popup doesn't detach from its icon.
  $effect(() => {
    if (!pos) return;
    window.addEventListener("scroll", hide, true);
    return () => window.removeEventListener("scroll", hide, true);
  });
</script>

<span class="infotip" role="presentation" onmouseenter={show} onmouseleave={hide}>
  <button
    bind:this={btn}
    type="button"
    class="icon"
    aria-label={label}
    aria-describedby={pos ? id : undefined}
    onfocus={show}
    onblur={hide}
    onkeydown={onKey}>ⓘ</button
  >
  {#if pos}
    <div {id} class="pop" role="tooltip" style:left="{pos.left}px" style:top="{pos.top}px" style:width="{WIDTH}px">
      <dl>
        {#each terms as t (t.term)}
          <dt>{t.term}</dt>
          <dd>{t.def}</dd>
        {/each}
      </dl>
    </div>
  {/if}
</span>

<style>
  .infotip {
    display: inline-block;
    vertical-align: baseline;
  }
  .icon {
    border: none;
    background: none;
    padding: 0 0.15rem;
    margin-left: 0.15rem;
    font-size: 0.9rem;
    line-height: 1;
    color: var(--muted);
    cursor: help;
  }
  .icon:hover,
  .icon:focus-visible {
    color: var(--accent);
  }
  .pop {
    position: fixed;
    z-index: 1000;
    background: var(--panel-strong);
    border: 1px solid var(--border);
    border-radius: 4px;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.15);
    padding: 0.4rem 0.55rem;
    font-size: 0.78rem;
    font-weight: normal;
    line-height: 1.35;
    pointer-events: none;
  }
  dl {
    margin: 0;
  }
  dt {
    font-weight: 600;
  }
  dt:not(:first-child) {
    margin-top: 0.3rem;
  }
  dd {
    margin: 0;
    color: var(--muted);
  }
</style>
