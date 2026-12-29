<script lang="ts">
  import { isTestnet, networkLabel } from "../lib/stellar-network";
  import {
    mtlapAccount,
    records as mtlapRecords,
    prepareMtlap,
    type MtlapAction,
  } from "../lib/mtlap";
  let mtlapEntries = $state<ReturnType<typeof mtlapRecords>>([]);
  let mtlapAddress = $state(""),
    mtlapAction = $state<MtlapAction>("recommend"),
    reviewingMtlap = $state<string>();
  async function openMtlap() {
    const version = selectionVersion;
    const data = await mtlapAccount(a);
    if (version !== selectionVersion) return;
    mtlapEntries = mtlapRecords(data.data ?? {});
    mtlapAddress = "";
    navigate("MTLAP");
  }
  async function reviewMtlap(value: string | null) {
    const version = selectionVersion;
    const raw = await prepareMtlap(a, mtlapAction, value);
    if (version !== selectionVersion || !ready || remote || screen !== "MTLAP")
      return;
    const view = w.inspectXdr(raw, a);
    navigate("Подписать");
    reviewingMtlap = value ?? "Отозвать делегирование";
    envelope = view;
  }
  import { prepareTrust } from "../lib/trust";
  let trustDraft = $state<Awaited<ReturnType<typeof prepareTrust>>>();
  let trustCode = $state(""),
    trustIssuer = $state("");
  async function openTrust() {
    const version = selectionVersion;
    await refresh();
    if (version !== selectionVersion || !canManageAssets) return;
    trustCode = trustIssuer = "";
    navigate("Управление активами");
  }
  async function reviewTrust(code: string, issuer: string, close: boolean) {
    const version = selectionVersion;
    const draft = await prepareTrust(a, code, issuer, close);
    if (
      version !== selectionVersion ||
      !canManageAssets ||
      screen !== "Управление активами"
    )
      return;
    const view = w.inspectXdr(draft.raw, a);
    navigate("Подписать");
    trustDraft = draft;
    envelope = view;
  }
  import Orders from "../lib/Orders.svelte";
  import { amountText, currentOrder, type OrderDraft } from "../lib/orders";
  let orderDraft = $state<OrderDraft>();
  import Updates from "../lib/Updates.svelte";
  import { onMount } from "svelte";
  import Pool from "../lib/Pool.svelte";
  let theme = $state("system"),
    telegram = $state(false),
    choosing = $state(!isTestnet);
  function applyTheme(value: string) {
    theme = value;
    document.documentElement.dataset.theme = value;
    try {
      w.setTheme(value);
    } catch {}
  }
  function fromTelegram(address = "") {
    choosing = false;
    telegram = true;
    navigate("Добавить");
    mode = "Наблюдение";
    to = address;
  }
  let incomingLink = $state("");
  onMount(() => {
    if (import.meta.env.VITE_ANDROID !== "1") return;
    const stop = () => {
      if (a) lock();
      else navigate("Добавить");
    };
    window.addEventListener("mtl-lock", stop);
    const host = window as Window & { mtlLink?: string };
    const receive = () => {
      const link = host.mtlLink;
      delete host.mtlLink;
      if (link && link.length <= 98304 && /^web\+stellar:(pay|tx)\?/.test(link))
        incomingLink = link;
    };
    window.addEventListener("mtl-link", receive);
    receive();
    return () => {
      window.removeEventListener("mtl-link", receive);
      window.removeEventListener("mtl-lock", stop);
    };
  });
  import Cloud from "../lib/Cloud.svelte";
  let restoring = $state(false);
  let cloud = $state(false);
  import { wallet } from "../lib/wallet";
  import GroupSettings from "../lib/GroupSettings.svelte";
  import Security from "../lib/Security.svelte";
  import Inbox from "../lib/Inbox.svelte";
  import Link from "../lib/Link.svelte";

  import * as container from "../lib/device-container";
  import {
    serverSign,
    telegramLink,
    alias,
    renameGrant,
    type Grant,
  } from "../lib/link";
  let grants = $state<Grant[]>([]),
    remote = $state<Grant>();
  let wrapped = $state.raw<Awaited<ReturnType<typeof container.record>>>();
  const personalGrant = $derived(
    !isTestnet &&
      remote?.kind === "paid" &&
      remote.capabilities.includes("inbox"),
  );
  const deviceReady = $derived(personalGrant && wrapped?.active === true);
  const free = $derived(remote?.kind === "free");
  const signGrant = (g: Grant, raw: string) =>
    g.kind === "paid" ? container.deviceSign(g, raw) : serverSign(g, raw);
  async function reread(grant: Grant) {
    const entry = await container.record(grant);
    if (remote?.grantId === grant.grantId) wrapped = entry;
  }
  async function startContainer(g: Grant, mode: "remote" | "local") {
    await container.enroll(g, mode);
    await reread(g);
  }
  async function finishContainer(g: Grant) {
    const local = wrapped?.mode === "local";
    if (local && password.length < 12)
      throw new w.PaymentError(
        "Введите новый локальный пароль от 12 символов.",
      );
    try {
      await container.complete(g, async (secret) => {
        await w.attach(g.address, secret, password);
      });
      if (remote?.grantId !== g.grantId) return;
      if (local) await select(g.address);
      else await reread(g);
      status = local
        ? "Ключ сохранён на устройстве."
        : "Подпись на устройстве подключена.";
    } finally {
      password = "";
    }
  }
  let canPay = $derived(
    deviceReady ||
      (remote?.kind === "free" && remote.capabilities.includes("payment")),
  );
  async function change(rows: Grant[], focus: boolean) {
    grants = rows;
    const selected =
      remote &&
      rows.find((g) => g.grantId === remote?.grantId && g.address === a);
    if (selected && !focus) {
      remote = selected;
      return;
    }
    if (remote || focus || !a) {
      if (rows.length) await select(rows[0].address, rows[0]);
      else if (remote) {
        remote = undefined;
        await removed();
        status = "";
      }
    }
  }
  let registered = $state(false);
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
  import Scan from "../lib/Scan.svelte";
  import { parseUri, prepareUri, deliver, type RequestInfo } from "../lib/sep7";
  let requestInfo = $state<RequestInfo>();
  let acceptNetwork = $state(false),
    requestedAmount = $state(""),
    delivery = $state("");
  const isUri = $derived(raw.trim().startsWith("web+stellar:"));
  const hints = $derived.by(() => {
    if (!isUri || screen !== "Подписать") return;
    try {
      return parseUri(raw.trim());
    } catch {
      return;
    }
  });
  function clearRequest() {
    acceptNetwork = false;
    requestInfo = undefined;
    requestedAmount = delivery = "";
  }
  async function reviewInput() {
    if (!isUri) {
      envelope = w.inspectXdr(raw, a);
      return;
    }
    const version = selectionVersion,
      input = raw;
    const info = await prepareUri(
      input.trim(),
      a,
      requestedAmount,
      acceptNetwork,
    );
    if (
      version === selectionVersion &&
      input === raw &&
      screen === "Подписать"
    ) {
      requestInfo = info;
      envelope = info.view;
    }
  }
  async function sendCallback() {
    const current = requestInfo;
    if (!current?.target || !signed || delivery) return;
    delivery = "pending";
    try {
      await deliver(current, signed, a);
      if (current === requestInfo) delivery = "ok";
    } catch {
      if (current === requestInfo) delivery = "unknown";
    }
  }
  let envelope = $state<ReturnType<typeof w.inspectXdr>>();
  let draft = $state<ReturnType<typeof w.review>>();

  let assets = $state<ReturnType<typeof w.assets>>([]),
    asset = $state("native"),
    memo = $state(""),
    records = $state<Awaited<ReturnType<typeof w.history>>>([]),
    loaded = $state(false);
  async function refresh() {
    if (remote) {
      const grant = remote.grantId;
      const b = await w.balance(a);
      if (remote?.grantId === grant) {
        cache = b.value + " XLM · " + b.date;
        assets = b.assets;
      }
      return;
    }
    await w.refresh(a);
    cache = w.cached(a);
    assets = w.assets(a);
  }

  import type { SwapQuote } from "../lib/swap";
  let canSwap = $derived(
    ready || deviceReady || !!(canPay && remote?.capabilities.includes("swap")),
  );
  const canManageAssets = $derived((ready && !remote) || !!(remote && canSwap));
  let swapQuote = $state<SwapQuote>();
  let sell = $state(""),
    buy = $state(""),
    swapAmount = $state(""),
    slippage = $state("1"),
    receive = $state(false);
  const swapAssets = $derived(assets.filter((x) => x.transfer));
  const sellAssets = $derived(swapAssets.filter((x) => !free || x.issuer));
  async function openSwap() {
    const version = selectionVersion;
    await refresh();
    if (version !== selectionVersion || !canSwap) return;
    sell =
      sellAssets.find((x) => x.value && x.value !== "0.0000000")?.id ??
      sellAssets[0]?.id ??
      "";
    buy = swapAssets.find((x) => x.id !== sell)?.id ?? "";
    swapAmount = "";
    receive = false;
    slippage = "1";
    navigate("Обмен");
  }
  async function calculateSwap() {
    const version = selectionVersion;
    const quote = await w.swap(a, {
      sell,
      buy,
      amount: swapAmount.trim().replace(",", "."),
      slippage: slippage.trim().replace(",", "."),
      receive,
    });
    if (version !== selectionVersion || screen !== "Обмен" || !canSwap) return;
    const reviewed = w.inspectXdr(quote.raw, a);
    navigate("Подписать");
    envelope = reviewed;
    swapQuote = quote;
  }
  let seconds = $state(120),
    verified = $state<string | null>(null),
    checking = $state(false),
    deadline = 0;
  let group = $state(w.groupInfo(""));
  let common = $state(false),
    personal = $state(false);
  function activity() {
    if (!ready) return;
    if (deadline && Date.now() >= deadline) {
      lock();
      return;
    }
    clearTimeout(timer);
    const duration = common
      ? Math.min(seconds, ...group.members.map((id) => w.timeout(id)))
      : seconds;
    deadline = Date.now() + duration * 1000;
    timer = setTimeout(lock, duration * 1000);
  }
  $effect(() => {
    if (ready && w.durations.includes(seconds)) activity();
  });
  async function removed() {
    lock();
    accounts = w.list();
    a = "";
    pendingHash = "";
    qr = cache = name = "";
    records = [];
    assets = [];
    verified = null;
    if (accounts.length) await select(accounts[0]);
    else if (grants.length) await select(grants[0].address, grants[0]);
    else {
      mode = "Создать";
      navigate("Добавить");
    }
    status = "Кошелёк удалён из этого браузера.";
  }
  let timer: ReturnType<typeof setTimeout>;

  let funds = $state<Awaited<ReturnType<typeof w.transferBalances>>>();
  let fundsStatus = $state("");
  const selected = $derived(funds?.limits.find((x) => x.id === asset));
  let fundsVersion = 0;
  async function loadFunds() {
    const version = ++fundsVersion;
    funds = undefined;
    fundsStatus = "Проверяем баланс…";
    try {
      const data = await w.transferBalances(a);
      if (version !== fundsVersion || screen !== "Перевод") return;
      funds = data;
      assets = data.b.assets;
      cache = data.b.value + " XLM · " + data.b.date;
      if (free && !asset)
        asset =
          assets.find((x) => x.transfer && x.issuer && x.issuer !== a)?.id ??
          "";
    } catch {
      if (version === fundsVersion)
        fundsStatus = "Не удалось проверить баланс. Обновите активы.";
    }
  }
  let updating = $state(false);
  let nextBuild = $state(""),
    reviewing = $state(false),
    linking = $state(false);
  let screen = $state("Кошельки"),
    mode = $state("Создать"),
    name = $state(""),
    online = $state(true),
    device = $state(false),
    enrolled = $state(false);
  const modes = ["Создать", "Импорт", "Из копии", "Наблюдение"];
  let requesting = $state(false),
    requestAsset = $state("native"),
    requestAmount = $state(""),
    requestMemo = $state("");
  let invoice = $state<Awaited<ReturnType<typeof w.invoice>>>();
  const receiveTokens = $derived(
    assets.filter((item) => item.transfer && item.issuer && item.issuer !== a),
  );
  async function createInvoice() {
    const version = selectionVersion;
    const result = await w.invoice(a, requestAsset, requestAmount, requestMemo);
    if (version === selectionVersion && screen === "Получить" && requesting)
      invoice = result;
  }
  function navigate(next: string) {
    quick = false;
    if (next !== "Добавить") telegram = false;
    requesting = false;
    requestAsset = "native";
    requestAmount = requestMemo = "";
    invoice = undefined;
    status = password = secret = recovery = "";
    checking = false;
    files = undefined;
    if (screen === "Подписать" || next === "Подписать") resetDraft();
    screen = next;
  }
  function lock() {
    w.lock();
    resetScreen();
    group = w.groupInfo(a);
  }
  function resetScreen() {
    selectionVersion++;
    dismiss = false;
    deadline = 0;
    clearTimeout(timer);
    ready = common = personal = false;
    navigate("Кошельки");
    to = amount = memo = "";
    asset = "native";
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
        e instanceof w.PaymentError
          ? e.message
          : e instanceof Error && e.message === "400"
            ? "Horizon отклонил платёж. Проверьте остаток и номер транзакции."
            : "Не удалось выполнить действие. Проверьте данные и подключение. Если отправляли платёж, проверьте его статус перед повтором.";
    } finally {
      busy = false;
    }
  }
  let persistent = $state<boolean>();
  let requestedPersistence = false;
  async function protectStorage() {
    if (requestedPersistence) return;
    requestedPersistence = true;
    try {
      if (!(await navigator.storage.persisted()))
        await navigator.storage.persist();
      persistent = await navigator.storage.persisted();
    } catch {
      persistent = false;
    }
  }
  async function select(id: string, grant?: Grant) {
    const sameAddress = id === a;
    remote = grant;
    wrapped = undefined;
    if (grant?.kind === "paid" && !isTestnet)
      void reread(grant).catch(() => {});
    if (deadline && Date.now() >= deadline) w.lock();
    resetScreen();
    group = w.groupInfo(id);
    accounts = w.list();
    a = id;
    pendingHash = w.pending(id);
    seconds = w.timeout(id);
    verified = w.verified(id);
    name = grant ? alias(grant) : w.name(id);
    enrolled = w.enrolled(id);
    watch = !!grant || w.readonly(a);
    if (!watch) void protectStorage();
    if (!sameAddress) {
      cache = grant ? "Нет данных" : w.cached(a);
      assets = grant ? [] : w.assets(a);
    }
    records = [];
    loaded = false;
    ready = common = await w.focus(id, !grant);
    qr = await w.qr(a);
  }
  async function unlockApp(useDevice = false) {
    try {
      await w.unlockGroup(a, useDevice ? undefined : password);
      ready = common = true;
    } catch {
      throw new w.PaymentError(
        useDevice
          ? "Не удалось открыть группу. Введите пароль приложения."
          : "Проверьте пароль приложения или откройте кошелёк отдельно.",
      );
    } finally {
      password = "";
    }
  }
  async function unlock(device = false) {
    try {
      await w.unlock(a, device ? undefined : password);
    } catch {
      password = "";
      throw new w.PaymentError(
        device
          ? "Быстрый вход не выполнен. Используйте локальный пароль."
          : "Не удалось открыть кошелёк. Проверьте локальный пароль.",
      );
    }
    password = "";
    common = false;
    ready = true;
  }
  onMount(() => {
    const storage = (event: StorageEvent) => {
      if (a) pendingHash = w.pending(a);
      if (a && w.affectsAccess(a, event.key)) {
        lock();
        location.reload();
      }
    };
    window.addEventListener("storage", storage);
    const update = () => {
      if (ready && Date.now() >= deadline) lock();
    };
    document.addEventListener("visibilitychange", update);
    update();
    void run(async () => {
      try {
        applyTheme(w.theme());
      } catch {}
      accounts = w.list();
      const target = /^#watch=(G[A-Z2-7]{55})$/.exec(location.hash)?.[1];
      if (target && !isTestnet) {
        window.history.replaceState(
          window.history.state,
          "",
          location.pathname,
        );
        if (accounts.includes(target)) await select(target);
        else fromTelegram(target);
      } else if (accounts.length) await select(accounts[0]);
      else screen = "Добавить";
    });
    w.supportsDevice()
      .then((v) => (device = v))
      .catch(() => (device = false));
    return () => {
      window.removeEventListener("storage", storage);
      document.removeEventListener("visibilitychange", update);
      lock();
    };
  });

  let selectionVersion = 0;
  let pendingHash = $state(""),
    inFlight = $state(""),
    dismiss = $state(false);
  async function sendOrCheck(send: boolean) {
    if (inFlight || busy || updating) return;
    if (send ? !signed || pendingHash : !pendingHash) return;
    const source = a,
      version = selectionVersion;
    let view = screen;
    inFlight = source;
    status = "";
    dismiss = false;
    try {
      const mtlap = send && reviewingMtlap;
      const trust = send && trustDraft;
      const order = send ? orderDraft : undefined;
      if (send && order?.previous) {
        await currentOrder(source, order.previous);
        if (
          orderDraft !== order ||
          version !== selectionVersion ||
          view !== screen
        )
          return;
      }
      const request = send
        ? w.beginSubmission(source, signed, envelope?.raw)
        : { hash: pendingHash, response: w.checkPayment(pendingHash) };
      if (send) {
        pendingHash = request.hash;
        resetDraft();
        to = amount = memo = "";
        navigate("Кошельки");
        view = screen;
      }
      const outcome = await request.response;
      if (
        a !== source ||
        selectionVersion !== version ||
        screen !== view ||
        w.pending(source) !== request.hash
      )
        return;
      if (outcome === "unknown") {
        if (!send)
          status =
            "Horizon пока не подтвердил результат. Повторите проверку позже.";
        return;
      }
      w.forgetPayment(source, request.hash);
      if (mtlap && outcome === "confirmed" && ready && !remote) {
        try {
          await openMtlap();
        } catch {
          if (a === source && selectionVersion === version)
            status =
              "Подтверждено · " +
              request.hash +
              " · Обновите записи MTLAP вручную.";
          return;
        }
        if (a !== source || selectionVersion !== version) return;
      }
      if (trust && outcome === "confirmed" && canManageAssets) {
        navigate("Управление активами");
        trustCode = trustIssuer = "";
        try {
          await refresh();
        } catch {
          if (a === source && selectionVersion === version)
            status =
              "Подтверждено · " + request.hash + " · Обновите баланс вручную.";
          return;
        }
        if (a !== source || selectionVersion !== version) return;
      }
      if (order && outcome === "confirmed" && canManageAssets)
        navigate("Ордера");
      status =
        (outcome === "confirmed" ? "Подтверждено · " : "Платёж отклонён · ") +
        request.hash;
    } catch (error) {
      if (a === source && selectionVersion === version && screen === view)
        status =
          error instanceof w.PaymentError
            ? error.message
            : "Не удалось проверить платёж. Сверьте историю перед повтором.";
    } finally {
      inFlight = "";
      if (a === source) pendingHash = w.pending(a);
    }
  }
  function resetDraft() {
    clearRequest();
    orderDraft = undefined;
    reviewingMtlap = undefined;
    trustDraft = undefined;
    swapQuote = undefined;
    draft = envelope = undefined;
    signed = raw = "";
  }
  const attaching = $derived(screen === "Добавить ключ");
  const hasKey = $derived(accounts.includes(a) && !w.readonly(a));
  const telegramWatch = $derived(
    grants.some((g) => g.address === a && g.kind === "watch"),
  );
  let copying = $state<Awaited<ReturnType<typeof container.localCopy>>>();
  let quick = $state(false);
  const method =
    import.meta.env.VITE_ANDROID === "1" ? "Биометрия Android" : "Passkey";
  async function saved(id: string, pass: string) {
    const setup = quick;
    quick = false;
    if (setup) {
      try {
        await w.unlock(id, pass);
        await w.enroll(id);
      } catch {
        await select(id);
        status = "Ключ сохранён. Быстрый вход не настроен. Используйте пароль.";
        return false;
      } finally {
        w.lock();
      }
    }
    await select(id);
    return true;
  }
  async function receiveCopy() {
    const item = copying,
      pass = password;
    if (!item || item.address !== a || !watch) return;
    if (pass.length < 12 || pass.length > 256)
      throw new w.PaymentError("Введите пароль от 12 до 256 символов.");
    const version = selectionVersion;
    try {
      const value = await item.receive();
      if (version !== selectionVersion || item !== copying) return;
      await w.attach(item.address, value, pass);
      copying = undefined;
      if (await saved(item.address, pass))
        status = "Ключ сохранён на устройстве.";
    } catch (err) {
      if (err instanceof w.PaymentError) throw err;
      copying = undefined;
      throw new w.PaymentError(
        "Получить ключ не удалось. Начните перенос заново.",
      );
    } finally {
      password = "";
    }
  }
  async function add() {
    if (mode === "Наблюдение") {
      await select(await w.watch(to));
      return;
    }
    if (password.length < 12 || password.length > 256) {
      status = "Введите локальный пароль от 12 до 256 символов.";
      return;
    }
    if (attaching) {
      const pass = password;
      const id = a;
      if (!watch || remote?.kind === "free") return;
      const input = mode === "Импорт" ? secret : files?.[0];
      if (!input) return;
      try {
        await w.attach(id, input, password, recovery);
      } finally {
        secret = password = recovery = "";
        files = undefined;
      }
      if (!(await saved(id, pass))) return;
      status = "Ключ сохранён на устройстве. Откройте кошелёк для подписи.";
      return;
    }
    const id = await w.create(
      mode === "Импорт" ? secret : "",
      password,
      mode === "Из копии" ? files?.[0] : undefined,
      recovery,
    );
    if (!(await saved(id, password))) return;
    status = verified
      ? "Кошелёк восстановлен. Копия проверена."
      : !w.generated(id)
        ? "Ключ импортирован на устройство."
        : "Кошелёк добавлен. Откройте его и нажмите «Сделать копию».";
  }
  function short(id: string) {
    return id.slice(0, 4) + "…" + id.slice(-4);
  }
