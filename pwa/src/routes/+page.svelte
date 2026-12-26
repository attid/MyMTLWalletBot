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

  let screen = $state("Кошельки"),
    mode = $state("Создать"),
    name = $state(""),
    online = $state(true),
    device = $state(false),
    enrolled = $state(false);
  const modes = ["Создать", "Импорт", "Из копии", "Наблюдение"];
  function navigate(next: string) {
    status = password = secret = recovery = "";
    files = undefined;
    screen = next;
  }
  function lock() {
    clearTimeout(timer);
    w.lock();
    ready = false;
    navigate("Кошельки");
    to = amount = "";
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
          : "Не удалось выполнить действие. Проверьте данные и подключение. Если отправляли платёж, проверьте его статус перед повтором.";
    } finally {
      busy = false;
    }
  }
  async function select(id: string) {
    lock();
    accounts = w.list();
    a = id;
    name = w.name(id);
    enrolled = w.enrolled(id);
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
      else screen = "Добавить";
    });
    w.supportsDevice()
      .then((v) => (device = v))
      .catch(() => (device = false));
    return lock;
  });

  function resetDraft() {
    draft = undefined;
    signed = raw = "";
  }
  async function add() {
    if (mode === "Наблюдение") {
      await select(await w.watch(to));
      return;
    }
    if (password.length < 12) {
      status = "Введите локальный пароль от 12 символов.";
      return;
    }
    const id = await w.create(
      mode === "Импорт" ? secret : "",
      password,
      mode === "Из копии" ? files?.[0] : undefined,
      recovery,
    );
    await select(id);
    status = "Кошелёк добавлен. Откройте его, чтобы сохранить резервную копию.";
  }
</script>

