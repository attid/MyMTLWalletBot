import { Transaction, Networks } from "@stellar/stellar-sdk/base";
import { seal } from "./src/lib/vault";
import { test, expect } from "@playwright/test";
import { key, payment, signedHash } from "./src/lib/domain";
test("offline payment and recovery", async ({ page, context, browser }) => {
  page.on("pageerror", (e) => console.log(e.message));
  const k = key(),
    a = k.publicKey(),
    pass = "test-only-password";
  await page.route("https://horizon-testnet.stellar.org/**", (r) =>
    r.fulfill({
      json:
        r.request().method() === "POST"
          ? {
              successful: true,
              hash: signedHash(
                new URLSearchParams(r.request().postData()!).get("tx")!,
                a,
              ),
            }
          : {
              account_id: a,
              sequence: "1",
              balances: [{ asset_type: "native", balance: "10.0000000" }],
            },
    }),
  );
  await page.addInitScript(() => {
    Object.defineProperty(window, "PublicKeyCredential", { value: undefined });
    Object.defineProperty(navigator, "credentials", { value: undefined });
  });
  await page.goto("/");
  const password = page.getByLabel(/Локальный пароль/);
  await page.getByRole("button", { name: "Импорт", exact: true }).click();
  await password.fill(pass);
  await page.getByLabel("Тестовый секрет").fill(" " + k.secret() + " ");
  await page.getByText("Импорт ключа").click();
  await page.getByText("Обновить баланс").click({ timeout: 5000 });
  await expect(page.getByText(/10.0000000 XLM/)).toBeVisible();
  expect(await page.evaluate(() => JSON.stringify(localStorage))).not.toContain(
    k.secret(),
  );
  await page.evaluate(async () => {
    await navigator.serviceWorker.ready;
  });
  const external = await context.newPage();
  await external.route("https://source.invalid/", (r) =>
    r.fulfill({ contentType: "text/html", body: "<textarea></textarea>" }),
  );
  await external.goto("https://source.invalid/");
  await external
    .locator("textarea")
    .fill(payment(a, "1", key().publicKey(), "1"));
  expect(await external.evaluate(() => localStorage.length)).toBe(0);
  const imported = await external.locator("textarea").inputValue();
  await external.close();
  await context.setOffline(true);
  await page.reload();
  await expect(page.getByText(/10.0000000 XLM/)).toBeVisible();
  await password.fill(pass);
  await page.getByText("Открыть", { exact: true }).click();
  await page.getByText("Подписать", { exact: true }).click();
  await page.getByLabel("XDR", { exact: true }).fill(imported);
  await page.getByText("Проверить XDR").click();
  await expect(page.getByText(/Для внешнего XDR/)).toBeVisible();
  await page.getByText("Добавить подпись").click();
  await expect(page.getByLabel("Подписанный XDR")).not.toHaveValue("");
  await context.setOffline(false);
  await page.getByText("Отправить в Testnet").click();
  await expect(page.getByText(/Подтверждено/)).toBeVisible();
  await context.setOffline(true);
  await page.getByText("Настройки", { exact: true }).click();
  await page.getByText("Резервная копия", { exact: true }).click();
  await page.getByLabel(/Отдельный пароль/).fill(pass + "2");
  const download = page.waitForEvent("download");
  await page.getByText("Скачать копию").click();
  const path = await (await download).path();
  await page.getByLabel("Файл копии").setInputFiles({
    name: "another.json",
    mimeType: "application/json",
    buffer: Buffer.from(await seal(key(), pass + "2", "backup")),
  });
  await page.getByLabel("Пароль копии").fill(pass + "2");
  await page.getByText("Проверить файл").click();
  await expect(page.getByRole("status")).toContainText("другому кошельку");
  await page.getByLabel("Файл копии").setInputFiles(path);
  await page.getByLabel("Пароль копии").fill(pass + "wrong");
  await page.getByText("Проверить файл").click();
  await expect(page.getByRole("status")).toContainText("Неверный пароль копии");
  await page.getByLabel("Пароль копии").fill(pass + "2");
  await page.getByText("Проверить файл").click();
  await expect(
    page.getByText("✓ Копия проверена", { exact: true }),
  ).toBeVisible();
  await context.setOffline(false);
  const fresh = await browser.newPage();
  await fresh.goto(page.url());
  await fresh.evaluate(async () => {
    await navigator.serviceWorker.ready;
  });
  await fresh.context().setOffline(true);
  await fresh.getByText("Из копии", { exact: true }).click();
  await fresh.getByLabel(/Локальный пароль/).fill(pass + "3");
  await fresh.getByLabel("Файл").setInputFiles(path);
  await fresh.getByLabel("Пароль копии").fill(pass + "2");
  await fresh.getByText(/Восстановить с/).click();
  await expect(fresh.locator("code")).toHaveText(a);
  await fresh.close();
});
test("names, switch and watch-only isolation", async ({ page }) => {
  await page.addInitScript(() =>
    Object.defineProperty(window, "PublicKeyCredential", { value: undefined }),
  );
  await page.goto("/");
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  const pass = "local-testing-only";
  await page.getByLabel(/Локальный пароль/).fill(pass);
  await button("Создать кошелёк").click();
  await page.locator("article summary").click();
  const id = await page.locator("code").innerText();
  await page.getByLabel("Локальный пароль").fill(pass);
  await button("Открыть").click();
  await expect(button("Сделать копию")).toBeVisible();
  await button("Настройки").click();
  await expect(button("Настроить быстрый вход")).toHaveCount(0);
  await page.getByLabel("Название").fill("Основной");
  await button("Сохранить").click();
  await button("+ Добавить").click();
  await button("Наблюдение").click();
  const other = key().publicKey();
  await page.getByLabel("Наблюдение").fill(other);
  await button("Наблюдать").click();
  await expect(page.locator("code")).toHaveText(other);
  await expect(button("Перевод")).toHaveCount(0);
  await expect(button("Резервная копия")).toHaveCount(0);
  await button("Получить").click();
  await expect(page.getByAltText("QR адреса")).toBeVisible();
  await button("Запросить платёж").click();
  await page.getByLabel("Сумма").fill("1,25");
  await page.getByLabel("Memo").fill("Тест & +");
  await button("Создать QR").click();
  await expect(page.getByAltText("Платёжный QR SEP-7")).toBeVisible();
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await button("Скопировать ссылку SEP-7").click();
  await expect(page.getByText("Ссылка SEP-7 скопирована")).toBeVisible();
  const uri = new URL(
    await page.evaluate(() => navigator.clipboard.readText()),
  );
  expect(uri.protocol).toBe("web+stellar:");
  expect(uri.pathname).toBe("pay");
  expect(uri.searchParams.get("destination")).toBe(other);
  expect(uri.searchParams.get("amount")).toBe("1.25");
  expect(uri.searchParams.get("memo")).toBe("Тест & +");
  await button("Изменить запрос").click();
  await expect(page.getByLabel("Сумма")).toHaveValue("1,25");
  await button("Показать QR адреса").click();
  await expect(page.getByAltText("QR адреса")).toBeVisible();
  await page.reload();
  await page.getByLabel("Аккаунт").selectOption(id);
  await expect(
    page.getByLabel("Аккаунт").locator("option:checked"),
  ).toContainText("Основной");
  await expect(button("Открыть")).toBeVisible();
  await expect(button("Перевод")).toHaveCount(0);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});
