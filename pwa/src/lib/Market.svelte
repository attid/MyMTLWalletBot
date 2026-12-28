<script lang="ts">
  import { request } from "./network";
  import { parseAsset } from "./assets";
  import { units } from "./domain";
  import { ratio, orderProceeds, amountText } from "./orders";
  let {
    sell,
    buy,
    amount,
    price = $bindable(),
  }: { sell: string; buy: string; amount: string; price: string } = $props();
  const code = (id: string) => (id === "native" ? "XLM" : id.split(":")[0]);
  function proceeds() {
    try {
      return amountText(
        orderProceeds(units(amount.trim().replace(",", ".")), ratio(price)),
      );
    } catch {
      return "";
    }
  }
  let shown = $state(false);
  async function book(base: string, counter: string) {
    const params = new URLSearchParams({ limit: "10" });
    for (const [side, id] of [
      ["selling", base],
      ["buying", counter],
    ]) {
      const asset = parseAsset(id);
      params.set(side + "_asset_type", asset.getAssetType());
      if (!asset.isNative()) {
        params.set(side + "_asset_code", asset.code);
        params.set(side + "_asset_issuer", asset.issuer!);
      }
    }
    const data = await request("/order_book?" + params);
    return ["asks", "bids"].map((side) => ({
      label: side === "asks" ? "Продажа" : "Покупка",
      currency: code(side === "asks" ? base : counter),
      rows: data[side].map(
        (r: { price_r: { n: number; d: number }; amount: string }) => {
          const exact = r.price_r.n + "/" + r.price_r.d;
          const { n, d } = ratio(exact);
          units(r.amount);
          return { exact, display: (n / d).toPrecision(8), amount: r.amount };
        },
      ),
    }));
  }
</script>

{#if proceeds()}<b>Получите ≈ {proceeds()} {code(buy)}</b>
  <p>При полном исполнении по указанной цене</p>{/if}
<button aria-expanded={shown} onclick={() => (shown = !shown)}>
  {shown ? "Скрыть стакан" : "Стакан"}
</button>
{#if shown}
  <p>
    Цена в {code(buy)} за 1 {code(sell)}. Нажмите на строку, чтобы выбрать цену.
  </p>
  {#await book(sell, buy)}Загрузка…
  {:then sides}
    {#each sides as side, i}
      <h4>{side.label} · объём в {side.currency}</h4>
      {#each side.rows as row}
        <button
          class={{ level: true, bid: i === 1 }}
          title={row.exact}
          onclick={() => (price = row.exact)}
        >
          <span>{row.display}</span>{row.amount}
        </button>
      {:else}<p>Нет заявок</p>{/each}
    {/each}
  {:catch}<p>Стакан недоступен. Закройте и откройте его снова.</p>{/await}
{/if}

<style>
  button {
    background: #11645e;
    color: white;
    border: 0;
    border-radius: 10px;
    padding: 10px 14px;
    cursor: pointer;
  }
  .level {
    width: 100%;
    display: flex;
    justify-content: space-between;
    background: #b834491a;
    color: inherit;
    font: 14px monospace;
    margin-bottom: 3px;
  }
  .bid {
    background: #12b59422;
  }
  p {
    font-size: 14px;
    margin: 6px 0 12px;
  }
  b {
    display: block;
  }
</style>
