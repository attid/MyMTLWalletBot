<script lang="ts">
  import { onMount } from "svelte";
  import { available, existing, startLink } from "./link";
  let enabled = $state(false),
    opened = $state(false),
    label = $state("Мой компьютер"),
    busy = $state(false),
    message = $state(""),
    count = $state(0);
  let pending = $state<Awaited<ReturnType<typeof startLink>>>();
  onMount(() => {
    void available()
      .then(async (ok) => {
        if (ok) {
          count = (await existing())?.count ?? 0;
          enabled = true;
        }
      })
      .catch(() => {});
  });
  async function act() {
    busy = true;
    message = "";
    try {
      if (pending) {
        count = await pending.finish();
        pending = undefined;
      } else pending = await startLink(label.trim());
    } catch (e) {
      const code = e instanceof Error ? e.message : "";
      message =
        code === "pending"
          ? "Сначала подтвердите выбор в Telegram."
          : code === "denied"
            ? "Запрос отклонён."
            : code === "410"
              ? "Запрос истёк. Начните заново."
              : "Не удалось подключить. Проверьте сеть, название и доступность ключа доступа.";
      if (code !== "pending") pending = undefined;
    } finally {
      busy = false;
    }
  }
</script>

{#if enabled}
  <section>
    {#if count}<b>Устройство зарегистрировано · {count}</b>
      <p>Разрешён только просмотр. Список появится на следующем этапе.</p>
    {:else if !opened}<button onclick={() => (opened = true)}>
        Подключить Telegram
      </button>
    {:else}
      <h2>Подключение устройства</h2>
      {#if pending}
        <p>
          Отправьте команду в личный чат с тестовым ботом. Срок действия — 2
          минуты.
        </p>
        <code>/linkwallet {pending.rid}</code>
        <button
          onclick={async () => {
            try {
              await navigator.clipboard.writeText(
                "/linkwallet " + pending!.rid,
              );
            } catch {
              message = "Выделите команду и скопируйте вручную.";
            }
          }}
        >
          Скопировать команду
        </button>
        <p>Сверьте код и отпечаток в боте. Подтвердите только свои кошельки.</p>
        <strong>{pending.code}</strong> · {pending.fingerprint.slice(0, 12)}
        <p>Завершите подключение с помощью ключа доступа устройства.</p>
      {:else}
        <label>
          Название устройства<input maxlength="40" bind:value={label} />
        </label>
        <p>Выберите в боте кошельки для просмотра. Подпись отключена.</p>
      {/if}
      {#if message}<p role="alert">{message}</p>{/if}
      <button disabled={busy || !label.trim()} onclick={act}>
        {pending ? "Завершить подключение" : "Получить код"}
      </button>
      <button
        disabled={busy}
        onclick={() => {
          opened = false;
          pending = undefined;
          message = "";
        }}
      >
        Закрыть
      </button>
    {/if}
  </section>
{/if}

<style>
  section {
    background: white;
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
    background: #eef4f4;
    border: 0;
    border-radius: 8px;
    font: inherit;
    user-select: all;
  }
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
    color: #516779;
    font-size: 14px;
  }
  strong {
    font-size: 24px;
    letter-spacing: 2px;
  }
</style>
