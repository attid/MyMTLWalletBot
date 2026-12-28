<script lang="ts">
  import { inspectXdr } from "./external";
  import { check } from "./domain";
  import { linkNetwork } from "./link";
  import { networkLabel } from "./stellar-network";
  import { inbox, reviewRequest, type Grant, type InboxItem } from "./link";
  import { onMount } from "svelte";
  let {
    grants,
    reviewing = $bindable(false),
    active,
    local,
    select,
    sign,
    cosign,
    settled,
    run,
  }: {
    grants: Grant[];
    reviewing?: boolean;
    active: string;
    local: string[];
    select: (id: string) => Promise<void>;
    cosign: (a: string, raw: string) => string | Promise<string>;
    sign: (a: string, raw: string) => string | Promise<string>;
    settled: (source: string) => Promise<void>;
    run: (fn: () => Promise<void>) => Promise<void>;
  } = $props();
  let items = $state<InboxItem[]>([]),
    selected = $state<
      InboxItem & { details: ReturnType<typeof reviewInbox> }
    >(),
    message = $state(""),
    loading = $state(false),
    version = 0;
  $effect(() => {
    reviewing = !!selected;
    return () => {
      reviewing = false;
    };
  });
  const states = {
    accepted: "Подпись передана боту",
    pending: "Ожидает подписи",
    queued: "В очереди",
    sending: "Отправляется",
    sent: "Подтверждено в " + networkLabel,
    rejected: "Отклонено",
    unknown: "Проверьте хеш в Horizon перед повтором",
  };
  const allowed = (id: string) =>
    grants.some(
      (g) =>
        g.address === id &&
        (g.kind === "watch" || g.kind === "paid") &&
        g.capabilities.includes("inbox"),
    );
  async function load() {
    const attempt = ++version;
    loading = true;
    try {
      const result = await inbox();
      if (attempt !== version) return;
      const sent = result.filter(
        (i) =>
          i.state === "sent" &&
          allowed(i.source) &&
          items.some(
            (old) => old.requestId === i.requestId && old.state !== "sent",
          ),
      );
      items = result.filter((i) => allowed(i.source));
      if (
        selected &&
        !items.some(
          (i) =>
            i.requestId === selected?.requestId &&
            i.state === "pending" &&
            i.txHash === selected?.txHash,
        )
      )
        selected = undefined;
      message = "";
      for (const item of sent)
        void settled(item.source).catch(() => {
          if (attempt === version)
            message = "Платёж подтверждён. Обновите баланс вручную.";
        });
    } catch {
      if (attempt === version) {
        items = [];
        selected = undefined;
        message = "Не удалось получить заявки. Обновите список.";
      }
    } finally {
      if (attempt === version) loading = false;
    }
  }
  onMount(() => {
    void load();
    const timer = setInterval(() => {
      if (
        !document.hidden &&
        !loading &&
        items.some(
          (i) => i.state === "pending" && i.expires <= Date.now() / 1000,
        )
      ) {
        void load();
        return;
      }
      if (
        !document.hidden &&
        !loading &&
        items.some((i) => ["queued", "sending"].includes(i.state))
      )
        void load();
    }, 3000);
    return () => {
      version++;
      clearInterval(timer);
    };
  });
  function reviewInbox(item: InboxItem) {
    if (item.purpose !== "telegram") return reviewRequest(item);
    const view = inspectXdr(item.unsignedXdr, item.source);
    check(
      linkNetwork === "mainnet" &&
        item.network === linkNetwork &&
        item.requestId.startsWith("tg.") &&
        view.source === item.source &&
        view.hash === item.txHash &&
        item.expires > Date.now() / 1000,
    );
    return view;
  }
  async function confirm(item: InboxItem) {
    if (!allowed(item.source) || item.source !== active) return;
    const details = reviewInbox(item);
    if (
      "highFee" in details &&
      details.highFee &&
      !window.confirm(
        "Высокая комиссия " + details.feeXlm + " XLM. Подтвердить?",
      )
    )
      return;
    const signedXdr = await (item.purpose === "telegram" ? cosign : sign)(
      item.source,
      item.unsignedXdr,
    );
    selected = undefined;
    version++;
    loading = true;
    try {
      const [accepted] = await inbox({ requestId: item.requestId, signedXdr });
      items = items.map((i) => (i.requestId === item.requestId ? accepted : i));
    } catch {
      await load();
      message =
        "Ответ не подтверждён. Проверьте статус заявки и историю перед повтором.";
    } finally {
      loading = false;
    }
  }
