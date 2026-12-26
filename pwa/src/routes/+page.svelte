<script lang="ts">
  import { onMount } from "svelte";
  import { wallet } from "../lib/wallet";
  const w = wallet();
  let accounts = $state<string[]>([]),
    a = $state(""),
    qr = $state(""),
    cache = $state(""),
    watch = $state(false),
    ready = $state(false),
    busy = $state(false);
  let password = $state(""),
    secret = $state(""),
    recovery = $state(""),
    files = $state<FileList>(),
    to = $state(""),
    amount = $state(""),
    raw = $state(""),
    signed = $state(""),
    status = $state("");
  let draft = $state<ReturnType<typeof w.review>>();
  let timer: ReturnType<typeof setTimeout>;
  function lock() {
    clearTimeout(timer);
    w.lock();
    ready = false;
    password = secret = recovery = signed = raw = status = "";
    draft = undefined;
  }
  async function run(fn: () => Promise<void> | void) {
    if (busy) return;
    busy = true;
    status = "";
    try {
      await fn();
    } catch (e) {
      status =
        e instanceof Error && e.message === "400"
          ? "Horizon отклонил платёж. Проверьте остаток и sequence."
          : "Ошибка. Проверьте данные, пароль, поддержку PRF или сеть. При сбое отправки проверьте статус в Horizon.";
    } finally {
      busy = false;
    }
  }
  async function select(id: string) {
    lock();
    accounts = w.list();
    a = id;
    watch = w.readonly(a);
    cache = w.cached(a);
    qr = await w.qr(a);
  }
  async function unlock(device = false) {
    await w.unlock(a, device ? undefined : password);
    password = "";
    ready = true;
    timer = setTimeout(lock, 120000);
  }
  onMount(() => {
    void run(async () => {
      accounts = w.list();
      if (accounts.length) await select(accounts[0]);
    });
    return lock;
  });
</script>

