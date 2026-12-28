<script lang="ts">
  import type { wallet } from "./wallet";
  let {
    w,
    a,
    watch,
    ready,
    run,
    lock,
    removed,
    seconds = $bindable(),
    enrolled = $bindable(),
    verified,
  }: {
    w: ReturnType<typeof wallet>;
    a: string;
    watch: boolean;
    ready: boolean;
    run: (fn: () => Promise<void> | void) => Promise<void>;
    lock: (message: string) => void;
    removed: () => Promise<void>;
    seconds: number;
    enrolled: boolean;
    verified: string | null;
  } = $props();
  let action = $state(""),
    old = $state(""),
    next = $state(""),
    repeat = $state(""),
    confirmation = $state("");
  function toggle(value: string) {
    action = action === value ? "" : value;
    old = next = repeat = confirmation = "";
  }
</script>

{#if ready}
  <label>
    Автоблокировка при бездействии
    <select
      value={seconds}
      onchange={(e) => {
        const t = Number(e.currentTarget.value);
        run(() => {
          w.setTimeoutSeconds(a, t);
          seconds = t;
        });
      }}
    >
      {#each w.durations as t}<option value={t}>
          {t === 30 ? "30 секунд" : t / 60 + " мин"}
        </option>{/each}
    </select>
  </label>
  {#if enrolled}
    <p>
      {#if import.meta.env.VITE_ANDROID === "1"}При отключении ключ быстрого
        входа будет удалён из Android Keystore. Вход по паролю сохранится.{:else}
        Отключение быстрого входа удалит его из этого браузера. Ключ доступа
        останется в системе.
      {/if}
    </p>
    <button
      onclick={() =>
        run(async () => {
          await w.disableDevice(a);
          enrolled = false;
        })}
    >
      Отключить быстрый вход
    </button>
  {/if}
  <button onclick={() => toggle("change")}>Сменить пароль</button>
  {#if action === "change"}
    <p>Пароль файла копии и быстрый вход останутся прежними.</p>
    <label>Текущий пароль<input type="password" bind:value={old} /></label>
    <label>Новый пароль<input type="password" bind:value={next} /></label>
    <label>Повторите пароль<input type="password" bind:value={repeat} /></label>
    {#if repeat && next !== repeat}<p>Пароли не совпадают</p>{/if}
    <button
      disabled={!old || !next || next !== repeat}
      onclick={() =>
        run(async () => {
          await w.changePassword(a, old, next);
          toggle("");
          lock("Пароль изменён. Откройте кошелёк с новым паролем.");
        })}
    >
      Сохранить пароль
    </button>
  {/if}
{/if}
{#if ready || watch}
  <button class="danger" onclick={() => toggle("remove")}>
    Удалить с устройства
  </button>
  {#if action === "remove"}
    <p>
      {watch
        ? "Этот адрес исчезнет из списка наблюдения."
        : "Ключ и быстрый вход будут удалены из этого браузера. Без файла и пароля копии или исходного ключа вы можете потерять доступ."}
      Аккаунт Stellar останется в сети.
    </p>
    <code>{a}</code>
    {#if !watch}
      {#if !verified}<p>Для этого кошелька копия ещё не проверена.</p>{/if}
      <label>Текущий пароль<input type="password" bind:value={old} /></label>
    {/if}
    <label>Введите УДАЛИТЬ<input bind:value={confirmation} /></label>
    <button
      class="danger"
      disabled={confirmation !== "УДАЛИТЬ" || (!watch && !old)}
      onclick={() =>
        run(async () => {
          await w.remove(a, old, confirmation);
          toggle("");
          await removed();
        })}
    >
      Подтвердить удаление
    </button>
  {/if}
{/if}

<style>
  label,
  button {
    display: block;
    margin-top: 14px;
    font-size: 14px;
  }
  button,
  select,
  input {
    box-sizing: border-box;
    font: inherit;
    border: 1px solid #d6e1e5;
    border-radius: 12px;
    padding: 12px;
    background: light-dark(white, #192938);
    width: 100%;
    margin-top: 6px;
    color: light-dark(#152e40, #eff6ff);
  }
  button {
    cursor: pointer;
    font-size: 14px;
    color: #11645e;
    font-weight: 650;
  }
  button:disabled {
    opacity: 0.5;
  }
  .danger {
    color: light-dark(#a62b32, #ffb4b4);
    background: light-dark(#fff5f4, #582c36);
  }
  p {
    font-size: 14px;
    color: light-dark(#516779, #b2c4d6);
  }
</style>
