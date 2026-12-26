import { test, expect } from "@playwright/test";
import { key, payment } from "./src/lib/domain";
test("offline payment and recovery", async ({ page, context, browser }) => {
  page.on("pageerror", (e) => console.log(e.message));
  const k = key(),
    a = k.publicKey(),
    pass = "test-only-password";
  await page.route("https://horizon-testnet.stellar.org/**", (r) =>
    r.fulfill({
      json:
        r.request().method() === "POST"
          ? { successful: true, hash: "a".repeat(64) }
          : {
              account_id: a,
              sequence: "1",
              balances: [{ asset_type: "native", balance: "10.0000000" }],
            },
    }),
  );
  await page.goto("/");
  const password = page.getByLabel(/Локальный пароль/);
  await password.fill(pass);
  await page.getByLabel("Тестовый секрет").fill(k.secret());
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
  await page.getByLabel("XDR", { exact: true }).fill(imported);
  await page.getByText("Проверить XDR").click();
  await page.getByText("Подтвердить и подписать").click();
  await expect(page.getByLabel("Подписанный XDR")).not.toHaveValue("");
  await page.getByLabel(/Отдельный пароль/).fill(pass + "2");
  const download = page.waitForEvent("download");
  await page.getByText("Скачать копию").click();
  const path = await (await download).path();
  await context.setOffline(false);
  await page.getByText("Отправить в Testnet").click();
  await expect(page.getByText(/Подтверждено/)).toBeVisible();
  const fresh = await browser.newPage();
  await fresh.goto(page.url());
  await fresh.evaluate(async () => {
    await navigator.serviceWorker.ready;
  });
  await fresh.context().setOffline(true);
  await fresh.getByLabel(/Локальный пароль/).fill(pass + "3");
  await fresh.getByLabel("Файл").setInputFiles(path);
  await fresh.getByLabel("Пароль копии").fill(pass + "2");
  await fresh.getByText(/Восстановить с/).click();
  await expect(fresh.locator("code")).toHaveText(a);
  await fresh.close();
});
