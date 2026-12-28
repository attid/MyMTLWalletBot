<script lang="ts">
  import { isTestnet } from "./stellar-network";
  import { devices, revoke, type DeviceList, type Revocation } from "./link";
  let { changed }: { changed: (removed: boolean) => Promise<void> } = $props();
  let list = $state<DeviceList>(),
    pending = $state<Revocation & { label: string }>(),
    busy = $state(false),
    message = $state("");
  const labels: Record<string, string> = {
    view: "Просмотр",
    inbox: "Заявки",
    payment: "Переводы",
    swap: "Обмен, ордера и активы",
    backup: "Копии",
  };
  function choose(
    label: string,
    action: Revocation["action"],
    target = "",
    grant = "",
  ) {
    message = "";
    pending = { label, action, target, grant };
  }
  async function load() {
    busy = true;
    message = "";
    try {
      list = await devices();
    } catch {
      list = undefined;
      message = "Список недоступен. Обновите сеанс.";
    } finally {
      busy = false;
    }
  }
  async function confirm() {
    if (!pending || busy) return;
    busy = true;
    try {
      const removed = await revoke(pending);
      pending = undefined;
      await changed(removed);
      if (!removed) {
        list = await devices();
        message = "Доступ отозван";
      }
    } catch {
      list = pending = undefined;
      message =
        "Не удалось подтвердить результат. Проверьте список устройств перед повтором.";
    } finally {
      busy = false;
    }
  }
</script>

<fieldset disabled={busy}>
  {#if !list}
    <button onclick={load}>Подключённые устройства</button>
  {:else if pending}
    <h3>Отозвать доступ?</h3>
    <strong>{pending.label}</strong>
    <p>
      Локальные ключи сохранятся.{#if isTestnet}
        Доступ к копиям через отдельный Passkey восстановления сохранится.{/if}
    </p>
    <button class="danger" onclick={confirm}>Отозвать с Passkey</button>
    <button onclick={() => (pending = undefined)}>Отмена</button>
  {:else}
    <h3>Подключённые устройства · {Object.keys(list.devices).length}</h3>
    {#each Object.entries(list.devices).sort(([a], [b]) => Number(b === list?.current) - Number(a === list?.current)) as [id, item] (id)}
      <article>
        {#if id === list.current}<small>ЭТО УСТРОЙСТВО</small>{/if}
        <strong>{item.label}</strong>
        <code>{item.fingerprint}</code>
        {#if item.created}<p>Подключено {item.created} UTC</p>{/if}
        {#if item.login}<p>Последний вход {item.login} UTC</p>{/if}
        {#if item.manager}<b>Управление устройствами</b>{/if}
        {#each item.grants as g}
          <div>
            <code>{g.address.slice(0, 8)}…{g.address.slice(-8)}</code>
            <p>{g.permissions.map((p) => labels[p]).join(" · ")}</p>
            <button
              onclick={() =>
                choose(
                  item.label + " · " + item.fingerprint + " · " + g.address,
                  "revoke_grant",
                  id,
                  g.id,
                )}
            >
              Отключить адрес
            </button>
          </div>
        {/each}
        {#if item.hidden}<p>
            Адресов без общего доступа · {item.hidden}
          </p>{/if}
        <button
          class="danger"
          onclick={() =>
            choose(
              item.label +
                " · " +
                item.fingerprint +
                (id === list?.current ? " · это устройство" : ""),
              "revoke_device",
              id,
            )}
        >
          Отключить устройство
        </button>
      </article>
    {/each}
    {#if Object.keys(list.devices).length > 1}
      <button
        onclick={() =>
          choose("Все подключения, кроме текущего", "revoke_others")}
      >
        Отключить остальные
      </button>
    {/if}
    <button
      class="danger"
      onclick={() => choose("Все подключения, включая текущее", "revoke_all")}
    >
      Отключить все устройства
    </button>
    <button
      onclick={() => {
        list = undefined;
        message = "";
      }}
    >
      Свернуть
    </button>
  {/if}
  {#if busy}<p>Подождите…</p>{/if}
  {#if message}<p role="status">{message}</p>{/if}
</fieldset>

<style>
  fieldset,
  article,
  div {
    display: grid;
    gap: 9px;
    min-width: 0;
  }
  fieldset {
    margin: 10px 0 0;
    padding: 0;
    border: none;
    overflow-wrap: anywhere;
  }
  article {
    padding: 14px;
    border: 1px solid #d6e6e6;
    border-radius: 14px;
  }
  small,
  b {
    color: light-dark(#12645e, #82eed6);
    font-size: 12px;
    font-weight: 700;
  }
  p,
  code {
    font-size: 13px;
    color: light-dark(#516779, #b2c4d6);
    margin: 0;
  }
  h3 {
    font-size: 17px;
    margin: 6px 0;
  }
  div {
    border-top: 1px solid #d6e6e6;
    padding: 10px 0 4px;
  }
  button {
    font: inherit;
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
    background: light-dark(#e1efee, #24474c);
    color: light-dark(#12615e, #82eed6);
    border: 0;
    border-radius: 11px;
    padding: 11px;
  }
  button.danger {
    color: light-dark(#97292d, #ffb4b4);
    background: light-dark(#fff2ef, #582c36);
  }
</style>
