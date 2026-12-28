<script lang="ts">
  import { onDestroy } from "svelte";
  import { options, mutate, download } from "./cloud";
  import { existing } from "./link";
  import { digest, parse, recoveryCode, unpack } from "./container";
  import { check } from "./domain";
  import type { wallet } from "./wallet";
  let {
    w,
    grant = "",
    restoring = $bindable(false),
    a = "",
    select,
  }: {
    w: ReturnType<typeof wallet>;
    grant?: string;
    restoring?: boolean;
    a?: string;
    select: (a: string) => Promise<void>;
  } = $props();
  let phase = $state("idle"),
    ids = $state<string[]>([]),
    owner = "",
    busy = $state(false),
    message = $state(""),
    code = $state(""),
    repeat = $state(""),
    password = $state(""),
    receipt = $state(""),
    box = $state(""),
    remove = $state(""),
    skip = $state(false);
  let alive = true;
  function live() {
    check(alive);
  }
  function clear() {
    phase = "idle";
    restoring = false;
    code = repeat = password = receipt = box = remove = message = "";
    skip = false;
  }
  onDestroy(() => {
    alive = false;
    clear();
  });
  async function run(task: () => Promise<void>) {
    if (busy) return;
    busy = true;
    message = "";
    try {
      await task();
    } catch {
      message =
        phase === "restore"
          ? "Проверьте код, квитанцию и новый пароль. Существующий ключ нельзя заменить."
          : "Операция не завершена. Проверьте вход, пароль и выбор Passkey. Обновите список копий.";
    } finally {
      password = "";
      busy = false;
    }
  }
  async function list() {
    const data = await options(grant, "list");
    live();
    ids = data.ids;
    owner = data.owner;
    phase = "list";
  }
  async function save() {
    check(code === repeat);
    const binding = await existing();
    check(binding);
    const payload = await w.container(a, password, code, owner, binding.device);
    live();
    const credential = await mutate(grant, payload, "", live);
    live();
    const returned = await download(credential);
    check(
      returned === payload && (await unpack(returned, code)).publicKey() === a,
    );
    live();
    clear();
    receipt = await digest(payload);
    phase = "saved";
  }
  async function restore() {
    check(
      ((skip && !receipt) || receipt === (await digest(box))) &&
        password !== code &&
        password.length >= 12,
    );
    const k = await unpack(box, code);
    live();
    await w.attach(k.publicKey(), k.secret(), password);
    clear();
    await select(k.publicKey());
  }
</script>

<fieldset disabled={busy}>
  {#if phase === "idle"}
    {#if grant}
      <button onclick={() => run(list)}>Копии на сервере</button>
    {:else}
      <button
        onclick={() =>
          run(async () => {
            box = await download();
            live();
            phase = "restore";
            restoring = true;
          })}
      >
        Восстановить с сервера
      </button>
    {/if}
  {:else}
    <h3>Зашифрованная копия · Testnet</h3>
    {#if phase === "list"}
      <p>
        Только для этого адреса. Удаление копии отключит её Passkey
        восстановления. Локальный ключ сохранится.
      </p>
      {#each ids as id}
        <code>{id}</code>
        {#if remove === id}
          <button
            onclick={() =>
              run(async () => {
                await mutate(grant, "", id, live);
                await list();
                remove = "";
                message = "Копия удалена";
              })}
          >
            Подтвердить удаление с Passkey
          </button>
        {:else}
          <button onclick={() => (remove = id)}>Удалить серверную копию</button>
        {/if}
      {/each}
      <button
        onclick={() => {
          code = recoveryCode();
          phase = "save";
        }}
      >
        Создать серверную копию
      </button>
    {:else if phase === "save"}
      <code>{a}</code>
      <p>
        Сохраните код отдельно от устройства. Для восстановления нужны код и
        новый Passkey. Убедитесь, что он будет доступен на другом устройстве. Не
        удаляйте резервный файл.
      </p>
      <code data-testid="recovery-code">{code}</code>
      <label>
        Повторите сохранённый код<input
          type="password"
          autocomplete="off"
          bind:value={repeat}
        />
      </label>
      <label>
        Личный пароль кошелька<input
          type="password"
          autocomplete="off"
          bind:value={password}
        />
      </label>
      <p>
        Подтвердите вход, создайте Passkey копии и выберите его для проверки.
      </p>
      <button disabled={repeat !== code || !password} onclick={() => run(save)}>
        Зашифровать и загрузить
      </button>
    {:else if phase === "saved"}
      <b>Копия проверена</b>
      <p>Сохраните квитанцию для сверки при восстановлении.</p>
      <code>{a}</code><code data-testid="receipt">{receipt}</code>
    {:else if phase === "restore"}
      <code>{parse(box).a}</code>
      <label>Квитанция<input disabled={skip} bind:value={receipt} /></label>
      <label>
        <input type="checkbox" disabled={!!receipt} bind:checked={skip} /> Без квитанции
        актуальность копии не подтверждена
      </label>
      <label>
        Код восстановления<input
          type="password"
          autocomplete="off"
          bind:value={code}
        />
      </label>
      <label>
        Новый локальный пароль · от 12 символов<input
          type="password"
          autocomplete="new-password"
          bind:value={password}
        />
      </label>
      <button
        disabled={!code || password.length < 12 || (!skip && !receipt)}
        onclick={() => run(restore)}
      >
        Восстановить на устройстве
      </button>
    {/if}
    <button onclick={clear}>Закрыть</button>
  {/if}
  {#if busy}<p>Подождите…</p>{/if}
  {#if message}<p role="status">{message}</p>{/if}
</fieldset>

<style>
  button,
  input {
    font: inherit;
    box-sizing: border-box;
    border-radius: 12px;
    padding: 12px;
    min-width: 0;
  }
  button {
    background: #10625f;
    color: white;
    font-weight: 700;
    border: none;
    cursor: pointer;
  }
  button:disabled {
    opacity: 0.55;
  }
  input:not([type="checkbox"]) {
    display: block;
    width: 100%;
    margin-top: 6px;
    border: 1px solid #c9dae1;
  }
  label {
    font-size: 14px;
    font-weight: 600;
  }
  input[type="checkbox"] {
    accent-color: light-dark(#10625f, #82eed6);
  }
  fieldset:has(h3) {
    padding: 12px;
  }
  fieldset {
    border: 0;
    padding: 0;
    margin: 8px 0;
    min-width: 0;
    display: grid;
    gap: 10px;
    background: light-dark(#eef6f7, #243849);
    border-radius: 14px;
  }
  code {
    overflow-wrap: anywhere;
    user-select: all;
  }
  p,
  h3,
  label,
  code,
  b {
    margin: 6px 10px;
  }
</style>
