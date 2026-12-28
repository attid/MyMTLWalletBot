<script lang="ts">
  import type { wallet } from "./wallet";
  type Wallet = ReturnType<typeof wallet>;
  type Action = Parameters<Wallet["configureGroup"]>[1];
  let {
    w,
    a,
    group,
    device,
    run,
    done,
  }: {
    w: Wallet;
    a: string;
    group: ReturnType<Wallet["groupInfo"]>;
    device: boolean;
    run: (fn: () => Promise<void>) => Promise<void>;
    done: (message: string) => void;
  } = $props();
  let action = $state<Action>(),
    local = $state(""),
    pass = $state(""),
    next = $state(""),
    repeat = $state("");
  const first = $derived(group.members.length === 0);
  const joining = $derived(action === "join");
  const changing = $derived(action === "change");
  function show(value?: Action) {
    action = value;
    local = pass = next = repeat = "";
  }
  async function save() {
    if (!action) return;
    const op = action;
    try {
      await w.configureGroup(a, op, local, pass, next);
      done(
        {
          join: "Кошелёк добавлен в общий вход.",
          leave: "Кошелёк отключён от общего входа.",
          enable: "Общий вход с Passkey настроен.",
          disable: "Общий вход с Passkey отключён.",
          change: "Пароль приложения изменён.",
        }[op],
      );
    } finally {
      local = pass = next = repeat = "";
    }
  }
</script>

<div>
  <b>Один пароль для нескольких кошельков</b>
  <p>
    {group.joined ? "Кошелёк в группе." : "Кошелёк открывается отдельно."} Один пароль
    приложения открывает выбранные кошельки в этом браузере. У каждого остаётся свой
    локальный пароль.
  </p>
  {#if group.members.length}
    <small>В группе · {group.members.length}</small>
    {#each group.members as id}<p>
        {w.name(id)} · {id.slice(0, 5)}…{id.slice(-5)}
      </p>{/each}
  {/if}
  {#if !action}
    {#if !group.joined}
      <button onclick={() => show("join")}>
        {first ? "Настроить общий вход" : "Добавить в общий вход"}
      </button>
    {:else}
      {#if group.device}<button onclick={() => show("disable")}>
          Отключить общий Passkey
        </button>
      {:else if device}<button onclick={() => show("enable")}>
          Настроить общий Passkey
        </button>
      {:else}<p>
          Для Passkey нужен PRF. На этом устройстве доступен пароль приложения.
        </p>{/if}
      <button onclick={() => show("change")}>Сменить пароль приложения</button>
      <button onclick={() => show("leave")}>Исключить из общего входа</button>
    {/if}
  {:else}
    {#if joining || action === "leave"}<label>
        Локальный пароль кошелька<input type="password" bind:value={local} />
      </label>{/if}
    {#if action === "leave"}
      <p>
        После отключения прежний локальный пароль останется действительным. При
        удалении последнего участника общий вход сбросится.
      </p>
    {:else}
      {#if first}<p>
          Выберите пароль от 12 до 256 символов. Храните его отдельно от паролей
          резервных копий.
        </p>{/if}
      <label>
        Пароль приложения<input
          type="password"
          maxlength="256"
          bind:value={pass}
        />
      </label>
      {#if changing}<label>
          Новый пароль приложения<input
            type="password"
            maxlength="256"
            bind:value={next}
          />
        </label>{/if}
      {#if first || changing}
        <label>
          Повторите пароль приложения<input
            type="password"
            maxlength="256"
            bind:value={repeat}
          />
        </label>
        {#if repeat && repeat !== (changing ? next : pass)}<p>
            Пароли не совпадают
          </p>{/if}
      {/if}
    {/if}
    <button
      class="save"
      disabled={((joining || action === "leave") && !local) ||
        (action !== "leave" && pass.length < 12) ||
        ((first || changing) &&
          (repeat.length < 12 || repeat !== (changing ? next : pass)))}
      onclick={() => run(save)}
    >
      Подтвердить изменения
    </button>
    <button onclick={() => show()}>Отмена</button>
  {/if}
</div>

<style>
  div {
    background: light-dark(#f2f7f8, #243849);
    border-radius: 16px;
    padding: 16px;
    margin: 16px 0;
    font-size: 14px;
  }
  p {
    color: light-dark(#425b69, #b2c4d6);
    margin: 7px 0;
  }
  label {
    display: block;
    margin-top: 10px;
  }
  button,
  input {
    font: inherit;
    box-sizing: border-box;
    width: 100%;
    border: 1px solid #d6e1e5;
    border-radius: 12px;
    padding: 12px;
    margin-top: 7px;
    background: light-dark(white, #192938);
    color: light-dark(#152e40, #eff6ff);
  }
  button {
    color: light-dark(#106761, #82eed6);
    font-weight: 650;
    cursor: pointer;
  }
  .save {
    background: #106761;
    color: white;
  }
  button:disabled {
    opacity: 0.5;
  }
</style>
