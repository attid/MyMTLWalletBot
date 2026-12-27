import { chromium } from "@playwright/test";
import { createServer } from "node:http";
import { readFileSync } from "node:fs";
import { extname } from "node:path";
import { once } from "node:events";
import assert from "node:assert/strict";
const old = process.argv[2],
  fresh = "build";
const version = (/** @type {string} */ dir) =>
  JSON.parse(readFileSync(dir + "/_app/version.json", "utf8")).version;
assert(old && version(old) !== version(fresh));
let root = old,
  broken = false,
  downloads = 0;
/** @type {Record<string,string>} */
const types = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript",
  ".css": "text/css",
  ".json": "application/json",
  ".png": "image/png",
  ".webmanifest": "application/manifest+json",
};
const server = createServer((req, res) => {
  const path = req.url === "/" ? "/index.html" : (req.url ?? "");
  if (root === fresh && path.startsWith("/_app/immutable/")) downloads++;
  try {
    assert(
      /^\/[\w./-]+$/.test(path) && !path.includes("..") && types[extname(path)],
    );
    if (broken && path.endsWith(".css")) throw Error();
    const data = readFileSync(root + path);
    res.writeHead(200, {
      "Content-Type": types[extname(path)],
      "Cache-Control": "no-store",
    });
    res.end(data);
  } catch {
    res.writeHead(404);
    res.end();
  }
});
server.listen(0, "127.0.0.1");
await once(server, "listening");
const address = server.address();
assert(address && typeof address !== "string");
const url = "http://127.0.0.1:" + address.port;
const browser = await chromium.launch();
try {
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 },
  });
  context.setDefaultTimeout(9000);
  let page = await context.newPage();
  const click = (/** @type {string} */ name) =>
    page.getByRole("button", { name, exact: true }).click();
  const expectVersion = async (/** @type {string} */ dir) => {
    await page.getByText("Сборка " + version(dir), { exact: true }).waitFor();
    await page.evaluate(async () => {
      await Promise.race([
        navigator.serviceWorker.ready,
        new Promise((_, reject) =>
          setTimeout(() => reject(Error("worker timeout")), 6000),
        ),
      ]);
    });
  };
  const install = async () => {
    await click("Обновить PWA");
    await click("Установить и перезапустить");
  };
  await page.goto(url);
  await expectVersion(old);
  await page.getByLabel(/Локальный пароль/).fill("temporary-wallet-471");
  await click("Создать кошелёк");
  await page.getByText("ЛОКАЛЬНЫЙ · ЗАКРЫТ").waitFor();
  const id = await page.getByLabel("Аккаунт").inputValue();
  root = fresh;
  await click("Проверить обновления");
  await click("Обновить PWA");
  await click("Позже");
  await page.reload();
  await expectVersion(old);
  const second = await context.newPage();
  await second.goto(url);
  await install();
  await page.getByText(/Закройте остальные вкладки/).waitFor();
  await second.close();
  await page.close();
  page = await context.newPage();
  await page.goto(url);
  await expectVersion(old);
  assert.equal(downloads, 0);
  console.log("Pinned after deferral, second window and restart");
  broken = true;
  await install();
  await page.getByText(/Не удалось установить/).waitFor();
  await context.setOffline(true);
  await page.reload();
  await expectVersion(old);
  await context.setOffline(false);
  broken = false;
  await click("Проверить обновления");
  await page.getByLabel("Локальный пароль").fill("temporary-wallet-471");
  await click("Открыть");
  await click("Перевод");
  await page.getByText(/Завершите операцию/).waitFor();
  assert.equal(
    await page.getByText("Обновить PWA", { exact: true }).count(),
    0,
  );
  await click("Кошельки");
  await click("Обновить PWA");
  if (process.env.MTL_SHOTS)
    await page.screenshot({
      path: process.env.MTL_SHOTS + "/update.png",
      fullPage: true,
    });
  await click("Установить и перезапустить");
  await expectVersion(fresh);
  await page.getByText("ЛОКАЛЬНЫЙ · ЗАКРЫТ").waitFor();
  assert.equal(await page.getByLabel("Аккаунт").inputValue(), id);
  await context.setOffline(true);
  await page.reload();
  await expectVersion(fresh);
  await page.getByLabel("Локальный пароль").fill("temporary-wallet-471");
  await click("Открыть");
  await page.getByText("ЛОКАЛЬНЫЙ · ОТКРЫТ").waitFor();
  console.log(
    "Failed install preserved old cache, explicit upgrade and offline unlock OK",
  );
  await context.close();
  root = old;
  const direct = await browser.newContext();
  direct.setDefaultTimeout(9000);
  page = await direct.newPage();
  await page.goto(url);
  await expectVersion(old);
  root = fresh;
  await click("Проверить обновления");
  await install();
  await expectVersion(fresh);
  console.log("Direct upgrade without closing the tab OK");
} finally {
  await browser.close();
  server.close();
}
