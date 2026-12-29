<script lang="ts">
  import { isTestnet } from "./stellar-network";
  import Devices from "./Devices.svelte";
  let management = $state(false),
    rights = $state("");
  import { onMount } from "svelte";
  import { PaymentError } from "./domain";

  import {
    linkNetwork,
    telegramLink,
    available,
    hasPasskeyApi,
    recoverLink,
    existing,
    startLink,
    login,
    session,
    type Grant,
  } from "./link";
  let {
    show,
    importWatch,
    cloud = $bindable(false),
    linking = $bindable(false),
    registered = $bindable(false),
    change,
  }: {
    show: boolean;
    importWatch: (addresses: string[]) => Promise<void>;
    cloud?: boolean;
    linking?: boolean;
    registered: boolean;
    change: (rows: Grant[], focus: boolean) => Promise<void>;
  } = $props();
  let active = $state(false),
    disconnected = $state(false),
    waiting = $state(false),
    liveCount = $state(0),
    expiry = 0,
    revision = 0;
  let timer: ReturnType<typeof setTimeout>;
  let channel: BroadcastChannel | undefined;
  async function clear() {
    revision++;
    clearTimeout(timer);
    active = false;
    await change([], false);
  }
  async function load(focus = false) {
    const version = ++revision;
    const { wallets, expiresIn, canManage } = await session("wallets");
    if (version !== revision) return;
    active = true;
    management = canManage;
    rights = JSON.stringify(wallets);
    liveCount = wallets.length;
    expiry = Date.now() + expiresIn * 1000;
    clearTimeout(timer);
    timer = setTimeout(() => void clear(), expiresIn * 1000);
    await change(wallets, focus);
  }
  async function access(action: "login" | "logout" | "refresh") {
    waiting = true;
    message = "";
    try {
      if (action === "logout") {
        await session("logout");
        channel?.postMessage("logout");
        await clear();
      } else {
        if (action === "login") {
          disconnected = false;
          try {
            await login();
          } catch (e) {
            disconnected = e instanceof Error && e.message === "401";
            throw e;
          }
        }
        await load(action === "login");
      }
    } catch (e) {
      if (action !== "logout" || (e instanceof Error && e.message === "401"))
        await clear();
      message =
        action === "logout"
          ? "Не удалось подтвердить выход. Проверьте соединение."
          : disconnected
            ? "Сеанс недоступен. Для нового подключения подтвердите выбор кошельков в Telegram."
            : "Сеанс недоступен. Повторите вход с ключом доступа.";
    } finally {
      waiting = false;
    }
  }
  let storageWarning = $state("");
  let checked = $state(false),
    enabled = $state(false),
    opened = $state(false),
    label = $state(
      import.meta.env.VITE_ANDROID === "1" ? "Мой телефон" : "Мой компьютер",
    ),
    busy = $state(false),
    message = $state(""),
    count = $state(0);
  let pending = $state<Awaited<ReturnType<typeof startLink>>>();
  const url = $derived(pending ? telegramLink("pwa_" + pending.rid) : "");
  let approved = $state(false),
    manual = $state(false),
    seconds = $state(0);
  let checking = false,
    retryAt = 0;
  function expire() {
    pending = undefined;
    message = "Время вышло. Получите новый код и повторите выбор в Telegram.";
  }
  async function poll() {
    const current = pending;
    if (isTestnet || !current || busy || document.hidden) return;
    seconds = Math.max(0, Math.ceil((current.expires - Date.now()) / 1000));
    if (!seconds) return expire();
    if (approved || checking || Date.now() < retryAt) return;
    checking = true;
    try {
      const result = await current.status();
      if (pending !== current) return;
      if (result.state === "approved") {
        approved = true;
        message = "";
      } else if (result.state === "denied") {
        pending = undefined;
        message = "Подключение отклонено в Telegram.";
      } else if (result.state === "pending") message = "";
    } catch (err) {
      if (pending !== current) return;
      if (err instanceof Error && err.message === "410") expire();
      else message = "Не удалось проверить ответ. Повторяем автоматически…";
    } finally {
      checking = false;
      retryAt = Date.now() + 2500;
    }
  }
  $effect(() => {
    if (!pending || isTestnet) return;
    const timer = setInterval(poll, 1000);
    const resume = () => {
      retryAt = 0;
      void poll();
    };
    document.addEventListener("visibilitychange", resume);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", resume);
    };
  });
  $effect(() => {
    registered = count > 0;
    linking = waiting || opened || busy;
  });
  onMount(() => {
    const visible = () => {
      if (!document.hidden && active) {
        if (Date.now() >= expiry) void clear();
        else if (!waiting) void load().catch(() => clear());
      }
    };
    document.addEventListener("visibilitychange", visible);
    if (typeof BroadcastChannel !== "undefined") {
      channel = new BroadcastChannel("mtl-" + linkNetwork + "-session");
      channel.onmessage = () => void clear();
    }
    void available()
      .then(async (ok) => {
        if (ok) {
          enabled = true;
          if (!hasPasskeyApi()) return;
          cloud = isTestnet;
          try {
            await recoverLink();
          } catch {
            storageWarning =
              "Регистрация устройства не подтверждена. Проверьте доступ к хранилищу и обновите страницу.";
          }
          count = (await existing())?.count ?? 0;

          if (count) {
            waiting = true;
            try {
              await load();
            } finally {
              waiting = false;
            }
          }
        }
      })
      .catch(() => {})
      .finally(() => (checked = true));
    return () => {
      revision++;
      clearTimeout(timer);
      channel?.close();
      document.removeEventListener("visibilitychange", visible);
    };
  });
  async function watch() {
    const current = pending;
    if (!current || busy) return;
    busy = true;
    message = "";
    try {
      const addresses = await current.watch();
      if (current !== pending) return;
      pending = undefined;
      await importWatch(addresses);
      opened = false;
    } catch (err) {
      message =
        err instanceof PaymentError
          ? err.message
          : "Не удалось импортировать адреса. Проверьте хранилище браузера и получите новый код.";
    } finally {
      busy = false;
    }
  }
  async function act() {
    busy = true;
    message = "";
    try {
      if (pending) {
        count = await pending.finish();
        opened = false;
        disconnected = false;
        pending = undefined;
      } else {
        approved = false;
        manual = false;
        pending = await startLink(label.trim());
        retryAt = 0;
        seconds = Math.max(0, Math.ceil((pending.expires - Date.now()) / 1000));
      }
    } catch (e) {
      const code = e instanceof Error ? e.message : "";
      if (
        pending &&
        e instanceof DOMException &&
        ["NotAllowedError", "NotSupportedError", "SecurityError"].includes(
          e.name,
        )
      ) {
        message =
          "Не удалось создать Passkey. Повторите попытку или закройте подключение и добавьте публичный ключ для просмотра.";
        return;
      }
      if (e instanceof PaymentError) {
        message = e.message;
        pending = undefined;
        return;
      }
      message =
        code === "pending"
          ? "Сначала подтвердите выбор в Telegram."
          : code === "denied"
            ? "Запрос отклонён."
            : code === "410"
              ? "Запрос истёк. Начните заново."
              : "Не удалось подключить. Проверьте сеть, название и доступность ключа доступа.";
      if (code === "pending") approved = false;
      else pending = undefined;
    } finally {
      busy = false;
    }
  }
