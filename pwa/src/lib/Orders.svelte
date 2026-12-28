<script lang="ts">
  import Market from "./Market.svelte";
  import { onMount } from "svelte";
  import { orders, prepareOrder, type Order, type OrderDraft } from "./orders";
  import { balance, checkNewEntry } from "./network";
  import { PaymentError } from "./domain";
  let {
    account,
    editable,
    tokenOnly,
    review,
  }: {
    account: string;
    editable: boolean;
    tokenOnly: boolean;
    review: (draft: OrderDraft) => void;
  } = $props();
  let items = $state<Order[]>([]),
    cursor = $state(""),
    busy = $state(false),
    error = $state(""),
    mode = $state<"list" | "form">("list");
  let options = $state<Awaited<ReturnType<typeof balance>>["assets"]>([]);
  let previous = $state<Order>(),
    sell = $state(""),
    buy = $state(""),
    amount = $state(""),
    price = $state("");
  let alive = true;
  onMount(() => {
    void load(false);
    return () => {
      alive = false;
    };
  });
  async function run(action: () => Promise<void>) {
    if (busy) return;
    error = "";
    busy = true;
    try {
      await action();
    } catch (e) {
      error =
        e instanceof PaymentError
          ? e.message
          : "Не удалось получить данные ордера. Обновите список.";
    } finally {
      busy = false;
    }
  }
  function load(more: boolean) {
    return run(async () => {
      const page = await orders(account, more ? cursor : "");
      items = more ? [...items, ...page.items] : page.items;
      cursor = page.next;
    });
  }
  function start(order?: Order) {
    return run(async () => {
      const funds = await balance(account);
      if (!order) await checkNewEntry(funds.snapshot);
      options = funds.assets.filter((item) => item.transfer);
      if (!order && options.length < 2)
        throw new PaymentError("Для ордера нужны два доступных актива.");
      previous = order;
      sell =
        order?.sell ?? options.find((x) => !tokenOnly || x.id !== "native")!.id;
      buy = order?.buy ?? options.find((x) => x.id !== sell)!.id;
      amount = order?.amount ?? "";
      price = order?.price ?? "";
      mode = "form";
    });
  }
  function prepare(cancel?: Order) {
    return run(async () => {
      const draft = await prepareOrder(
        account,
        cancel
          ? { ...cancel, cancel: true, previous: cancel }
          : { sell, buy, amount, price, previous, cancel: false },
      );
      if (alive && editable) review(draft);
    });
  }
  function code(id: string) {
    return id === "native" ? "XLM" : id.split(":")[0];
  }
</script>