</script>

{#snippet protection()}
  <p>Защита хранилища · локальный пароль</p>
  {#if device}<label>
      <input type="checkbox" bind:checked={quick} /> Добавить быстрый вход · {method}
    </label>
    <p>Пароль останется доступен для входа.</p>
  {:else if import.meta.env.VITE_ANDROID === "1"}<p>
      Защищённая биометрия недоступна. Проверьте настройки отпечатка и Android
      System WebView.
    </p>{/if}
{/snippet}
<svelte:head>
  <title>{isTestnet ? "MTL · Testnet" : "MTL Wallet"}</title>
</svelte:head>

{#snippet signedActions()}
  <textarea aria-label="Подписанный XDR" readonly value={signed}></textarea>
  <button onclick={() => run(() => navigator.clipboard.writeText(signed))}>
    Копировать
  </button>
  {#if requestInfo?.target}
    {#if delivery === "ok"}
      <p role="status">Сервис подтвердил получение XDR.</p>
      {#if requestInfo.back}
        <a href={requestInfo.back} target="_blank" rel="noopener noreferrer">
          Вернуться на {new URL(requestInfo.back).host}
        </a>
      {/if}
    {:else if delivery === "unknown"}
      <p role="alert">
        Нет подтверждения от сервиса. Проверьте результат у получателя перед
        повтором.
      </p>
    {:else}
      <button disabled={!!delivery} onclick={() => run(sendCallback)}>
        Отправить XDR на {new URL(requestInfo.target).host}
      </button>
    {/if}
  {:else}
    <button
      disabled={!!pendingHash || !!inFlight}
      onclick={() => sendOrCheck(true)}
    >
      {isTestnet ? "Отправить в Testnet" : "Отправить в Stellar"}
    </button>
  {/if}
{/snippet}

{#snippet identity(label: string, id: string)}
  <details><summary>{label} · {short(id)}</summary><code>{id}</code></details>
{/snippet}

<svelte:window
  onpointerdown={activity}
  onkeydown={activity}
  onpagehide={lock}
  bind:online
/>
<main>
  <header>
    <b><img class="brand" src="/mark.svg" alt="" />MTL Wallet</b>
    <select
      class="theme"
      aria-label="Тема"
      value={theme}
      onchange={(e) => applyTheme(e.currentTarget.value)}
    >
      <option value="system">Системная</option><option value="dark">
        Тёмная
      </option><option value="light">Светлая</option>
    </select>{#if nextBuild}<button
        class="update-link"
        disabled={updating}
        onclick={() => document.querySelector("footer")?.scrollIntoView()}
      >
        Обновление ↓
      </button>{/if}{#if isTestnet}<strong>TESTNET</strong>{/if}
  </header>
  <fieldset disabled={busy || updating}>
    {#if incomingLink}
      <aside>
        <p>Получена ссылка SEP-7. Проверьте отправителя и данные операции.</p>
        {#if a && screen === "Кошельки" && (ready || canPay)}
          <button
            onclick={() => {
              navigate("Подписать");
              raw = incomingLink;
              incomingLink = "";
            }}
          >
            Открыть ссылку SEP-7
          </button>
        {:else}
          <p>Выберите и откройте кошелёк на вкладке «Кошельки».</p>
        {/if}
        <button onclick={() => (incomingLink = "")}>Отклонить ссылку</button>
      </aside>
    {/if}
    {#if a}
      <nav class="dock">
        {#each ["Кошельки", "История", "Настройки"] as item}
          <button
            class={{
              active:
                screen === item ||
                (item === "Кошельки" &&
                  [
                    "Получить",
                    "Перевод",
                    "Подписать",
                    "Обмен",
                    "Ордера",
                    "Управление активами",
                    "MTLAP",
                  ].includes(screen)),
            }}
            onclick={() => navigate(item)}
          >
            {item}
          </button>
        {/each}
        {#if ready}<button
            aria-label="Заблокировать"
            title="Заблокировать"
            onclick={lock}
          >
            <svg
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
            >
              <rect x="5" y="10" width="14" height="11" rx="3" /><path
                d="M8 10V7a4 4 0 0 1 8 0v3"
              />
            </svg>
          </button>{/if}
      </nav>
    {/if}
    {#if !online}<aside>
        Нет сети · доступны сохранённые данные и локальная подпись
      </aside>{/if}
    {#if a && !watch && screen === "Кошельки" && w.generated(a) && !verified}
      <aside>
        Сохраните копию нового кошелька вне приложения. {#if persistent === false}{"Постоянное хранение данных не подтверждено."}{/if}
      </aside>
    {/if}
    <div role="status">{busy ? "Подождите…" : status}</div>
    <Link
      importWatch={async (addresses) => {
        const existing = new Set(w.list());
        for (const id of addresses) if (!existing.has(id)) await w.watch(id);
        await select(addresses[0]);
        status =
          "Адреса из Telegram сохранены для наблюдения. Существующие ключи сохранены.";
      }}
      bind:registered
      bind:cloud
      bind:linking
      show={(!restoring && screen === "Добавить" && (isTestnet || choosing)) ||
        screen === "Настройки"}
      {change}
    />
    {#if cloud && screen === "Добавить" && !attaching}<Cloud
        bind:restoring
        {w}
        {select}
      />{/if}
    {#if screen === "Добавить" || attaching}
      {#if !restoring && (isTestnet || !linking)}
        <section>
          {#if attaching}
            <small>ЛОКАЛЬНАЯ ПОДПИСЬ</small>
            <h2>Добавить ключ</h2>
            <b>{name}</b><code>{a}</code>
            <p>
              Введите секрет именно этого адреса или восстановите его из копии
              MTL. Ключ останется в этом браузере. {#if isTestnet}Используйте
                только тестовый ключ.{/if}
            </p>
          {:else}
            <small>MTL · STELLAR</small>
            <h1>
              {a
                ? "Добавить кошелёк"
                : registered
                  ? "Локальный кошелёк"
                  : "Ваш первый кошелёк"}
            </h1>
            {#if isTestnet}
              <p>
                Только для тестовой сети. Используйте тестовые ключи без
                реальных средств.
              </p>
            {/if}
          {/if}
          {#if !attaching && choosing}
            {#if !a}<p>
                Создайте кошелёк или подключите существующий. Для просмотра
                баланса достаточно публичного адреса.
              </p>{/if}
            {#each modes as choice, index}
              <button
                class="choice"
                onclick={() => {
                  navigate("Добавить");
                  to = "";
                  mode = choice;
                  choosing = false;
                }}
              >
                {[
                  "Создать новый кошелёк",
                  "Ввести приватный ключ",
                  "Восстановить из файла",
                  "Ввести публичный ключ",
                ][index]}<span aria-hidden="true">›</span>
              </button>
            {/each}
          {:else}
            {#if telegram}
              <p>
                В боте выберите кошелёк → Настройки → Открыть в MTL Wallet. Или
                вставьте публичный адрес из бота ниже.
              </p>
              <p>
                Сверьте адрес с ботом перед добавлением. Для подписи выберите
                «Добавить ключ» после подключения. Для каждого кошелька
                повторите эти шаги.
              </p>
            {/if}
            {#if !isTestnet && !attaching}
              <button
                class="secondary"
                onclick={() => {
                  navigate("Добавить");
                  to = "";
                  telegram = false;
                  choosing = true;
                }}
              >
                ← Другие способы
              </button>
            {:else}
              <nav class="modes">
                {#each attaching ? modes.slice(1, 3) : modes as m}<button
                    class={{ active: mode === m }}
                    onclick={() => {
                      telegram = false;
                      mode = m;
                      to = "";
                      navigate(screen);
                    }}
                  >
                    {m}
                  </button>{/each}
              </nav>
            {/if}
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
                  {isTestnet ? "Тестовый секрет" : "Секретный ключ"}<input
                    placeholder="S…"
                    autocomplete="off"
                    autocapitalize="off"
                    spellcheck="false"
                    type="password"
                    bind:value={secret}
                  />
                </label>
                <p>
                  Для импорта нужен только локальный пароль. Passkey не
                  требуется.
                </p>{:else if mode === "Из копии"}
                <label>Файл<input type="file" bind:files /></label>
                <label>
                  Пароль копии<input type="password" bind:value={recovery} />
                </label>
                <p>
                  Задайте новый пароль для этого устройства. Он должен
                  отличаться от пароля копии.
                </p>
              {:else}<p>
                  Ключ хранится в этом браузере. После создания скачайте копию
                  на случай очистки данных.
                </p>{/if}
              {@render protection()}<label>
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
              {attaching
                ? "Сохранить ключ на устройстве"
                : [
                    "Создать кошелёк",
                    "Импорт ключа",
                    "Восстановить с новым локальным паролем",
                    "Наблюдать",
                  ][modes.indexOf(mode)]}
            </button>
          {/if}
          {#if attaching}<button
              class="secondary"
              onclick={() => navigate("Кошельки")}
            >
              Отмена
            </button>{/if}
        </section>
      {/if}
    {:else if a}
      <div class="row">
        <select
          aria-label="Аккаунт"
          value={remote?.grantId ?? a}
          onchange={(e) => {
            const id = e.currentTarget.value;
            const grant = grants.find((g) => g.grantId === id);
            run(() => select(grant?.address ?? id, grant));
          }}
        >
          {#each accounts as id}<option value={id}>
              {!remote && id === a ? name : w.name(id)} · {short(id)} · {w.readonly(
                id,
              )
                ? "Просмотр"
                : "Локальный"}
            </option>{/each}
          {#each grants as grant}<option value={grant.grantId}>
              {grant.grantId === remote?.grantId ? name : alias(grant)} · {short(
                grant.address,
              )}{#if grant.kind === "free"}
                · Free{:else if grant.kind === "watch"}
                · Только просмотр{/if}
            </option>{/each}
        </select>
        <button
          onclick={() => {
            lock();
            choosing = !isTestnet;
            telegram = false;
            to = "";
            mode = "Создать";
            navigate("Добавить");
          }}
        >
          + Добавить
        </button>
      </div>
      {#if pendingHash}
        <section class="receipt">
          {#if inFlight === a}
            <b>Ожидаем ответ Horizon…</b>
          {:else}
            <b>Статус неизвестен</b>
            <p>
              Платёж мог пройти. Проверьте его по хешу перед новой отправкой.
            </p>
          {/if}
          <code>{pendingHash}</code>
          {#if inFlight !== a}
            <button disabled={!!inFlight} onclick={() => sendOrCheck(false)}>
              Проверить статус
            </button>
            {#if dismiss}
              <p>
                Это не отменит платёж. Если он уже прошёл, новый перевод может
                списать средства ещё раз.
              </p>
              <button
                onclick={() => {
                  w.forgetPayment(a, pendingHash);
                  pendingHash = w.pending(a);
                  dismiss = false;
                }}
              >
                Убрать после сверки
              </button>
              <button onclick={() => (dismiss = false)}>Отмена</button>
            {:else}
              <button class="secondary" onclick={() => (dismiss = true)}>
                Я проверил историю
              </button>
            {/if}
          {/if}
        </section>
      {/if}
      {#if screen === "Кошельки"}
        {#if grants.some((g) => g.capabilities.includes("inbox"))}
          {#key grants}<Inbox
              bind:reviewing
              {grants}
              active={deviceReady || ready ? a : ""}
              local={accounts.filter((id) => !w.readonly(id))}
              {select}
              cosign={(id, raw) =>
                deviceReady && remote
                  ? container.deviceSign(remote, raw)
                  : w.cosign(id, raw)}
              sign={(id, raw) =>
                deviceReady && remote
                  ? container.deviceSign(remote, raw)
                  : w.approve(id, raw)}
              settled={async (source) => {
                if (source === a) await refresh();
              }}
              {run}
            />{/key}
        {/if}
        <article>
          {#if remote}<div class="server-name">
              {name}{#if remote.kind === "free"}
                · Free{:else if remote.kind === "watch"}
                · Только просмотр{/if}
            </div>{/if}
          <small>
            {remote
              ? canPay
                ? deviceReady
                  ? "НА УСТРОЙСТВЕ · PASSKEY"
                  : "СЕРВЕР · PASSKEY"
                : "СЕРВЕР · ПРОСМОТР"
              : watch
                ? "ТОЛЬКО ПРОСМОТР"
                : ready
                  ? "ЛОКАЛЬНЫЙ · ОТКРЫТ"
                  : "ЛОКАЛЬНЫЙ · ЗАКРЫТ"}
          </small>
          <h1>{cache.split(" · ")[0]}</h1>
          {#if cache.includes(" · ")}<time>
              {new Date(cache.split(" · ")[1]).toLocaleString("ru")}
            </time>{/if}
          {@render identity("Адрес", a)}
          <button
            class="refresh"
            onclick={() =>
              run(async () => {
                await refresh();
              })}
          >
            Обновить баланс
          </button>
          <div class="actions">
            <button onclick={() => navigate("Получить")}>
              <svg aria-hidden="true" viewBox="0 0 24 24">
                <path d="M18 6 6 18M6 7v11h11" />
              </svg>Получить
            </button>{#if ready || canPay}<button
                onclick={() => {
                  if (free) {
                    resetDraft();
                    asset =
                      assets.find(
                        (x) => x.transfer && x.issuer && x.issuer !== a,
                      )?.id ?? "";
                  }
                  navigate("Перевод");
                  void loadFunds();
                }}
              >
                <svg aria-hidden="true" viewBox="0 0 24 24">
                  <path d="M6 18 18 6M7 6h11v11" />
                </svg>Перевод
              </button>
              {#if canSwap}<button onclick={() => run(openSwap)}>
                  <svg aria-hidden="true" viewBox="0 0 24 24">
                    <path d="M3 8h18l-5-5M21 16H3l5 5" />
                  </svg>Обмен
                </button>{/if}
              <button onclick={() => navigate("Подписать")}>
                <svg aria-hidden="true" viewBox="0 0 24 24">
                  <path d="m4 16 12-12 4 4-12 12H4z" />
                </svg>Подписать
              </button>{/if}
            <button onclick={() => navigate("Ордера")}>
              <svg aria-hidden="true" viewBox="0 0 24 24">
                <path d="M5 19v-8M12 19V4M19 19V8" />
              </svg>Ордера
            </button>
            {#if assets.some((x) => x.code === "MTLAP" && x.issuer === "GCNVDZIHGX473FEI7IXCUAEXUJ4BGCKEMHF36VYP5EMS7PX2QBLAMTLA" && Number(x.value) > 0)}<button
                onclick={() => run(openMtlap)}
              >
                <svg aria-hidden="true" viewBox="0 0 24 24">
                  <path d="M3 18V6l9 10 9-10v12" />
                </svg>MTLAP
              </button>{/if}
          </div>
        </article>
        {#if common}<p>
            Один пароль · кошельков в группе — {group.members.length} · автоблокировка
            через {Math.min(
              seconds,
              ...group.members.map((id) => w.timeout(id)),
            )} с
          </p>{/if}
        {#if remote?.kind === "watch" || remote?.kind === "paid" || (!remote && watch)}
          <section>
            <b>Подпись на этом устройстве</b>
            {#if remote}<p>
                Настройки кошелька в Telegram сохранятся. Отзыв устройства не
                удалит локальный ключ.
              </p>{/if}
            {#if personalGrant && remote}
              {#if !wrapped}
                <p>Где хранить ключ? Исходный кошелёк в Telegram сохранится.</p>
                <button
                  onclick={() => run(() => startContainer(remote!, "remote"))}
                >
                  На сервере · получать при каждой подписи
                </button>
                {#if !hasKey}<button
                    onclick={() => run(() => startContainer(remote!, "local"))}
                  >
                    На устройстве · перенести из Telegram
                  </button>{/if}
              {:else}
                {#if wrapped.active}
                  <p>
                    Ключ зашифрован для этого устройства. Для подписи
                    потребуется сеть.
                  </p>
                {:else}
                  <p>
                    Откройте личный чат с ботом. Введите код только для своего
                    запроса в течение 5 минут.
                  </p>
                  {#if telegramLink("key_" + wrapped.rid)}<a
                      target="_blank"
                      rel="noreferrer"
                      href={telegramLink("key_" + wrapped.rid)}
                    >
                      Открыть Telegram
                    </a>{/if}
                  <code>/pwakey key_{wrapped.rid}</code>
                  <p>Код подтверждения · <strong>{wrapped.code}</strong></p>
                  {#if wrapped.mode === "local"}<label>
                      Новый локальный пароль от 12 символов<input
                        type="password"
                        autocomplete="new-password"
                        bind:value={password}
                      />
                    </label>{/if}
                  <button onclick={() => run(() => finishContainer(remote!))}>
                    Завершить подключение
                  </button>
                {/if}
                <button
                  class="secondary"
                  onclick={() =>
                    run(async () => {
                      if (
                        window.confirm(
                          "Удалить контейнер этого устройства? Исходный кошелёк в Telegram сохранится.",
                        )
                      ) {
                        const g = remote!;
                        await container.remove(g);
                        await reread(g);
                      }
                    })}
                >
                  Отключить контейнер
                </button>
              {/if}
            {:else if remote?.kind === "paid" && !isTestnet}
              <p>
                Для переноса через бота при привязке выберите «Заявки на
                подпись».
              </p>
            {/if}
            {#if !isTestnet && !remote && watch && !hasKey}
              {#if copying?.address === a}
                <p>
                  Для личного платного кошелька. В течение двух минут отправьте
                  команду боту и введите код только в своём чате.
                </p>
                {#if telegramLink(copying.rid)}<a
                    href={telegramLink(copying.rid)}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Открыть Telegram
                  </a>{/if}
                <code>/pwakey {copying.rid}</code>
                <p>Код подтверждения · {copying.code}</p>
                {@render protection()}
                <label>
                  Новый локальный пароль от 12 символов<input
                    type="password"
                    autocomplete="new-password"
                    bind:value={password}
                  />
                </label>
                <button onclick={() => run(receiveCopy)}>Получить ключ</button>
                <button
                  onclick={() => {
                    copying = undefined;
                    password = "";
                    quick = false;
                  }}
                >
                  Отменить перенос
                </button>
              {:else}<button
                  onclick={() =>
                    run(async () => {
                      const id = a;
                      copying = await container.localCopy(id);
                    })}
                >
                  Перенести ключ из Telegram без Passkey
                </button>{/if}
            {/if}
            {#if hasKey}
              <button onclick={() => run(() => select(a))}>
                Перейти к локальному кошельку
              </button>
            {:else}
              <button
                onclick={() => {
                  mode = "Импорт";
                  navigate("Добавить ключ");
                }}
              >
                Добавить ключ на устройстве
              </button>
            {/if}
          </section>
        {:else if !remote && telegramWatch}
          <p>Telegram · наблюдение. Подпись · это устройство.</p>
        {/if}
        {#if assets.length || canManageAssets}
          <section>
            <div class="assetHead">
              <h2>Активы</h2>
              {#if canManageAssets}<button
                  class="secondary"
                  aria-label="Управление активами"
                  onclick={() => run(openTrust)}
                >
                  Управление активами
                </button>{/if}
            </div>
            {#each assets as item}
              <div class="coin">
                <span
                  class="symbol"
                  style:background={"hsl(" +
                    item.code.charCodeAt(0) * 37 +
                    " 58% 36%)"}
                >
                  {item.id.startsWith("pool/")
                    ? "◉"
                    : item.code === "XLM"
                      ? "✦"
                      : item.code.slice(0, 2)}
                </span>
                <div>
                  <b>
                    {#if item.id.startsWith("pool/") && item.issuer}<Pool
                        id={item.issuer}
                      />{:else}{item.code}{/if} <span>{item.value}</span>
                  </b>
                  {#if item.issuer}{@render identity(
                      item.id.startsWith("pool/") ? "Пул" : "Эмитент",
                      item.issuer,
                    )}{:else}Stellar{/if}
                  {#if !item.transfer && !item.id.startsWith("pool/")}<small>
                      Недоступно для перевода
                    </small>{/if}
                </div>
              </div>
            {/each}
          </section>{/if}
        {#if ready && (verified || w.generated(a))}
          <div class="backup">
            <span>
              {verified ? "✓ Копия проверена" : "Копия не проверена"}
            </span><button onclick={() => navigate("Резервная копия")}>
              Сделать копию
            </button>
          </div>
        {/if}
      {:else if screen === "История"}
        <section>
          <h2>Последние 20 транзакций</h2>
          <button
            onclick={() =>
              run(async () => {
                const id = a;
                const next = await w.history(id);
                if (id !== a) return;
                records = next;
                loaded = true;
              })}
          >
            Загрузить историю
          </button>
          {#each records as row}
            <div class="line">
              {#each row.payments as move}
                <div
                  class={{ payment: true, incoming: move.direction === "in" }}
                >
                  <span>
                    {move.direction === "in"
                      ? "Получено"
                      : move.direction === "out"
                        ? "Отправлено"
                        : "Себе"}
                  </span>
                  <b>
                    {move.direction === "in"
                      ? "+"
                      : move.direction === "out"
                        ? "−"
                        : ""}{move.amount.includes(".")
                      ? move.amount.replace(/\.?0+$/, "")
                      : move.amount}
                    {move.code}
                  </b>
                </div>
                {@render identity(
                  move.direction === "in" ? "От" : "Кому",
                  move.counterparty,
                )}
                {#if move.issuer}{@render identity("Эмитент", move.issuer)}{/if}
              {:else}<b>
                  {row.success ? "Транзакция" : "Ошибка транзакции"}
                </b>{/each}
              <time>{row.date} · Операций · {row.count}</time>
              <details>
                <summary>Подробности</summary><code>
                  Источник · {row.source}
                </code><code>Хеш · {row.hash}</code>
              </details>
            </div>
          {:else}{#if loaded}<p>Транзакций пока нет</p>{/if}{/each}
        </section>
      {:else if screen === "Получить"}
        <section>
          <h2>Получить средства</h2>
          {#if !requesting}
            <img src={qr} alt="QR адреса" /><code>{a}</code><button
              onclick={() =>
                run(async () => {
                  await navigator.clipboard.writeText(a);
                  status = "Адрес скопирован";
                })}
            >
              Скопировать адрес
            </button>

            <button
              onclick={() => {
                requesting = true;
                status = "";
              }}
            >
              Запросить платёж
            </button>
          {:else if invoice}
            <img class="invoice" src={invoice.image} alt="Платёжный QR SEP-7" />
            <h3>
              {requestAmount.trim().replace(",", ".") ||
                "Сумму укажет отправитель"} · {requestAsset === "native"
                ? "XLM"
                : requestAsset.split(":")[0]}
            </h3>
            {#if requestMemo}<p>Memo · <bdi>{requestMemo}</bdi></p>{/if}
            <p>Получатель</p>
            <code>{a}</code>
            {#if requestAsset !== "native"}<p>Эмитент</p>
              <code>{requestAsset.split(":")[1]}</code>{/if}
            <button
              onclick={() =>
                run(async () => {
                  await navigator.clipboard.writeText(invoice!.uri);
                  status = "Ссылка SEP-7 скопирована";
                })}
            >
              Скопировать ссылку SEP-7
            </button>
            <a href={invoice.image} download="stellar-payment.png">
              Скачать QR
            </a>
            <button
              class="light"
              onclick={() => {
                invoice = undefined;
                status = "";
              }}
            >
              Изменить запрос
            </button>
          {:else}
            <label>
              Актив<select bind:value={requestAsset}>
                <option value="native">XLM · Stellar</option>
                {#each receiveTokens as token}<option value={token.id}>
                    {token.code} · {token.issuer?.slice(
                      0,
                      4,
                    )}…{token.issuer?.slice(-4)}
                  </option>{/each}
              </select>
            </label>
            {#if requestAsset !== "native"}<p>Эмитент</p>
              <code>{requestAsset.split(":")[1]}</code>{/if}
            <button
              class="light"
              onclick={() =>
                run(async () => {
                  await refresh();
                  if (
                    requestAsset !== "native" &&
                    !receiveTokens.some((x) => x.id === requestAsset)
                  ) {
                    requestAsset = "native";
                    requestAmount = "";
                    status =
                      "Актив больше недоступен. Проверьте выбор и сумму.";
                  }
                })}
            >
              Обновить список активов
            </button>
            <label>
              Сумма<input
                inputmode="decimal"
                placeholder="Укажет отправитель"
                bind:value={requestAmount}
              />
            </label>
            <label>
              Memo<input placeholder="Необязательно" bind:value={requestMemo} />
            </label>
            <p>
              <small>
                До 28 байт. Memo будет видно в ссылке и в сети после оплаты.
              </small>
            </p>
            <button onclick={() => run(createInvoice)}>Создать QR</button>
          {/if}
          {#if requesting}<button
              class="light"
              onclick={() => navigate("Получить")}
            >
              Показать QR адреса
            </button>{/if}
        </section>
      {:else if screen === "Настройки"}
        <section>
          <h2>Настройки кошелька</h2>
          <label>Название<input maxlength="32" bind:value={name} /></label>
          <button
            disabled={!name.trim()}
            onclick={() =>
              run(() => {
                if (remote) {
                  renameGrant(remote, name);
                  name = alias(remote);
                } else {
                  w.rename(a, name);
                  name = w.name(a);
                }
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
          {#each grants.filter((g) => cloud && ready && g.address === a && g.kind === "watch" && g.capabilities.includes("backup")) as g (g.grantId)}<Cloud
              {w}
              {a}
              {select}
              grant={g.grantId}
            />{/each}
          {#if ready}<GroupSettings
              {w}
              {a}
              {group}
              {run}
              device={device && import.meta.env.VITE_ANDROID !== "1"}
              done={(message) => {
                lock();
                status = message;
              }}
            />{/if}
          {#if ready}<button onclick={() => navigate("Резервная копия")}>
              Резервная копия
            </button>{/if}
          {#if remote}<p>
              Название хранится на этом устройстве. Доступны баланс, история и
              получение средств. {canPay
                ? deviceReady
                  ? "Каждая подпись требует Passkey и соединения с сервером."
                  : "Переводы токенов подтверждаются через Passkey."
                : "Серверная подпись отключена."}
            </p>{:else}<Security
              {w}
              {a}
              {watch}
              {ready}
              {run}
              {removed}
              {verified}
              bind:seconds
              bind:enrolled
              lock={(message) => {
                lock();
                status = message;
              }}
            />{/if}
        </section>
      {:else if screen === "MTLAP"}
        <section>
          <h2>MTLAP</h2>
          <button class="light" onclick={() => run(openMtlap)}>
            Обновить записи
          </button>
          {#each mtlapEntries as entry}
            <div class="line">
              <b>
                {entry.key.startsWith("RecommendToMTLA")
                  ? "Рекомендация"
                  : entry.key === "mtla_c_delegate"
                    ? "Делегирование C"
                    : "Делегирование A"}
              </b><code>{entry.value}</code>
            </div>
          {:else}<p>Записей MTLAP нет.</p>{/each}
          {#if ready && !remote}
            <label>
              Действие<select bind:value={mtlapAction}>
                <option value="recommend">Добавить рекомендацию</option>
                <option value="a">Делегирование A</option>
                <option value="c">Делегирование C</option>
              </select>
            </label>
            <label>
              Адрес получателя<input
                bind:value={mtlapAddress}
                placeholder="G…"
              />
            </label>
            <button
              disabled={!mtlapAddress.trim()}
              onclick={() => run(() => reviewMtlap(mtlapAddress.trim()))}
            >
              Проверить запись
            </button>
            {#if mtlapAction === "c"}<button
                onclick={() => run(() => reviewMtlap("ready"))}
              >
                Отметить готовность C
              </button>{/if}
            {#if mtlapAction !== "recommend"}<button
                class="light"
                onclick={() => run(() => reviewMtlap(null))}
              >
                Отозвать делегирование
              </button>{/if}
          {:else}<p>
              Редактирование доступно с открытым локальным ключом.
            </p>{/if}
        </section>
      {:else if screen === "Управление активами" && canManageAssets}
        <section>
          <h2>Добавить актив</h2>
          <label>
            Код актива<input
              bind:value={trustCode}
              autocapitalize="none"
              spellcheck="false"
              placeholder="DEMO"
            />
          </label>
          <label>
            Адрес эмитента<input
              bind:value={trustIssuer}
              autocapitalize="none"
              spellcheck="false"
              placeholder="G…"
            />
          </label>
          <p>
            Сверьте адрес эмитента. Один код могут использовать разные эмитенты.
          </p>
          <button
            onclick={() =>
              run(() => reviewTrust(trustCode, trustIssuer, false))}
          >
            Открыть линию доверия
          </button>
        </section>
        <section>
          <h2>Линии доверия</h2>
          <button class="light" onclick={() => run(refresh)}>
            Обновить баланс
          </button>
          {#each assets.filter((item) => item.issuer && item.issuer !== a && !item.id.startsWith("pool/")) as item}
            <div class="line">
              <b>{item.code} · {item.value}</b>
              {@render identity("Эмитент", item.issuer!)}
              {#if Number(item.value) === 0}
                <button
                  class="danger"
                  onclick={() =>
                    run(() => reviewTrust(item.code, item.issuer!, true))}
                >
                  Закрыть линию {item.code}
                </button>
              {:else}<small>Для закрытия нужен нулевой баланс.</small>{/if}
            </div>
          {:else}<p>Нет открытых линий доверия.</p>{/each}
        </section>
      {:else if screen === "Ордера"}
        <section>
          {#key a}
            <Orders
              account={a}
              editable={canManageAssets}
              tokenOnly={free}
              review={(draft) => {
                if (!canManageAssets || screen !== "Ордера") return;
                const view = w.inspectXdr(draft.raw, a);
                navigate("Подписать");
                orderDraft = draft;
                envelope = view;
              }}
            />
          {/key}
        </section>
      {:else if canSwap && screen === "Обмен"}
        <section>
          <h2>Обмен</h2>
          {#if !sellAssets.length || swapAssets.length < 2}
            <p>
              Для обмена нужны два доступных актива. Проверьте баланс и линии
              доверия.
            </p>
            <button onclick={() => run(openSwap)}>Обновить баланс</button>
          {:else}
            <label>
              Отдаю
              <select
                bind:value={sell}
                onchange={(e) => {
                  if (e.currentTarget.value === buy)
                    buy = swapAssets.find((x) => x.id !== buy)?.id ?? "";
                }}
              >
                {#each sellAssets as item}<option value={item.id}>
                    {item.code} · {item.value}
                  </option>{/each}
              </select>
            </label>
            {#if sell !== "native"}<code>
                Эмитент · {sell.split(":")[1]}
              </code>{/if}
            {#if sellAssets.some((x) => x.id === buy)}
              <button
                class="secondary"
                onclick={() => {
                  [sell, buy] = [buy, sell];
                  swapAmount = "";
                }}
              >
                Поменять местами
              </button>
            {/if}
            <label>
              Получаю
              <select bind:value={buy}>
                {#each swapAssets.filter((x) => x.id !== sell) as item}<option
                    value={item.id}
                  >
                    {item.code} · {item.value}
                  </option>{/each}
              </select>
            </label>
            {#if buy !== "native"}<code>
                Эмитент · {buy.split(":")[1]}
              </code>{/if}
            <label>
              Фиксирую
              <select bind:value={receive}>
                <option value={false}>Сумму продажи</option>
                <option value={true}>Сумму покупки</option>
              </select>
            </label>
            <label>
              {receive ? "Получить" : "Отдать"} · {swapAssets.find(
                (x) => x.id === (receive ? buy : sell),
              )?.code}
              <input
                aria-label="Сумма обмена"
                placeholder="0.0000000"
                inputmode="decimal"
                bind:value={swapAmount}
              />
            </label>
            <label>
              Проскальзывание, %<input
                inputmode="decimal"
                bind:value={slippage}
              />
            </label>
            <p>
              {receive ? "Максимальный расход" : "Минимальное получение"} будет указан
              до подписи. Открытые ордера сохраняются.
            </p>
            <button
              disabled={!swapAmount.trim()}
              onclick={() => run(calculateSwap)}
            >
              Рассчитать обмен
            </button>
          {/if}
        </section>
      {:else if (ready || canPay) && screen === "Подписать"}
        <section>
          <h2>
            {signed
              ? "Подпись добавлена"
              : trustDraft
                ? trustDraft.close
                  ? "Проверьте закрытие линии"
                  : "Проверьте открытие линии"
                : orderDraft
                  ? orderDraft.cancel
                    ? "Проверьте отмену"
                    : "Проверьте ордер"
                  : swapQuote
                    ? "Проверьте обмен"
                    : "Подписать XDR или SEP-7"}
          </h2>
          <p>Подписант · {free ? "Сервер" : "На устройстве"}</p>
          <code>{a}</code>
          {#if !envelope}
            <label>
              Транзакция · {networkLabel}
              <textarea
                aria-label="XDR"
                placeholder="Вставьте XDR или web+stellar:…"
                oninput={() => {
                  clearRequest();
                  status = "";
                }}
                bind:value={raw}
                spellcheck="false"></textarea>
            </label>
            {#if import.meta.env.VITE_ANDROID === "1"}
              <label>
                Импорт XDR из файла
                <input
                  type="file"
                  onchange={(event) => {
                    const field = event.currentTarget;
                    const file = field.files?.[0];
                    field.value = "";
                    if (!file) return;
                    const version = selectionVersion;
                    void run(async () => {
                      if (file.size > 65536)
                        throw new w.PaymentError("Файл XDR больше 64 КиБ.");
                      const text = (await file.text()).trim();
                      if (!/^[A-Za-z0-9+/]+={0,2}$/.test(text))
                        throw new w.PaymentError(
                          "Нужен текстовый XDR в формате Base64.",
                        );
                      if (
                        version !== selectionVersion ||
                        screen !== "Подписать"
                      )
                        return;
                      clearRequest();
                      raw = text;
                    });
                  }}
                />
              </label>
            {/if}
            <Scan
              receive={(value) => {
                if (!busy) {
                  clearRequest();
                  raw = value;
                  status = "";
                }
              }}
            />
            {#if hints?.needsAmount}<label>
                Сумма перевода<input
                  inputmode="decimal"
                  bind:value={requestedAmount}
                />
              </label>{/if}
            {#if hints?.missingNetwork}<label>
                <input type="checkbox" bind:checked={acceptNetwork} /> Сеть не
                указана. Использовать {networkLabel}
              </label>{/if}
            <p>
              {free
                ? canSwap
                  ? "Сервер принимает одну операцию. Перевод токена, обмен, ордер или трастлайн."
                  : "Сервер принимает одиночный платёж."
                : "Можно добавить подпись к уже подписанной транзакции."}
            </p>
            <button disabled={!raw.trim()} onclick={() => run(reviewInput)}>
              {isUri ? "Проверить SEP-7" : "Проверить XDR"}
            </button>
          {:else}
            {#if requestInfo}
              <p>
                {requestInfo.domain
                  ? "Подпись запроса проверена · " + requestInfo.domain
                  : "Источник SEP-7 не подтверждён"}
              </p>
              {#if requestInfo.replaced}<p>
                  Источник и номер транзакции заменены для выбранного кошелька.
                </p>{/if}
              {#if requestInfo.target}
                <p>
                  Сервис получит подписанный XDR и сможет отправить его в сеть.
                </p>
                <code>
                  {new URL(requestInfo.target).origin}{new URL(
                    requestInfo.target,
                  ).pathname}
                </code>
              {/if}
            {/if}
            {#if reviewingMtlap}<p>Запись MTLAP</p>
              <code>{reviewingMtlap}</code>{/if}
            {#if trustDraft}
              {#if trustDraft.close}<p>
                  После закрытия вы не сможете получать этот актив до повторного
                  открытия линии.
                </p>
              {:else}<p>
                  Дополнительный резерв · {trustDraft.reserve} XLM. Линия открывается
                  с максимальным лимитом. Эмитент может потребовать авторизацию.
                </p>{/if}
            {/if}
            {#if orderDraft}
              {#if orderDraft.previous}
                <p>
                  Ордер № {orderDraft.previous.id} · остаток {orderDraft
                    .previous.amount}
                  {orderDraft.sell} по цене {orderDraft.previous.price}
                  {orderDraft.buy}
                </p>
              {/if}
              {#if orderDraft.cancel}
                <p>
                  После отправки неисполненный остаток будет снят с продажи.
                </p>
              {:else}
                <p>
                  Цена за 1 {orderDraft.sell} · {orderDraft.price}
                  {orderDraft.buy}
                </p>
                <p>
                  При полном исполнении по этой цене ≈ {orderDraft.estimate}
                </p>
              {/if}
            {/if}
            {#if swapQuote}
              <h3>
                {swapQuote.sent}
                {swapQuote.from} → {swapQuote.received}
                {swapQuote.to}
              </h3>
              <p>
                1 {swapQuote.from}
                {swapQuote.rate}
                {swapQuote.to} · проскальзывание {swapQuote.slippage}%
              </p>
              <p>{swapQuote.limit}</p>
              <p>
                {swapQuote.direct
                  ? "Прямой обмен"
                  : "Через промежуточные активы"}
              </p>
            {/if}
            <p>Источник транзакции</p>
            <code>{envelope.source}</code>
            {#if envelope.source !== a}<p>
                Источник отличается от подписанта. Проверьте, чьи средства
                расходует каждая операция.
              </p>{/if}
            <p>Комиссия до {envelope.feeXlm} XLM ({envelope.fee} stroop)</p>
            {#if envelope.highFee}<aside role="alert">
                Высокая комиссия. Проверьте сумму перед подписанием.
              </aside>{/if}
            <p>Номер транзакции · {envelope.sequence}</p>
            <p>Срок · {envelope.expires}</p>
            <p>Memo · <bdi>{envelope.note}</bdi></p>
            <p>Подписей в XDR · {envelope.count + (signed ? 1 : 0)}</p>
            {#if envelope.count}<p>
                Прежние подписи сохраняются. Их действительность и достаточность
                не проверены.
              </p>{/if}
            {#each envelope.operations as op, i}
              <div class="operation">
                <h3>{i + 1}. {op.title}</h3>
                <p>Источник</p>
                <code>{op.from}</code>
                {#each op.lines as line}<p><bdi>{line}</bdi></p>{/each}
              </div>
            {/each}
            {#if !remote && !requestInfo && !orderDraft && !swapQuote && !trustDraft && !reviewingMtlap}<p>
                Для внешнего XDR баланс, номер и линии доверия в сети не
                проверяются.
              </p>{/if}
            <p>Хеш · {networkLabel}</p>
            <code>{envelope.hash}</code>
            {#if signed}
              {@render signedActions()}
            {:else}
              <p>Подпись не отправит транзакцию в сеть.</p>
              <button
                onclick={() =>
                  run(async () => {
                    const current = envelope!;
                    if (
                      current.highFee &&
                      !window.confirm(
                        "Подписать транзакцию с комиссией до " +
                          current.feeXlm +
                          " XLM?",
                      )
                    )
                      return;
                    if (orderDraft?.previous) {
                      await currentOrder(a, orderDraft.previous);
                      if (envelope !== current || !canManageAssets) return;
                    }
                    const result = remote
                      ? await signGrant(remote, current.raw)
                      : w.cosign(a, current.raw);
                    if (envelope === current && screen === "Подписать")
                      signed = result;
                  })}
              >
                {remote ? "Подтвердить с Passkey" : "Добавить подпись"}
              </button>
            {/if}
            <button
              onclick={() => {
                if (reviewingMtlap) navigate("MTLAP");
                else if (trustDraft) navigate("Управление активами");
                else if (orderDraft) navigate("Ордера");
                else if (swapQuote) navigate("Обмен");
                else resetDraft();
                status = "";
              }}
            >
              {reviewingMtlap
                ? "К MTLAP"
                : trustDraft
                  ? "К активам"
                  : orderDraft
                    ? "К ордерам"
                    : swapQuote
                      ? "К параметрам обмена"
                      : "Новый XDR"}
            </button>
          {/if}
        </section>
      {:else if (ready || canPay) && screen === "Перевод"}<section>
          {#if !draft}
            <h2>Перевод</h2>
            <label>
              Актив<select bind:value={asset} onchange={resetDraft}>
                {#if !free}<option value="native">
                    XLM · Stellar
                  </option>{:else}<option disabled value="">
                    Выберите токен
                  </option>{/if}
                {#each assets.filter((x) => x.transfer && x.issuer && x.issuer !== a) as item}<option
                    value={item.id}
                  >
                    {item.code} · {item.issuer}
                  </option>{/each}
              </select>
            </label>
            {#if asset && asset !== "native"}<code>
                Эмитент · {assets.find((x) => x.id === asset)?.issuer}
              </code>{/if}
            {#if free}<p>
                Бесплатный кошелёк · можно переводить только токены. XLM нужны
                для комиссии.
              </p>{/if}<button onclick={loadFunds}> Обновить активы </button>

            {#if selected}
              <p>
                <span>Баланс · {selected.value} {selected.code}</span><br
                /><span>В ордерах · {selected.locked} {selected.code}</span><br
                /><span>
                  Доступно · {amountText(selected.max)}
                  {selected.code}
                </span>
              </p>
              {#if !funds?.funded}<p>
                  Недостаточно XLM для резерва и комиссии.
                </p>{/if}
              <button
                disabled={!selected.max}
                onclick={() => {
                  resetDraft();
                  amount = amountText(selected.max);
                }}
              >
                Максимум
              </button>
            {:else if !funds}<p>{fundsStatus}</p>{/if}
            <p>Текстовый Memo виден всем. Комиссия 0.0000100 XLM.</p>
            <input
              oninput={resetDraft}
              aria-label="Получатель"
              placeholder="Адрес G…"
              bind:value={to}
            />
            <input
              oninput={resetDraft}
              aria-label="Сумма"
              inputmode="decimal"
              placeholder="0.0000000"
              bind:value={amount}
            /><label>
              Memo · до 28 байт<input bind:value={memo} oninput={resetDraft} />
            </label>
            <button
              onclick={() =>
                run(async () => {
                  const current = remote?.grantId;
                  const built = await w.build(a, to, amount, asset, memo);
                  if (current !== remote?.grantId || screen !== "Перевод")
                    return;
                  raw = built;
                  draft = w.review(raw, a);
                  signed = "";
                })}
            >
              Подготовить
            </button>
          {:else}
            <button
              onclick={() => {
                draft = undefined;
                signed = "";
              }}
            >
              Вернуться к вводу
            </button>
            <h2>{signed ? "Платёж подписан" : "Проверьте платёж"}</h2>
            <p>Отправитель</p>
            <code>{a}</code>
            <p>Получатель</p>
            <code>{draft.to}</code>
            <h2>{draft.amount} {draft.code}</h2>
            {#if draft.issuer}<code>Эмитент · {draft.issuer}</code>{:else}<p>
                Нативный XLM
              </p>{/if}
            <p>
              Memo · <bdi>
                {draft.memo ? JSON.stringify(draft.memo) : "нет"}
              </bdi>
            </p>

            <p>
              Комиссия 0.0000100 XLM · № {draft.sequence} · до {draft.expires}
            </p>
            {#if signed}
              {@render signedActions()}
            {:else}
              <button
                onclick={() =>
                  run(async () => {
                    const current = draft!;
                    const grant = remote;
                    const result = grant
                      ? await signGrant(grant, current.raw)
                      : w.approve(a, current.raw);
                    if (draft === current && remote?.grantId === grant?.grantId)
                      signed = result;
                  })}
              >
                {remote ? "Подтвердить с Passkey" : "Подтвердить и подписать"}
              </button>
            {/if}
          {/if}
        </section>
      {:else if ready && screen === "Резервная копия"}<section>
          <h2>Резервная копия</h2>
          {@render identity("Кошелёк", a)}
          {#if verified}<p>
              ✓ Копия проверена {new Date(verified).toLocaleString("ru")}. Не
              удаляйте проверенный файл.
            </p>{/if}
          <nav>
            <button
              class={{ active: !checking }}
              onclick={() => {
                navigate("Резервная копия");
              }}
            >
              1. Скачать
            </button>
            <button
              class={{ active: checking }}
              onclick={() => {
                navigate("Резервная копия");
                checking = true;
              }}
            >
              2. Проверить
            </button>
          </nav>
          {#if checking}
            <p>
              Выберите сохранённый файл и введите его пароль заново. Проверка
              выполняется на устройстве и не заменяет кошелёк.
            </p>
            <label>Файл копии<input type="file" bind:files /></label>
            <label>
              Пароль копии<input type="password" bind:value={recovery} />
            </label>
            <button
              disabled={!files?.length || !recovery}
              onclick={() =>
                run(async () => {
                  await w.verify(a, files![0], recovery);
                  verified = w.verified(a);
                  navigate("Кошельки");
                  status = "Копия проверена. Храните файл и пароль отдельно.";
                })}
            >
              Проверить файл
            </button>
          {:else}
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
                  if (!ready) return;
                  checking = true;
                  recovery = "";
                  status =
                    import.meta.env.VITE_ANDROID === "1"
                      ? "Файл сохранён. Выберите его для проверки. Храните пароль отдельно."
                      : "Проверьте файл mtl-wallet.json в загрузках. Храните пароль отдельно.";
                })}
            >
              Скачать копию
            </button>{/if}
        </section>{/if}
      {#if !ready && !watch && screen !== "Получить"}
        <section>
          {#if group.joined && !personal}
            <b>Один пароль · кошельков в группе — {group.members.length}</b>
            <label>
              Пароль приложения<input type="password" bind:value={password} />
            </label>
            <button onclick={() => run(() => unlockApp())}>
              Открыть группу
            </button>
            {#if group.device}<button
                onclick={() => run(() => unlockApp(true))}
              >
                Открыть группу с Passkey
              </button>{/if}
          {:else}
            <label>
              Локальный пароль<input type="password" bind:value={password} />
            </label>
            <button onclick={() => run(() => unlock())}>Открыть</button>
            {#if !verified && w.generated(a)}<button
                class="secondary"
                onclick={() =>
                  run(async () => {
                    await unlock();
                    navigate("Резервная копия");
                  })}
              >
                Открыть и сделать копию
              </button>{/if}
            {#if device && enrolled}<button
                onclick={() => run(() => unlock(true))}
              >
                Войти с помощью устройства
              </button>{/if}
            <p>Откройте кошелёк для переводов и резервного копирования.</p>
          {/if}
          {#if group.joined}<button
              class="secondary"
              onclick={() => {
                personal = !personal;
                password = status = "";
              }}
            >
              {personal
                ? "Вернуться к общему входу"
                : "Открыть только этот кошелёк"}
            </button>{/if}
        </section>
      {/if}
    {/if}
  </fieldset>
  <footer>
    {isTestnet
      ? "Stellar Testnet · Только тестовые средства"
      : "Stellar"}{#if import.meta.env.VITE_ANDROID !== "1"}<Updates
        lock={() => {
          if (a) lock();
        }}
        bind:updating
        bind:next={nextBuild}
        safe={!busy &&
          !inFlight &&
          !linking &&
          !reviewing &&
          !restoring &&
          (screen === "Кошельки" ||
            (!a &&
              screen === "Добавить" &&
              !secret &&
              !password &&
              !recovery &&
              !to &&
              !files))}
      />{/if}
  </footer>
</main>

<style>
  :global(body) {
    margin: 0;
    color: light-dark(#152e40, #eff6ff);
    background: light-dark(#f2f5f8, #0d1824);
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
  .update-link {
    padding: 6px 8px;
    font-size: 12px;
    margin-left: auto;
    white-space: nowrap;
  }
  @media (max-width: 410px) {
    header:has(.update-link) {
      flex-wrap: wrap;
    }
    header:has(.update-link) b {
      font-size: 16px;
    }
  }
  header {
    justify-content: space-between;
    margin-bottom: 10px;
    font-size: 22px;
    letter-spacing: -0.6px;
  }
  strong,
  small {
    font-style: normal;
    font-weight: 750;
    letter-spacing: 1px;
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
    background: light-dark(white, #192938);
    border-radius: 24px;
    margin: 16px 0;
    box-shadow: 0 5px 20px #13364608;
  }
  article {
    color: white;
    text-align: center;
    background: linear-gradient(135deg, #10334a, #135766);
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
  .invoice {
    width: 100%;
    max-width: 360px;
    image-rendering: pixelated;
  }
  a[download] {
    display: block;
    margin: 16px 0;
    color: light-dark(#00675f, #82eed6);
  }
  img {
    width: 210px;
    max-width: 100%;
    display: block;
    margin: auto;
  }
  p,
  footer {
    color: light-dark(#516779, #b2c4d6);
    font-size: 14px;
  }
  footer {
    text-align: center;
    margin: 24px 0;
  }
  input[type="checkbox"] {
    width: auto;
    vertical-align: middle;
    margin-right: 6px;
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
    background: light-dark(white, #192938);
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
    justify-content: space-between;
    margin-bottom: 12px;
    gap: 4px;
  }
  nav button {
    color: light-dark(#365565, #b2c4d6);
    background: transparent;
    padding: 10px clamp(4px, 2vw, 10px);
    font-size: clamp(12px, 3.5vw, 14px);
  }
  nav .active {
    background: light-dark(#d6f1e8, #22534f);
    color: light-dark(#114c44, #82eed6);
  }
  [role="status"]:not(:empty),
  aside {
    position: sticky;
    top: 0;
    background: light-dark(#fff1cb, #553e1a);
    padding: 14px;
    border-radius: 12px;
  }
  .line {
    border-top: 1px solid #dae3e8;
    padding: 16px 0;
    margin-top: 12px;
  }
  .line code {
    margin: 6px 0;
  }
  bdi {
    white-space: pre-wrap;
  }
  summary {
    cursor: pointer;
    font-size: 13px;
    padding: 5px 0;
  }
  details code {
    margin: 6px 0;
  }
  section summary,
  time {
    color: light-dark(#516779, #b2c4d6);
  }
  article time {
    color: #c4ede5;
  }
  article .refresh {
    background: transparent;
    color: #c4ede5;
    text-decoration: none;
    font-size: 12px;
    padding: 3px 0;
  }
  article details {
    margin: 0;
  }
  .actions,
  .backup,
  .payment {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }
  .operation {
    border-top: 1px solid #dae5e4;
    overflow-wrap: anywhere;
  }
  .actions {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    align-items: stretch;
    margin-top: 14px;
  }
  .actions button {
    background: #ffffff18;
    color: white;
    padding: 10px 4px;
    margin: 0;
    overflow-wrap: normal;
    font-size: 13px;
  }
  .backup {
    font-size: 14px;
    padding: 5px 12px;
    border-radius: 16px;
    background: light-dark(#e1efee, #24474c);
  }
  .backup button {
    background: none;
    color: light-dark(#12615e, #82eed6);
    padding: 9px 0;
  }
  .incoming b {
    color: light-dark(#097456, #82eed6);
  }
  .payment {
    flex-wrap: wrap;
  }
  nav svg {
    display: block;
  }
  .secondary {
    background: light-dark(#e1efee, #24474c);
    color: light-dark(#12615e, #82eed6);
  }
  @media (max-width: 540px) {
    .modes {
      display: grid;
      grid-template-columns: 1fr 1fr;
    }
    .modes button {
      margin: 0;
    }
  }
  .server-name {
    font-weight: 650;
    max-width: 75%;
    margin-bottom: 4px;
  }

  :global(html) {
    color-scheme: light dark;
  }
  :global(html[data-theme="dark"]) {
    color-scheme: dark;
  }
  :global(html[data-theme="light"]) {
    color-scheme: light;
  }
  main {
    padding-bottom: calc(94px + env(safe-area-inset-bottom));
  }
  header {
    flex-wrap: wrap;
    font-size: 18px;
  }
  .brand {
    width: 34px;
  }
  .theme {
    width: auto;
    font-size: 13px;
    padding: 8px;
  }
  .choice {
    display: flex;
    justify-content: space-between;
    align-items: center;
    width: 100%;
    background: light-dark(#e8f2f6, #273c50);
    color: inherit;
    padding: 14px;
    text-align: left;
  }
  .choice span {
    font-size: 20px;
  }
  .dock {
    position: fixed;
    z-index: 5;
    bottom: env(safe-area-inset-bottom);
    left: 50%;
    transform: translateX(-50%);
    width: min(92%, 640px);
    box-sizing: border-box;
    padding: 6px;
    border-radius: 20px;
    background: light-dark(#fff, #1e3042);
    box-shadow: 0 4px 28px #041a3433;
  }
  .dock button {
    flex: auto;
  }
  .actions svg {
    display: block;
    width: 22px;
    margin: 0 auto 5px;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.7;
    stroke-linejoin: round;
    stroke-linecap: round;
  }
  .assetHead {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
  }
  .assetHead button {
    font-size: 12px;
    padding: 8px;
  }
  .coin {
    display: grid;
    grid-template-columns: 40px minmax(0, 1fr);
    gap: 12px;
    align-items: start;
    padding: 13px 0;
    font-size: 13px;
  }
  .coin + .coin {
    border-top: 1px solid #8299ae38;
  }
  .symbol {
    display: grid;
    place-items: center;
    border-radius: 50%;
    aspect-ratio: 1;
    color: #fff;
    font-weight: 700;
    font-size: 16px;
  }
  .coin b {
    font-size: 16px;
    flex-wrap: wrap;
    gap: 4px;
  }
  .coin b span {
    margin-left: auto;
    font-variant-numeric: tabular-nums;
  }
  .coin summary {
    padding: 0;
  }
  .row select {
    min-width: 0;
  }
  article h1 {
    font-variant-numeric: tabular-nums;
    font-size: clamp(26px, 7.6vw, 38px);
  }
  @media (max-width: 480px) {
    article {
      padding: 16px 10px;
    }
    .actions {
      grid-template-columns: repeat(3, 1fr);
      gap: 5px;
    }
    .actions button {
      font-size: 12px;
    }
  }
</style>