</script>

{#if show && checked && !enabled && !isTestnet}
  <p>
    Импорт списка из Telegram сейчас недоступен. Для просмотра без Passkey
    выберите «Ввести публичный ключ» при добавлении кошелька или откройте в боте
    «Настройки → Открыть в MTL Wallet».
  </p>
{/if}
{#if show && storageWarning}<p role="alert">{storageWarning}</p>{/if}
{#if enabled && (show || count || opened)}
  <section>
    {#if count && !opened}
      {#if active}
        <div class="bar">
          <b>Серверные · {liveCount}</b>
          <button disabled={waiting} onclick={() => access("refresh")}>
            Обновить
          </button>
          <button disabled={waiting} onclick={() => access("logout")}>
            Выйти
          </button>
        </div>
        {#if show && management}{#key rights}<Devices
              changed={async (removed) => {
                if (removed) {
                  channel?.postMessage("logout");
                  disconnected = true;
                  await clear();
                } else await access("refresh");
              }}
            />{/key}{/if}
      {:else}
        <b>
          {disconnected ? "Привязка недоступна" : "Устройство зарегистрировано"}
        </b>
        {#if !isTestnet && !disconnected}<p>
            Выбрано кошельков — {count}. Войдите с ключом доступа, чтобы открыть
            их.
          </p>{/if}
        <button disabled={waiting} onclick={() => access("login")}>
          Войти с Passkey
        </button>
        {#if disconnected || (!isTestnet && show)}<button
            class="secondary"
            disabled={waiting}
            onclick={() => {
              opened = true;
              message = "";
            }}
          >
            Подключить заново через Telegram
          </button>{/if}
      {/if}
      {#if message}<p role="alert">{message}</p>{/if}
    {:else if !opened}<button onclick={() => (opened = true)}>
        {isTestnet
          ? "Подключить Telegram"
          : "Импортировать кошельки из Telegram"}
      </button>
    {:else}
      <h2>Подключение устройства</h2>
      {#if count}<p>
          Новая привязка заменит старую на этом устройстве после подтверждения.
          Локальные кошельки сохранятся.
        </p>{/if}
      {#if pending}
        {#if !isTestnet}<p>
            Осталось {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(
              2,
              "0",
            )}
          </p>{/if}
        {#if approved}
          <p role="status">
            Выбор подтверждён. Можно сохранить адреса для наблюдения без
            Passkey.
          </p>
        {:else}
          <p>
            Сверьте код и отпечаток в боте. Выберите кошельки и вернитесь в MTL
            Wallet.
          </p>
          <strong>{pending.code}</strong> · {pending.fingerprint.slice(0, 12)}
          {#if url && !manual}
            <a href={url} target="_blank" rel="noreferrer">Открыть Telegram</a>
            <button class="secondary" onclick={() => (manual = true)}>
              Не открывается Telegram?
            </button>
          {:else}
            <p>
              Отправьте команду в личный чат с {isTestnet
                ? "тестовым ботом"
                : "ботом MTL"}.
            </p>
            <code>/linkwallet {pending.rid}</code>
            <button
              onclick={async () => {
                try {
                  await navigator.clipboard.writeText(
                    "/linkwallet " + pending!.rid,
                  );
                  message = "Команда скопирована.";
                } catch {
                  message = "Выделите команду и скопируйте вручную.";
                }
              }}
            >
              Скопировать команду
            </button>

            {#if url}<button class="secondary" onclick={() => (manual = false)}>
                Назад
              </button>{/if}
          {/if}
          {#if !isTestnet}<p role="status">
              Ждём подтверждения в Telegram…
            </p>{/if}
        {/if}
      {:else}
        <label>
          Название устройства<input maxlength="40" bind:value={label} />
        </label>
        <p>
          Для наблюдения достаточно подтверждения в Telegram. Для подключения
          серверных функций нужен Passkey. Приватные ключи не передаются,
          поэтому пароль кошелька не понадобится. Для подписи личным ключом
          добавьте его отдельно.
        </p>
      {/if}
      {#if message}<p role="alert">{message}</p>{/if}
      {#if pending && (approved || isTestnet)}
        <button disabled={busy} onclick={watch}>
          Импортировать для наблюдения
        </button>
      {/if}
      {#if !pending || (hasPasskeyApi() && (approved || isTestnet))}<button
          disabled={busy || !label.trim()}
          onclick={act}
        >
          {pending ? "Завершить подключение" : "Получить код"}
        </button>{/if}
      <button
        class="secondary"
        disabled={busy}
        onclick={() => {
          opened = false;
          pending = undefined;
          message = "";
        }}
      >
        {pending ? "Отменить подключение" : "Закрыть"}
      </button>
    {/if}
  </section>
{/if}

<style>
  section {
    background: light-dark(white, #192938);
    padding: 18px;
    border-radius: 18px;
    margin: 12px 0;
  }
  code,
  input {
    display: block;
    width: 100%;
    box-sizing: border-box;
    padding: 10px;
    background: light-dark(#eef4f4, #243849);
    border: 0;
    border-radius: 8px;
    font: inherit;
    user-select: all;
  }
  a {
    display: block;
    text-align: center;
    text-decoration: none;
    margin: 14px 0 6px;
  }
  .secondary {
    background: transparent;
    color: light-dark(#12615e, #82eed6);
  }
  code {
    overflow-wrap: anywhere;
  }
  a,
  button {
    background: #12645e;
    color: white;
    border: none;
    border-radius: 12px;
    padding: 12px;
    margin: 4px;
    cursor: pointer;
    font-weight: 600;
  }
  p {
    color: light-dark(#516779, #b2c4d6);
    font-size: 14px;
  }
  strong {
    font-size: 24px;
    letter-spacing: 2px;
  }
  .bar {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 4px;
  }
  .bar b {
    margin-right: auto;
    font-size: 14px;
  }
  .bar button {
    background: light-dark(#e1efee, #24474c);
    color: light-dark(#12615e, #82eed6);
    margin: 0;
    padding: 10px 8px;
  }
</style>