</script>

<section>
  <header>
    <b>На подпись · {items.filter((i) => i.state === "pending").length}</b>
    <button disabled={loading} onclick={() => load()}>Обновить заявки</button>
  </header>
  {#if message}<p role="alert">{message}</p>{/if}
  {#if !items.length && !message}<p>
      {loading ? "Проверяем заявки…" : "Заявок из Telegram пока нет."}
    </p>{/if}
  {#each items as item (item.requestId)}
    {#if allowed(item.source)}
      <div>
        <b>Telegram · {states[item.state]}</b>
        {#if item.state !== "pending"}
          <code>{item.txHash}</code>
        {:else if selected?.requestId === item.requestId}
          {#if "operations" in selected.details}
            <h2>Подписать и отправить через бота</h2>
            Отправитель<code>{item.source}</code>
            {#each selected.details.operations as op, i}
              <h3>{i + 1}. {op.title}</h3>
              {#each op.lines as line}<p><bdi>{line}</bdi></p>{/each}
            {/each}
            <p>Memo · <bdi>{selected.details.note}</bdi></p>
            <p>
              Комиссия {selected.details.feeXlm} XLM · № {selected.details
                .sequence}
            </p>
            <p>Срок транзакции · {selected.details.expires}</p>
            <code>{item.txHash}</code>
          {:else}
            <h2>{selected.details.amount} XLM</h2>
            Отправитель<code>{item.source}</code>
            Получатель<code>{selected.details.to}</code>
            <p>
              Без Memo · комиссия 0.0000100 XLM<br />№ {selected.details
                .sequence} · до {new Date(
                selected.details.expires,
              ).toLocaleTimeString("ru")}
            </p>
          {/if}
          {#if active === item.source}
            <button disabled={loading} onclick={() => run(() => confirm(item))}>
              Подписать и отправить в {networkLabel}
            </button>
          {:else if local.includes(item.source)}
            <button onclick={() => run(() => select(item.source))}>
              Выбрать локальный кошелёк
            </button>
            <p>Откройте кошелёк локальным паролем или быстрым входом.</p>
          {:else}<p>Добавьте ключ этого адреса на устройстве.</p>{/if}
          <button class="secondary" onclick={() => (selected = undefined)}>
            Закрыть
          </button>
        {:else}
          <p>
            {item.source.slice(0, 6)}…{item.source.slice(-6)} · до {new Date(
              item.expires * 1000,
            ).toLocaleTimeString("ru")}
          </p>
          <button
            disabled={loading}
            onclick={() => {
              try {
                selected = { ...item, details: reviewInbox(item) };
                message = "";
              } catch {
                message =
                  "Заявка истекла или не прошла проверку. Обновите список.";
              }
            }}
          >
            {item.purpose === "telegram"
              ? "Проверить транзакцию"
              : "Проверить платёж"}
          </button>
        {/if}
      </div>
    {/if}
  {/each}
</section>

<style>
  section {
    background: light-dark(white, #192938);
    border-radius: 20px;
    padding: 18px;
    margin: 14px 0;
    font-size: 14px;
  }
  header {
    display: flex;
    justify-content: space-between;
    align-items: center;
  }
  div {
    margin-top: 12px;
    padding-top: 12px;
    border-top: 1px solid #dae6ea;
  }
  button {
    font: inherit;
    font-weight: 650;
    border: 0;
    border-radius: 12px;
    padding: 12px;
    background: #106761;
    color: white;
    width: 100%;
    margin-top: 8px;
    cursor: pointer;
  }
  button:disabled {
    opacity: 0.6;
  }
  header button,
  .secondary {
    background: light-dark(#e1efee, #24474c);
    color: light-dark(#12615e, #82eed6);
  }
  header button {
    width: auto;
    margin: 0;
    padding: 9px;
  }
  p {
    color: light-dark(#516779, #b2c4d6);
    margin: 10px 0 0;
  }
  code {
    display: block;
    overflow-wrap: anywhere;
    margin: 4px 0 12px;
  }
  h2 {
    font-size: 24px;
    margin: 12px 0;
  }
</style>