test("asset selection, history and decoded review", async ({ page }) => {
  const k = key(),
    a = k.publicKey(),
    to = key().publicKey(),
    issuer = key().publicKey();
  await page.route("https://horizon-testnet.stellar.org/**", (r) => {
    const url = new URL(r.request().url());
    const json = url.pathname.includes("transactions")
      ? {
          _embedded: {
            records: [
              {
                hash: "b".repeat(64),
                created_at: new Date().toISOString(),
                successful: true,
                source_account: a,
                operation_count: 2,
                envelope_xdr: payment(a, "1", to, "10"),
              },
            ],
          },
        }
      : url.pathname === "/ledgers"
        ? { _embedded: { records: [{ base_reserve_in_stroops: 5000000 }] } }
        : {
            sequence: "4",
            account_id: url.pathname.split("/").pop(),
            subentry_count: 1,
            num_sponsoring: 0,
            num_sponsored: 0,
            balances: [
              {
                asset_type: "native",
                balance: "10.0000000",
                selling_liabilities: "0",
              },
              {
                asset_type: "credit_alphanum4",
                asset_code: "USD",
                asset_issuer: issuer,
                balance: "2",
                selling_liabilities: "0.5",
                buying_liabilities: "0",
                limit: "10",
                is_authorized: true,
              },
            ],
          };
    return r.fulfill({ json });
  });
  const click = (name: string) =>
    page.getByRole("button", { name, exact: true }).click();
  await page.goto("/");
  await click("Импорт");
  const password = page.getByLabel(/Локальный пароль/);
  await password.fill("testing only 123");
  await page.getByLabel("Тестовый секрет").fill(k.secret());
  await click("Импорт ключа");
  await click("Обновить баланс");
  await expect(
    page.locator(".coin b").filter({ hasText: /^USD\s+2/ }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Управление активами" }),
  ).toHaveCount(0);
  await click("История");
  await click("Загрузить историю");
  await expect(page.getByText("Операций · 2")).toBeVisible();
  await expect(page.getByText("−10 XLM")).toBeVisible();
  await click("Кошельки");
  await password.fill("testing only 123");
  await click("Открыть");
  await expect(page.getByRole("button", { name: "MTLAP" })).toHaveCount(0);
  await click("Управление активами");
  await expect(
    page.getByText(/Для закрытия нужен нулевой баланс/),
  ).toBeVisible();
  await page.getByLabel("Код актива").fill("USD");
  await page.getByLabel("Адрес эмитента").fill(issuer);
  await click("Открыть линию доверия");
  await expect(page.getByText(/уже открыта/)).toBeVisible();
  await page.getByLabel("Адрес эмитента").fill(to);
  await click("Открыть линию доверия");
  await expect(page.getByText(/Дополнительный резерв/)).toBeVisible();
  await click("Добавить подпись");
  await expect(page.getByLabel("Подписанный XDR")).not.toHaveValue("");
  await click("К активам");
  await click("Кошельки");
  await click("Перевод");
  await expect(page.getByText("Доступно · 8.49999 XLM")).toBeVisible();
  await page
    .getByRole("combobox", { name: "Актив", exact: true })
    .selectOption({ index: 1 });
  await page.getByLabel("Получатель").fill(to);
  await expect(page.getByLabel("XDR", { exact: true })).toHaveCount(0);
  await expect(page.getByText(/В ордерах · 0.5 USD/)).toBeVisible();
  await click("Максимум");
  await expect(page.getByLabel("Сумма")).toHaveValue("1.5");
  await page.getByLabel("Сумма").fill("1,5");
  await page.getByLabel(/Memo/).fill("тест");
  await click("Подготовить");
  await expect(page.getByText(/Для внешнего XDR/)).toHaveCount(0);
  await expect(page.getByText(/1.5000000 USD/)).toBeVisible();
  await expect(page.locator("bdi")).toContainText("тест");
  await click("Подтвердить и подписать");
  await expect(page.getByLabel("Подписанный XDR")).not.toHaveValue("");
});
test("local access lifecycle and deletion guards", async ({ page }) => {
  await page.clock.install();
  await page.goto("/");
  const click = (name: string) =>
    page.getByRole("button", { name, exact: true }).click();
  const old = "initial local password",
    next = "updated local password";
  const password = page.getByLabel(/Локальный пароль/);
  await password.fill(old);
  await click("Создать кошелёк");
  await password.fill(old);
  await click("Открыть");
  await click("Сделать копию");
  await page.getByLabel(/Отдельный пароль/).fill(old);
  await click("Скачать копию");
  await expect(page.getByRole("status")).toContainText("должен отличаться");
  await click("Настройки");
  await page.getByLabel(/Автоблокировка/).selectOption("30");
  await page.clock.fastForward(31000);
  await expect(password).toBeVisible();
  await password.fill(old);
  await click("Открыть");
  await click("Настройки");
  await click("Сменить пароль");
  await page.getByLabel("Текущий пароль").fill(old + "!");
  await page.getByLabel("Новый пароль").fill(next);
  await page.getByLabel("Повторите пароль").fill(next);
  await click("Сохранить пароль");
  await expect(page.getByRole("status")).toContainText("Неверный локальный");
  await page.getByLabel("Текущий пароль").fill(old);
  await click("Сохранить пароль");
  await expect(password).toBeVisible();
  await password.fill(old);
  await click("Открыть");
  await expect(page.getByRole("status")).toContainText("Не удалось");
  await password.fill(next);
  await click("Открыть");
  await click("Настройки");
  await expect(page.getByLabel(/Автоблокировка/)).toHaveValue("30");
  await click("Удалить с устройства");
  await expect(page.getByText("Подтвердить удаление")).toBeDisabled();
  await page.getByLabel("Введите УДАЛИТЬ").fill("УДАЛИТЬ");
  await page.getByLabel("Текущий пароль").fill(old);
  await click("Подтвердить удаление");
  await expect(page.getByRole("status")).toContainText("Неверный локальный");
  await page.getByLabel("Текущий пароль").fill(next);
  await click("Подтвердить удаление");
  await expect(page.getByText("Ваш первый кошелёк")).toBeVisible();
  expect(await page.evaluate(() => localStorage.length)).toBe(0);
});
test("simulated PRF enrollment, device unlock and removal", async ({
  page,
}) => {
  await page.addInitScript(() => {
    const prf = crypto.getRandomValues(new Uint8Array(32)).buffer;
    Object.defineProperty(PublicKeyCredential, "getClientCapabilities", {
      value: async () => ({
        "extension:prf": true,
        userVerifyingPlatformAuthenticator: true,
      }),
    });
    Object.defineProperty(navigator, "credentials", {
      value: {
        create: async () => ({ rawId: new Uint8Array([1]).buffer }),
        get: async () => ({
          getClientExtensionResults: () => ({
            prf: { results: { first: prf } },
          }),
        }),
      },
    });
  });
  await page.goto("/");
  const click = (name: string) =>
    page.getByRole("button", { name, exact: true }).click();
  const password = page.getByLabel(/Локальный пароль/);
  await password.fill("device-test-password");
  await click("Создать кошелёк");
  await password.fill("device-test-password");
  await click("Открыть");
  await click("Настройки");
  await click("Настроить быстрый вход");
  await expect(page.getByText("Быстрый вход настроен")).toBeVisible();
  await click("Заблокировать");
  await click("Войти с помощью устройства");
  await click("Настройки");
  await click("Отключить быстрый вход");
  await click("Заблокировать");
  await expect(page.getByText("Войти с помощью устройства")).toHaveCount(0);
  await password.fill("device-test-password");
  await click("Открыть");
  await expect(page.getByText("Перевод", { exact: true })).toBeVisible();
});
test("upgrade a watched address from a matching backup only", async ({
  page,
}) => {
  const k = key(),
    a = k.publicKey(),
    pass = "my-local-password",
    recovery = "backup-only-test";
  const click = (name: string) =>
    page.getByRole("button", { name, exact: true }).click();
  await page.goto("/");
  await click("Наблюдение");
  await page.getByLabel("Наблюдение").fill(a);
  await click("Наблюдать");
  await click("Настройки");
  await page.getByLabel("Название").fill("Накопления");
  await click("Сохранить");
  await click("Кошельки");
  await click("Добавить ключ на устройстве");
  await expect(page.locator("code")).toHaveText(a);
  await page.getByLabel("Тестовый секрет").fill(k.secret());
  await click("Отмена");
  await click("Добавить ключ на устройстве");
  await expect(page.getByLabel("Тестовый секрет")).toHaveValue("");
  await click("Из копии");
  for (const candidate of [key(), k]) {
    await page.getByLabel("Файл").setInputFiles({
      name: "mtl.json",
      mimeType: "application/json",
      buffer: Buffer.from(await seal(candidate, recovery, "backup")),
    });
    await page.getByLabel("Пароль копии").fill(recovery);
    await page.getByLabel(/Локальный пароль/).fill(pass);
    await click("Сохранить ключ на устройстве");
    if (candidate !== k) {
      await expect(page.getByRole("status")).toContainText("другому адресу");
      expect(
        await page.evaluate((a) => localStorage.getItem("mtl-test-v1/" + a), a),
      ).toBe("watch");
    }
  }
  await expect(page.getByText("ЛОКАЛЬНЫЙ · ЗАКРЫТ")).toBeVisible();
  await page.reload();
  await expect(
    page.getByLabel("Аккаунт", { exact: true }).locator("option:checked"),
  ).toContainText("Накопления");
  await expect(
    page.getByLabel("Аккаунт", { exact: true }).locator("option"),
  ).toHaveCount(1);
  await page.getByLabel("Локальный пароль").fill(pass);
  await click("Открыть");
  await expect(page.getByRole("button", { name: "Перевод" })).toBeVisible();
  await click("Подписать");
  await page
    .getByLabel("XDR", { exact: true })
    .fill(payment(a, "10", key().publicKey(), "1"));
  await click("Проверить XDR");
  await click("Добавить подпись");
  await expect(page.getByLabel("Подписанный XDR")).not.toHaveValue("");
  expect(await page.evaluate(() => JSON.stringify(localStorage))).not.toContain(
    k.secret(),
  );
});

test("group unlock, isolated personal fallback and shortest timeout", async ({
  page,
}, testInfo) => {
  await page.clock.install();
  await page.addInitScript(() => {
    const prf = crypto.getRandomValues(new Uint8Array(32)).buffer;
    Object.defineProperty(PublicKeyCredential, "getClientCapabilities", {
      value: async () => ({
        "extension:prf": true,
        userVerifyingPlatformAuthenticator: true,
      }),
    });
    Object.defineProperty(navigator, "credentials", {
      value: {
        create: async () => ({ rawId: new Uint8Array([2]).buffer }),
        get: async () => ({
          getClientExtensionResults: () => ({
            prf: { results: { first: prf } },
          }),
        }),
      },
    });
  });
  const shot = async (name: string) => {
    if (process.env.MTL_SHOTS && testInfo.project.name === "mobile")
      await page.screenshot({
        path: process.env.MTL_SHOTS + "/" + name + ".png",
        fullPage: true,
      });
  };
  await page.goto("/");
  const click = (name: string) =>
    page.getByRole("button", { name, exact: true }).click();
  const field = (name: string) => page.getByLabel(name, { exact: true });
  const app = "testing shared application";
  const accounts = [key(), key()];
  const passwords = ["personal home 123", "personal work 456"];
  const common = field("Пароль приложения");
  const submit = () => click("Подтвердить изменения");
  const enter = async (password = app) => {
    await common.fill(password);
    await click("Открыть группу");
  };
  const choose = async (i: number) => {
    await field("Аккаунт").selectOption(accounts[i].publicKey());
  };
  for (const [i, k] of accounts.entries()) {
    if (i) await click("+ Добавить");
    await click("Импорт");
    await field("Тестовый секрет").fill(k.secret());
    await page.getByLabel(/Локальный пароль/).fill(passwords[i]);
    await click("Импорт ключа");
    await field("Локальный пароль").fill(passwords[i]);
    await click("Открыть");
    await click("Настройки");
    await field("Название").fill(i ? "Рабочий" : "Домашний");
    await click("Сохранить");
    if (!i) await page.getByLabel(/Автоблокировка/).selectOption("30");
    await click(i ? "Добавить в общий вход" : "Настроить общий вход");
    if (i) {
      await field("Локальный пароль кошелька").fill(passwords[i]);
      await common.fill(app + "wrong");
      await submit();
      await expect(page.getByRole("status")).toContainText(
        "Неверный пароль приложения",
      );
    }
    await field("Локальный пароль кошелька").fill(passwords[i]);
    await common.fill(app);
    if (!i) await field("Повторите пароль приложения").fill(app);
    await submit();
    await expect(common).toBeVisible();
  }
  await enter(app + "!");
  await expect(page.getByRole("status")).toContainText(
    "Проверьте пароль приложения",
  );
  await enter();
  await choose(0);
  await expect(page.getByText("ЛОКАЛЬНЫЙ · ОТКРЫТ")).toBeVisible();
  await click("Настройки");
  await shot("settings");
  await click("Настроить общий Passkey");
  await common.fill(app);
  await submit();
  await expect(page.getByText("Общий вход с Passkey настроен.")).toBeVisible();
  await shot("locked");
  await click("Открыть группу с Passkey");
  await choose(1);
  await expect(page.getByText("ЛОКАЛЬНЫЙ · ОТКРЫТ")).toBeVisible();
  await shot("opened");
  await page.clock.fastForward(31000);
  await expect(common).toBeVisible();
  await click("Открыть только этот кошелёк");
  await field("Локальный пароль").fill(passwords[1]);
  await click("Открыть");
  await choose(0);
  await expect(common).toBeVisible();
  await page.reload();
  await click("Открыть группу с Passkey");
  await expect(page.getByRole("status")).toContainText(
    "Не удалось открыть группу",
  );
  await enter();
  await click("Настройки");
  await click("Отключить общий Passkey");
  await common.fill(app);
  await submit();
  await expect(
    page.getByRole("button", { name: "Открыть группу с Passkey" }),
  ).toHaveCount(0);
  await enter();
  await click("Настройки");
  await click("Сменить пароль приложения");
  await common.fill(app);
  await field("Новый пароль приложения").fill(app + "2");
  await field("Повторите пароль приложения").fill(app + "2");
  await submit();
  await enter();
  await expect(page.getByRole("status")).toContainText(
    "Проверьте пароль приложения",
  );
  await enter(app + "2");
  await choose(1);
  await click("Настройки");
  await click("Исключить из общего входа");
  await field("Локальный пароль кошелька").fill(passwords[1]);
  await submit();
  await expect(field("Локальный пароль")).toBeVisible();
  await choose(0);
  await enter(app + "2");
  await choose(1);
  await expect(field("Локальный пароль")).toBeVisible();
  const storage = await page.evaluate(() => JSON.stringify(localStorage));
  for (const value of [app, ...passwords, ...accounts.map((k) => k.secret())])
    expect(storage).not.toContain(value);
});

for (const scenario of ["mismatch", "lost", "late", "draft", "rejected"]) {
  test("direct payment " + scenario, async ({ page }) => {
    const k = key(),
      a = k.publicKey(),
      other = key().publicKey(),
      pass = "temporary test password";
    let posts = 0,
      reads = 0,
      hash = "";
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route(
      "https://horizon-testnet.stellar.org/**",
      async (route) => {
        const req = route.request();
        if (req.method() === "POST") {
          posts++;
          const signed = new URLSearchParams(req.postData()!).get("tx")!;
          hash = signedHash(signed, a);
          if (scenario === "lost") return route.abort();
          if (scenario === "late" || scenario === "draft") await gate;
          if (scenario === "rejected")
            return route.fulfill({
              status: 400,
              json: { extras: { result_codes: { transaction: "tx_failed" } } },
            });
          return route.fulfill({
            json: {
              hash: scenario === "mismatch" ? "a".repeat(64) : hash,
              successful: true,
            },
          });
        }
        if (req.url().includes("/transactions/")) {
          expect(req.url()).toBe(
            "https://horizon-testnet.stellar.org/transactions/" + hash,
          );
          reads++;
          if (reads === 1) return route.fulfill({ status: 404, json: {} });
          return route.fulfill({ json: { hash, successful: true } });
        }
        if (req.url().includes("/ledgers"))
          return route.fulfill({
            json: {
              _embedded: { records: [{ base_reserve_in_stroops: 5000000 }] },
            },
          });
        return route.fulfill({
          json: {
            account_id: new URL(req.url()).pathname.split("/").pop(),
            subentry_count: 0,
            num_sponsoring: 0,
            num_sponsored: 0,
            sequence: "1",
            balances: [
              {
                asset_type: "native",
                balance: "10.0000000",
                selling_liabilities: "0",
              },
            ],
          },
        });
      },
    );
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    await page.goto("/");
    await button("Импорт").click();
    await page.getByLabel(/Локальный пароль/).fill(pass);
    await page.getByLabel("Тестовый секрет").fill(k.secret());
    await button("Импорт ключа").click();
    await page.getByText("ЛОКАЛЬНЫЙ · ЗАКРЫТ").waitFor();
    await page.getByLabel("Локальный пароль").fill(pass);
    await button("Открыть").click();
    await button("Перевод").click();
    await page.getByLabel("Получатель").fill(scenario === "lost" ? a : other);
    await page.getByLabel("Сумма").fill("0,00002");
    await button("Подготовить").click();
    await expect(page.getByText("0.0000200 XLM")).toBeVisible();
    await button("Подтвердить и подписать").click();
    const signed = await page.getByLabel("Подписанный XDR").inputValue();
    const tx = new Transaction(signed, Networks.TESTNET);
    tx.signatures.splice(0);
    const raw = tx.toXDR();
    await button("Отправить в Testnet").evaluate((el) => {
      (el as HTMLButtonElement).click();
      (el as HTMLButtonElement).click();
    });
    await expect.poll(() => posts).toBe(1);
    expect(hash).toBe(signedHash(signed, a));
    if (scenario === "rejected") {
      await expect(page.getByText("Платёж отклонён · " + hash)).toBeVisible();
      await expect(button("Проверить статус")).toHaveCount(0);
      return;
    }
    if (scenario === "draft") {
      await button("Перевод").click();
      await page.getByLabel("Сумма").fill("2");
      release();
      await expect(page.getByText("Статус неизвестен")).toBeVisible();
      await expect(page.getByLabel("Сумма")).toHaveValue("2");
    }
    if (scenario === "late") {
      await button("Перевод").click();
      await page.getByLabel("Сумма").fill("2");
      await button("Заблокировать").click();
      await button("+ Добавить").click();
      await button("Наблюдение").click();
      await page.getByLabel("Наблюдение").fill(other);
      await button("Наблюдать").click();
      await expect(page.getByLabel("Аккаунт")).toHaveValue(other);
      const reply = page.waitForResponse(
        (r) => r.request().method() === "POST",
      );
      release();
      await reply;
      await expect(page.getByText(hash, { exact: false })).toHaveCount(0);
      await page.getByLabel("Аккаунт").selectOption(a);
    }
    await expect(page.getByText("Статус неизвестен")).toBeVisible();
    await expect(page.getByText(hash, { exact: true })).toBeVisible();
    await expect(page.getByText(/Подтверждено/)).toHaveCount(0);
    const storage = await page.evaluate(() => JSON.stringify(localStorage));
    expect(storage).toContain(hash);
    expect(storage).not.toContain(signed);
    expect(storage).not.toContain(raw);
    if (scenario === "mismatch" && process.env.MTL_SHOTS)
      await page.screenshot({
        path: process.env.MTL_SHOTS + "/unknown.png",
        fullPage: true,
      });
    await page.reload();
    await page.getByLabel("Аккаунт").selectOption(a);
    await button("Проверить статус").click();
    await expect(page.getByText(/Horizon пока не подтвердил/)).toBeVisible();
    await button("Проверить статус").click();
    await expect(page.getByText("Подтверждено · " + hash)).toBeVisible();
    expect(posts).toBe(1);
    expect(reads).toBe(2);
    await expect(button("Проверить статус")).toHaveCount(0);
  });
}
test("MTLAP follows the issuer and positive balance", async ({ page }) => {
  const a = key().publicKey();
  let amount = "1.0000000",
    issuer = key().publicKey();
  await page.route("https://horizon-testnet.stellar.org/**", (r) =>
    r.fulfill({
      json: {
        account_id: a,
        sequence: "1",
        balances: [
          { asset_type: "native", balance: "3.0000000" },
          {
            asset_type: "credit_alphanum12",
            asset_code: "MTLAP",
            asset_issuer: issuer,
            balance: amount,
            is_authorized: true,
          },
        ],
      },
    }),
  );
  await page.goto("/");
  const click = (name: string) =>
    page.getByRole("button", { name, exact: true }).click();
  await click("Наблюдение");
  await page.getByLabel("Наблюдение").fill(a);
  await click("Наблюдать");
  const action = page.getByRole("button", { name: "MTLAP", exact: true });
  await click("Обновить баланс");
  await expect(
    page.locator(".coin b").filter({ hasText: /MTLAP/ }),
  ).toBeVisible();
  await expect(action).toHaveCount(0);
  issuer = "GCNVDZIHGX473FEI7IXCUAEXUJ4BGCKEMHF36VYP5EMS7PX2QBLAMTLA";
  await click("Обновить баланс");
  await expect(action).toBeVisible();
  amount = "0.0000000";
  await click("Обновить баланс");
  await expect(action).toHaveCount(0);
});

test("cancelled optional Passkey keeps local password access", async ({
  page,
}) => {
  await page.addInitScript(() => {
    Object.defineProperty(PublicKeyCredential, "getClientCapabilities", {
      value: async () => ({
        "extension:prf": true,
        userVerifyingPlatformAuthenticator: true,
      }),
    });
    Object.defineProperty(navigator, "credentials", {
      value: {
        create: async () => {
          throw new DOMException("Cancelled", "NotAllowedError");
        },
      },
    });
  });
  await page.goto("/");
  const pass = page.getByLabel(/Локальный пароль/);
  await page.getByLabel(/Добавить быстрый вход/).check();
  await pass.fill("temporary test password");
  await page
    .getByRole("button", { name: "Создать кошелёк", exact: true })
    .click();
  await expect(page.getByRole("status")).toContainText(
    "Быстрый вход не настроен",
  );
  await pass.fill("temporary test password");
  await page.getByRole("button", { name: "Открыть", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Перевод", exact: true }),
  ).toBeVisible();
});
