<script lang="ts">
  import { request } from "./network";
  let { id }: { id: string } = $props();
  async function pair(pool: string) {
    if (!/^[a-f0-9]{64}$/.test(pool)) return "Доля пула";
    const data = await request("/liquidity_pools/" + pool);
    return data.reserves
      .map((r: { asset: string }) =>
        r.asset === "native" ? "XLM" : r.asset.split(":")[0],
      )
      .join(" / ");
  }
</script>

{#await pair(id)}Доля пула{:then name}{name}{:catch}Доля пула{/await}
