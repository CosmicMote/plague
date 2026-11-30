<script lang="ts">
  import { theme } from "../lib/stores/theme.svelte";

  const next = $derived(theme.current === "dark" ? "light" : "dark");
</script>

<button type="button" class="theme" onclick={() => theme.toggle()} aria-label={`Switch to ${next} mode`} title={`Switch to ${next} mode`}>
  {theme.current === "dark" ? "☀︎" : "☾"}
</button>

<style>
  .theme {
    min-width: 2rem;
    line-height: 1.2;
  }
</style>