<svelte:window onpagehide={lock} bind:online />
<main>
  <header><b><i>M</i> MTL Wallet</b><strong>TESTNET</strong></header>
  <fieldset disabled={busy}>
    {#if a}
      <nav>
        {#each ["Кошельки", "Получить", ...(ready ? ["Перевод", "Резервная копия"] : []), "Настройки"] as item}
          <button
            class={{ active: screen === item }}
            onclick={() => navigate(item)}
          >
            {item}
          </button>
        {/each}
        {#if ready}<button onclick={lock}>Заблокировать</button>{/if}
      </nav>
    {/if}
    {#if !online}<aside>
        Нет сети · доступны сохранённые данные и локальная подпись
      </aside>{/if}
    <div role="status">{busy ? "Подождите…" : status}</div>
    {#if screen === "Добавить"}
      <section>
        <small>MTL · STELLAR</small>
        <h1>{a ? "Добавить кошелёк" : "Ваш первый кошелёк"}</h1>
        <p>
          Только для тестовой сети. Используйте тестовые ключи без реальных
          средств.
        </p>
        <nav>
          {#each modes as m}<button
              class={{ active: mode === m }}
              onclick={() => {
                mode = m;
                to = "";
                navigate("Добавить");
              }}
            >
              {m}
            </button>{/each}
        </nav>
        {#if mode === "Наблюдение"}
          <label>
            Публичный адрес<input
              placeholder="G…"
              aria-label="Наблюдение"
              bind:value={to}
            />
          </label>
          <p>Можно смотреть баланс без права подписи.</p>
        {:else}
          {#if mode === "Импорт"}<label>
              Тестовый секрет<input
                placeholder="S…"
                type="password"
                bind:value={secret}
              />
            </label>
          {:else if mode === "Из копии"}
            <label>Файл<input type="file" bind:files /></label>
            <label>
              Пароль копии<input type="password" bind:value={recovery} />
            </label>
            <p>
              Задайте новый пароль для этого устройства. Он должен отличаться от
              пароля копии.
            </p>
          {:else}<p>
              Ключ хранится в этом браузере. После создания скачайте копию на
              случай очистки данных.
            </p>{/if}
          <label>
            Локальный пароль · от 12 символов<input
              type="password"
              bind:value={password}
            />
          </label>
        {/if}
        <button
          disabled={(mode === "Импорт" && !secret) ||
            (mode === "Из копии" && !files?.length)}
          onclick={() => run(add)}
        >
          {[
            "Создать кошелёк",
            "Импорт ключа",
            "Восстановить с новым локальным паролем",
            "Наблюдать",
          ][modes.indexOf(mode)]}
        </button>
      </section>
    {:else if a}
      <div class="row">
        <select
          aria-label="Аккаунт"
          value={a}
          onchange={(e) => {
            const id = e.currentTarget.value;
            run(() => select(id));
          }}
        >
          {#each accounts as id}<option value={id}>
              {id === a ? name : w.name(id)} · {id.slice(0, 5)}…{id.slice(-5)} · {w.readonly(
                id,
              )
                ? "Просмотр"
                : "Локальный"}
            </option>{/each}
        </select>
        <button
          onclick={() => {
            lock();
            mode = "Создать";
            navigate("Добавить");
          }}
        >
          + Добавить
        </button>
      </div>
      {#if screen === "Кошельки"}
        <article>
          <small>
            {watch
              ? "ТОЛЬКО ПРОСМОТР"
              : ready
                ? "ЛОКАЛЬНЫЙ · ОТКРЫТ"
                : "ЛОКАЛЬНЫЙ · ЗАКРЫТ"}
          </small>
          <h1>{cache.split(" · ")[0]}</h1>
          {#if cache.includes(" · ")}<time>
              {new Date(cache.split(" · ")[1]).toLocaleString("ru")}
            </time>{/if}
          <code>{a}</code>
          <button
            onclick={() =>
              run(async () => {
                await w.refresh(a);
                cache = w.cached(a);
              })}
          >
            Обновить баланс
          </button>
        </article>
        {#if ready}
          <section>
            <h2>Сохраните резервную копию</h2>
            <p>
              Если браузер очистит данные, для восстановления понадобятся файл и
              пароль копии.
            </p>
            <button onclick={() => navigate("Резервная копия")}>
              Сделать копию
            </button>
          </section>
        {/if}
      {:else if screen === "Получить"}
        <section>
          <h2>Получить XLM</h2>
          <img src={qr} alt="QR адреса" /><code>{a}</code><button
            onclick={() =>
              run(async () => {
                await navigator.clipboard.writeText(a);
                status = "Адрес скопирован";
              })}
          >
            Скопировать адрес
          </button>
        </section>
      {:else if screen === "Настройки"}
        <section>
          <h2>Настройки кошелька</h2>
          <label>Название<input maxlength="32" bind:value={name} /></label>
          <button
            disabled={!name.trim()}
            onclick={() =>
              run(() => {
                w.rename(a, name);
                name = w.name(a);
                status = "Название сохранено";
              })}
          >
            Сохранить
          </button>
          {#if device && ready && !enrolled}<button
              onclick={() =>
                run(async () => {
                  await w.enroll(a);
                  enrolled = true;
                  status = "Быстрый вход настроен";
                })}
            >
              Настроить быстрый вход
            </button>{/if}
          {#if ready}<button onclick={() => navigate("Резервная копия")}>
              Скачать резервную копию
            </button>{/if}
        </section>
      {:else if ready && screen === "Перевод"}<section>
          <h2>Перевод XLM</h2>
          <p>Один платёж без комментария. Комиссия 0.0000100 XLM.</p>
          <input
            oninput={resetDraft}
            aria-label="Получатель"
            placeholder="Адрес G…"
            bind:value={to}
          />
          <input
            oninput={resetDraft}
            aria-label="Сумма"
            placeholder="0.0000000"
            bind:value={amount}
          />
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
      {:else if ready && screen === "Резервная копия"}<section>
          <h2>Резервная копия</h2>
          <p>
            Придумайте отдельный пароль для файла. Сохраните файл и пароль в
            разных местах. Без пароля восстановить ключ из файла невозможно.
          </p>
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
                status =
                  "Проверьте файл mtl-testnet.json в загрузках. Храните пароль отдельно.";
              })}
          >
            Скачать копию
          </button>
        </section>{/if}
      {#if !ready && !watch && screen !== "Получить"}
        <section>
          <label>
            Локальный пароль<input type="password" bind:value={password} />
          </label>
          <button onclick={() => run(() => unlock())}>Открыть</button>
          {#if device && enrolled}<button
              onclick={() => run(() => unlock(true))}
            >
              Войти с помощью устройства
            </button>{/if}
          <p>Откройте кошелёк для переводов и резервного копирования.</p>
        </section>
      {/if}
    {/if}
  </fieldset>
  <footer>Stellar Testnet · Только тестовые средства</footer>
</main>

<style>
  :global(body) {
    margin: 0;
    color: #152e40;
    background: #f2f5f8;
    font: 16px/1.5 system-ui;
  }
  main {
    max-width: 680px;
    margin: auto;
    padding: clamp(14px, 4vw, 36px);
    overflow-wrap: anywhere;
  }
  header,
  .row,
  nav,
  b {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  header {
    justify-content: space-between;
    margin-bottom: 26px;
    font-size: 22px;
    letter-spacing: -0.6px;
  }
  i,
  strong,
  small {
    font-style: normal;
    font-weight: 750;
    letter-spacing: 1px;
  }
  i {
    background: #143f49;
    color: #adf7dc;
    padding: 4px 11px;
    border-radius: 12px;
  }
  strong {
    color: #804406;
    background: #ffebc7;
    font-size: 12px;
    padding: 6px 12px;
    border-radius: 24px;
  }
  fieldset {
    border: 0;
    min-width: 0;
    margin: 0;
    padding: 0;
  }
  section,
  article {
    padding: clamp(18px, 5vw, 34px);
    background: white;
    border-radius: 24px;
    margin: 16px 0;
    box-shadow: 0 5px 20px #13364608;
  }
  article {
    color: white;
    background:
      radial-gradient(circle at 87% 12%, #fff0af 0 6%, transparent 6.2%),
      linear-gradient(145deg, transparent 63%, #226066 63% 75%, #194951 75%),
      linear-gradient(45deg, #123443, #227a77);
  }
  h1,
  h2 {
    line-height: 1.15;
    letter-spacing: -1px;
    margin: 12px 0;
  }
  h1 {
    font-size: clamp(28px, 5vw, 40px);
  }
  small,
  time {
    font-size: 12px;
  }
  code {
    display: block;
    margin: 18px 0;
    font-size: 14px;
  }
  img {
    width: 210px;
    max-width: 100%;
    display: block;
    margin: auto;
  }
  p,
  footer {
    color: #516779;
    font-size: 14px;
  }
  footer {
    text-align: center;
    margin: 24px 0;
  }
  label {
    display: block;
    margin: 14px 0;
    font-size: 14px;
    font-weight: 600;
  }
  button,
  input,
  select,
  textarea {
    font: inherit;
    box-sizing: border-box;
    max-width: 100%;
    padding: 12px;
    border-radius: 12px;
    border: 1px solid #d6e1e5;
    margin: 4px 0;
    background: white;
    color: inherit;
  }
  input,
  textarea,
  select {
    width: 100%;
    font-size: 16px;
    font-weight: 400;
  }
  button {
    background: #11645e;
    color: white;
    cursor: pointer;
    border: none;
    font-size: 14px;
    font-weight: 600;
  }
  article button {
    background: #abf7dd;
    color: #133646;
  }
  button:hover {
    filter: brightness(0.93);
  }
  button:disabled {
    opacity: 0.55;
  }
  .row button {
    white-space: nowrap;
  }
  nav {
    flex-wrap: wrap;
    margin-bottom: 12px;
    gap: 4px;
  }
  nav button {
    color: #365565;
    background: transparent;
    padding: 10px;
  }
  nav .active {
    background: #d6f1e8;
    color: #114c44;
  }
  [role="status"]:not(:empty),
  aside {
    position: sticky;
    top: 0;
    background: #fff1cb;
    padding: 14px;
    border-radius: 12px;
  }
</style>
