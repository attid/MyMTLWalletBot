<script lang="ts">
  import { onMount } from "svelte";
  import { version } from "$app/env";
  let {
    safe,
    next = $bindable(""),
    updating = $bindable(false),
    lock,
  }: {
    next: string;
    safe: boolean;
    updating: boolean;
    lock: () => void;
  } = $props();
  let message = $state(""),
    checking = $state(false),
    confirming = $state(false),
    enabled = $state(false);
  async function check(manual = false) {
    if (checking || updating || !enabled) return;
    checking = true;
    if (manual) message = "";
    try {
      const response = await fetch("/_app/version.json", {
        cache: "no-store",
        credentials: "omit",
        redirect: "error",
        signal: AbortSignal.timeout(8000),
      });
      if (!response.ok) throw Error();
      const result = await response.json();
      if (
        typeof result.version !== "string" ||
        !/^\d{10,16}$/.test(result.version)
      )
        throw Error();
      const available = result.version === version ? "" : result.version;
      if (next !== available) {
        confirming = false;
        message = "";
      }
      next = available;
      if (manual && !next) message = "Установлена актуальная сборка.";
    } catch {
      if (manual) message = "Не удалось проверить обновления. Проверьте сеть.";
    } finally {
      checking = false;
    }
  }
  onMount(() => {
    enabled = !!navigator.serviceWorker;
    const timer = setInterval(
      () => {
        if (!document.hidden) void check();
      },
      15 * 60 * 1000,
    );
    const visible = () => {
      if (!document.hidden) void check();
    };
    document.addEventListener("visibilitychange", visible);
    window.addEventListener("online", visible);
    visible();
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", visible);
      window.removeEventListener("online", visible);
    };
  });
  $effect(() => {
    if (!safe) confirming = false;
  });
  async function apply() {
    if (!safe || !next || updating || checking || !confirming) return;
    updating = true;
    message = "";
    confirming = false;
    lock();
    try {
      const registration = await navigator.serviceWorker.getRegistration();
      if (!registration) throw Error();
      await registration.update();
      const installing = registration.installing;
      if (installing)
        await new Promise<void>((resolve, reject) => {
          const changed = () => {
            if (installing.state === "installing") return;
            installing.removeEventListener("statechange", changed);
            if (installing.state === "redundant") reject(Error());
            else resolve();
          };
          installing.addEventListener("statechange", changed);
          changed();
        });
      const worker = registration.waiting ?? registration.active;
      if (!worker) throw Error();
      const result = await new Promise<string>((resolve, reject) => {
        const channel = new MessageChannel();
        const timeout = setTimeout(() => {
          channel.port1.close();
          reject(Error());
        }, 35000);
        channel.port1.onmessage = (e) => {
          clearTimeout(timeout);
          channel.port1.close();
          resolve(e.data);
        };
        worker.postMessage(
          {
            action: "apply-release",
            from: version,
            to: next,
            deadline: Date.now() + 30000,
          },
          [channel.port2],
        );
      });
      if (result === "ok") {
        location.reload();
        return;
      }
      if (result === "tabs")
        message =
          "Закройте остальные вкладки и окна кошелька, затем повторите.";
      else if (result === "changed")
        message = "Сборка изменилась. Проверьте обновления ещё раз.";
      else throw Error();
    } catch {
      message =
        "Не удалось установить обновление. Проверьте сеть и повторите попытку.";
    }
    updating = false;
  }
</script>

<div data-build={version} class={{ available: !!next }}>
  <span>Сборка {version}</span>
  {#if next}
    <strong>Доступна сборка {next}</strong>
    {#if updating}<p>Загружаем обновление…</p>
    {:else if !safe}<p>
        Завершите операцию и вернитесь к кошелькам для обновления.
      </p>
    {:else if confirming}
      <p>
        Кошелёк заблокируется, приложение перезапустится. Закройте другие окна
        кошелька.
      </p>
      <button disabled={checking} onclick={apply}>
        Установить и перезапустить
      </button>
      <button class="quiet" onclick={() => (confirming = false)}>Позже</button>
    {:else}
      <button
        disabled={checking}
        onclick={() => {
          message = "";
          confirming = true;
        }}
      >
        Обновить PWA
      </button>
    {/if}
  {/if}
  {#if enabled && !confirming && !updating}
    <button class="quiet" disabled={checking} onclick={() => check(true)}>
      Проверить обновления
    </button>
  {/if}
  {#if message}<p role="status">{message}</p>{/if}
</div>

<style>
  div {
    display: flex;
    align-items: center;
    justify-content: center;
    flex-wrap: wrap;
    gap: 6px;
    margin: 10px auto;
    color: light-dark(#52677a, #b2c4d6);
    font-size: 13px;
  }
  .available {
    background: light-dark(#e2f3f0, #24474c);
    border-radius: 16px;
    padding: 14px;
    color: light-dark(#144a47, #82eed6);
  }
  strong,
  p {
    width: 100%;
    margin: 0;
  }
  button {
    font: inherit;
    font-weight: 650;
    color: white;
    background: #12645e;
    border-radius: 10px;
    border: none;
    padding: 10px;
    cursor: pointer;
  }
  .quiet {
    background: transparent;
    color: light-dark(#12645e, #82eed6);
  }
  button:disabled {
    opacity: 0.55;
  }
</style>