<fieldset disabled={busy}>
  {#if mode === "list"}
    <h2>Открытые ордера</h2>
    <div class="row">
      {#if editable}<button onclick={() => start()}>
          Создать ордер
        </button>{:else}<small>
          Только просмотр. Для управления нужен локальный ключ или разрешение на
          обмен.
        </small>{/if}
      <button class="light" onclick={() => load(false)}>Обновить ордера</button>
    </div>
    {#if !busy && !error && !items.length}<p>Открытых ордеров нет.</p>{/if}
    {#each items as order}
      <div class="order">
        <small>Ордер № {order.id}</small>
        <h3>{order.amount} {code(order.sell)} → {code(order.buy)}</h3>
        <p>Цена за 1 {code(order.sell)} · {order.price} {code(order.buy)}</p>
        {#each [order.sell, order.buy] as asset}
          {#if asset !== "native"}<code>{asset}</code>{/if}
        {/each}
        {#if editable}
          <div class="row">
            <button onclick={() => start(order)}>Изменить</button>
            <button class="danger" onclick={() => prepare(order)}>
              Отменить ордер
            </button>
          </div>
        {/if}
      </div>
    {/each}
    {#if cursor}<button class="light" onclick={() => load(true)}>
        Показать ещё
      </button>{/if}
  {:else}
    <h2>{previous ? "Изменение ордера № " + previous.id : "Новый ордер"}</h2>
    {#if previous}
      <p>Продаю</p>
      <code>{sell === "native" ? "XLM" : sell}</code>
      <p>Покупаю</p>
      <code>{buy === "native" ? "XLM" : buy}</code>
    {:else}
      <label>
        Продаю<select
          bind:value={sell}
          onchange={(e) => {
            if (e.currentTarget.value === buy)
              buy = options.find((o) => o.id !== buy)!.id;
            price = "";
            amount = "";
          }}
        >
          {#each options.filter((x) => !tokenOnly || x.id !== "native") as o}<option
              value={o.id}
            >
              {o.code} · {o.value}
            </option>{/each}
        </select>
      </label>
      {#if sell !== "native"}<code>Эмитент · {sell.split(":")[1]}</code>{/if}
      <label>
        Покупаю<select bind:value={buy} onchange={() => (price = "")}>
          {#each options.filter((o) => o.id !== sell) as o}<option value={o.id}>
              {o.code} · {o.issuer ?? "Stellar"}
            </option>{/each}
        </select>
      </label>
      {#if buy !== "native"}<code>Эмитент · {buy.split(":")[1]}</code>{/if}
    {/if}
    <label>
      Количество {code(sell)} на продажу<input
        aria-label="Количество на продажу"
        inputmode="decimal"
        bind:value={amount}
        placeholder="0.0000000"
      />
    </label>
    <label>
      Цена за 1 {code(sell)} в {code(buy)}<input
        aria-label="Цена за единицу"
        bind:value={price}
        placeholder="1,25 или 5/4"
      />
    </label>
    {#key sell + ":" + buy}<Market {sell} {buy} {amount} bind:price />{/key}
    <p>
      {previous
        ? "Количество заменит оставшийся объём ордера."
        : "Для открытого ордера потребуется резерв XLM."} При встречном предложении
      ордер может исполниться сразу.
    </p>
    <div class="row">
      <button
        disabled={!amount.trim() || !price.trim()}
        onclick={() => prepare()}
      >
        Проверить ордер
      </button>
      <button
        class="light"
        onclick={() => {
          mode = "list";
          void load(false);
        }}
      >
        К списку
      </button>
    </div>
  {/if}
  {#if busy}<p role="status">Загрузка…</p>{/if}
  {#if error}<p role="alert">{error}</p>{/if}
</fieldset>

<style>
  fieldset {
    border: 0;
    margin: 0;
    padding: 0;
    min-width: 0;
  }
  h2,
  h3 {
    line-height: 1.2;
    margin: 12px 0;
  }
  .row {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  button,
  select,
  input {
    font: inherit;
    box-sizing: border-box;
    padding: 12px;
    border-radius: 12px;
    border: 1px solid #d6e1e5;
    background: light-dark(white, #192938);
    color: inherit;
  }
  button {
    background: #11645e;
    color: white;
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
    border: none;
  }
  button:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .light {
    background: light-dark(#e1efee, #24474c);
    color: light-dark(#115953, #82eed6);
  }
  .danger {
    color: light-dark(#923b32, #ffb4b4);
    background: light-dark(#fff1ee, #582c36);
  }
  .order {
    padding: 16px 0;
    border-top: 1px solid #d6e1e5;
    margin-top: 16px;
  }
  label {
    display: block;
    font-size: 14px;
    font-weight: 600;
    margin: 14px 0;
  }
  select,
  input {
    width: 100%;
    margin-top: 6px;
    font-weight: 400;
    font-size: 16px;
  }
  p,
  small {
    color: light-dark(#516779, #b2c4d6);
    font-size: 14px;
  }
  code {
    display: block;
    font-size: 13px;
    overflow-wrap: anywhere;
    margin: 8px 0 14px;
  }
  [role="alert"] {
    background: light-dark(#fff1ce, #553e1a);
    color: light-dark(#583500, #eff6ff);
    padding: 12px;
    border-radius: 12px;
  }
</style>