<svelte:window onpagehide={lock} />
<main>
  <header>MTL Wallet <strong>TESTNET</strong></header>
  <p>
    Только тестовые ключи. Браузер может очистить хранилище. Сохраните отдельную
    копию и пароль восстановления.
  </p>
  <div role="status">{status}</div>
  <fieldset disabled={busy}>
    {#if accounts.length}
      <select
        aria-label="Аккаунт"
        value={a}
        onchange={(e) => {
          const id = e.currentTarget.value;
          run(() => select(id));
        }}
      >
        {#each accounts as id}<option>{id}</option>{/each}
      </select>
      <section>
        {#if qr}<img src={qr} alt="QR адреса" />{/if}
        <code>{a}</code>
        <h2>{cache}</h2>
        <button
          onclick={() =>
            run(async () => {
              await w.refresh(a);
              cache = w.cached(a);
            })}
        >
          Обновить баланс
        </button>
        {#if watch}Только просмотр{/if}
      </section>
    {/if}
    {#if !ready}
      <label>
        Локальный пароль · от 12 символов<input
          type="password"
          bind:value={password}
        />
      </label>
      {#if a && !watch}
        <button onclick={() => run(() => unlock())}>Открыть</button>
        <button onclick={() => run(() => unlock(true))}>
          Открыть через PRF
        </button>
      {/if}
      <section>
        <h2>Добавить аккаунт</h2>
        <button
          onclick={() => run(async () => select(await w.create("", password)))}
        >
          Создать ключ
        </button>
        <input
          aria-label="Тестовый секрет"
          placeholder="S…"
          type="password"
          bind:value={secret}
        />
        <button
          disabled={!secret}
          onclick={() =>
            run(async () => select(await w.create(secret, password)))}
        >
          Импорт ключа
        </button>
        <input placeholder="G…" aria-label="Наблюдение" bind:value={to} />
        <button onclick={() => run(async () => select(await w.watch(to)))}>
          Наблюдать
        </button>
        <h2>Восстановление</h2>
        <input aria-label="Файл" type="file" bind:files />
        <input
          aria-label="Пароль копии"
          placeholder="Пароль копии"
          type="password"
          bind:value={recovery}
        />
        <button
          disabled={!files?.length}
          onclick={() =>
            run(async () =>
              select(await w.create("", password, files?.[0], recovery)),
            )}
        >
          Восстановить с новым локальным паролем
        </button>
      </section>
    {:else}
      <button onclick={lock}>Заблокировать</button>
      <button
        onclick={() =>
          run(async () => {
            await w.enroll(a);
            status = "PRF подключён";
          })}
      >
        Подключить PRF
      </button>
      <section>
        <h2>Перевод XLM</h2>
        <input aria-label="Получатель" placeholder="Адрес G…" bind:value={to} />
        <input aria-label="Сумма" placeholder="0.0000000" bind:value={amount} />
        <button
          onclick={() =>
            run(async () => {
              raw = await w.build(a, to, amount);
              draft = w.review(raw, a);
              signed = "";
            })}
        >
          Подготовить
        </button>
        <textarea
          aria-label="XDR"
          placeholder="Или вставьте Testnet XDR"
          bind:value={raw}
          oninput={() => {
            draft = undefined;
            signed = "";
          }}></textarea>
        <button
          onclick={() =>
            run(() => {
              draft = w.review(raw, a);
              signed = "";
            })}
        >
          Проверить XDR
        </button>
        {#if draft}
          <p>От {a} → {draft.to}</p>
          <h2>{draft.amount} XLM</h2>
          <p>
            Комиссия 0.0000100 XLM · № {draft.sequence} · до {draft.expires}
          </p>
          {#if signed}
            <textarea aria-label="Подписанный XDR" readonly value={signed}
            ></textarea>
            <button
              onclick={() => run(() => navigator.clipboard.writeText(signed))}
            >
              Копировать
            </button>
            <button
              onclick={() =>
                run(async () => {
                  status = "Подтверждено · " + (await w.submit(signed));
                  signed = "";
                  draft = undefined;
                  raw = "";
                })}
            >
              Отправить в Testnet
            </button>
          {:else}
            <button
              onclick={() =>
                run(() => {
                  signed = w.approve(a, draft!.raw);
                })}
            >
              Подтвердить и подписать
            </button>
          {/if}
        {/if}
      </section>
      <label>
        Отдельный пароль копии · от 12 символов<input
          type="password"
          bind:value={recovery}
        />
      </label>
      <button
        onclick={() =>
          run(async () => {
            await w.backup(a, recovery);
            recovery = "";
          })}
      >
        Скачать копию
      </button>
    {/if}
  </fieldset>
</main>

<style>
  :global(body) {
    margin: 0;
    background: #eef4f4;
    color: #133646;
    font: 16px/1.5 system-ui;
  }
  main {
    max-width: 560px;
    margin: auto;
    padding: 22px;
    overflow-wrap: anywhere;
  }
  header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 26px;
    font-weight: 750;
  }
  strong {
    background: #ffe696;
    font-size: 14px;
    padding: 6px 14px;
    border-radius: 25px;
  }
  fieldset {
    border: none;
    padding: 0;
    min-width: 0;
  }
  section {
    background: white;
    padding: 20px;
    margin: 18px 0;
    border-radius: 20px;
  }
  img {
    display: block;
    margin: auto;
    width: 164px;
  }
  button,
  input,
  textarea,
  select {
    font: inherit;
    padding: 12px;
    border-radius: 12px;
    border: 1px solid #aacaca;
    max-width: 100%;
    box-sizing: border-box;
    margin: 5px 0;
  }
  input,
  textarea,
  select {
    width: 100%;
  }
  button {
    background: #126662;
    color: white;
    cursor: pointer;
  }
  button:disabled {
    opacity: 0.5;
  }
  h2 {
    font-size: 18px;
  }
  [role="status"] {
    position: sticky;
    top: 0;
    background: #ffe696;
  }
</style>
