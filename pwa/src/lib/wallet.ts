import { android, available, biometric, forget, saveBackup } from "./android";
import { isTestnet, storagePrefix } from "./stellar-network";
import { swap } from "./swap";
import { inspectXdr, cosign, externalHash } from "./external";
import { pack } from "./container";
import {
  address,
  check,
  key,
  PaymentError,
  review,
  sign,
  signedHash,
} from "./domain";
import { seal, openBox, prf } from "./vault";
import {
  transferBalances,
  balance,
  build,
  history,
  paymentOutcome,
} from "./network";
import { groupSlot, groupInfo, groupSession, configure, detach } from "./group";
import { paymentUri } from "./sep7";
import QR from "qrcode";
async function localBox(k: ReturnType<typeof key>, password: string) {
  if (!globalThis.crypto?.subtle)
    throw new PaymentError(
      "Шифрование недоступно. Откройте кошелёк по HTTPS в браузере с Web Crypto.",
    );
  try {
    return await seal(k, password, "local");
  } catch {
    throw new PaymentError(
      "Не удалось зашифровать ключ. Проверьте поддержку WebAssembly и наличие свободной памяти.",
    );
  }
}
function importedKey(secret: string) {
  const clean = secret.trim();
  if (clean)
    try {
      return key(clean);
    } catch {}
  throw new PaymentError(
    "Проверьте секретный ключ Stellar. Он начинается с S и содержит 56 символов.",
  );
}
const deviceKey = android ? biometric : prf;
const prefix = isTestnet ? "mtl-test-v1/" : "wallet-v1/";
const pendingPrefix = isTestnet ? "mtl-testnet-pending/" : "pending/";
const appStorage = {
  get: (key: string) => localStorage.getItem(storagePrefix + key),
  set: (key: string, value: string) =>
    localStorage.setItem(storagePrefix + key, value),
  remove: (key: string) => localStorage.removeItem(storagePrefix + key),
};
function pending(a: string) {
  const value = appStorage.get(pendingPrefix + a);
  return value && /^[0-9a-f]{64}$/.test(value) ? value : "";
}
async function removeDevice(a: string) {
  const saved = appStorage.get("device/" + a);
  if (android && saved) await forget(a, JSON.parse(saved).id);
  appStorage.remove("device/" + a);
}
function forgetPayment(a: string, hash: string) {
  if (pending(a) === hash) appStorage.remove(pendingPrefix + a);
}
export function wallet() {
  let active: ReturnType<typeof key> | undefined;
  let generation = 0;
  const group = groupSession();
  function lock() {
    generation++;
    group.close();
    active = undefined;
  }
  function current(a: string) {
    check(active?.publicKey() === a);
    return active!;
  }
  async function add(a: string, box: string) {
    check(!appStorage.get(prefix + a));
    appStorage.set(prefix + a, box);
    return a;
  }

  const durations = [30, 120, 300, 900];
  async function authorize(a: string, password: string) {
    current(a);
    const box = appStorage.get(prefix + a)!;
    const k = await openBox(box, password, "local").catch(() => {
      throw new PaymentError(
        "Неверный локальный пароль или повреждено хранилище.",
      );
    });
    check(k.publicKey() === a && box === appStorage.get(prefix + a));
    current(a);
    return box;
  }
  return {
    lock,
    groupInfo,
    groupOpen: group.valid,
    async configureGroup(
      a: string,
      action: Parameters<typeof configure>[1] | "leave",
      local: string,
      pass: string,
      next: string,
    ) {
      const token = generation;
      if (action === "join" || action === "leave") await authorize(a, local);
      check(token === generation);
      if (action === "leave") detach(a);
      else
        await configure(
          current(a),
          action,
          pass,
          () => {
            check(token === generation);
            current(a);
          },
          next,
        );
      lock();
    },
    async unlockGroup(a: string, pass?: string) {
      lock();
      const token = generation;
      active = await group.unlock(a, pass, () =>
        check(
          token === generation &&
            !!appStorage.get(prefix + a) &&
            appStorage.get(prefix + a) !== "watch",
        ),
      );
    },
    async focus(a: string, local: boolean) {
      if (
        !local ||
        !group.valid() ||
        !groupInfo(a).joined ||
        !appStorage.get(prefix + a) ||
        appStorage.get(prefix + a) === "watch"
      ) {
        lock();
        return false;
      }
      const token = ++generation;
      active = undefined;
      try {
        const k = await group.switchTo(a);
        check(token === generation);
        active = k;
        return true;
      } catch {
        lock();
        return false;
      }
    },
    durations,
    timeout(a: string) {
      const t = Number(appStorage.get("timeout/" + a));
      return durations.includes(t) ? t : 120;
    },
    setTimeoutSeconds(a: string, t: number) {
      current(a);
      check(durations.includes(t));
      appStorage.set("timeout/" + a, String(t));
    },
    theme: () => appStorage.get("theme") || "system",
    setTheme(value: string) {
      if (value === "system") appStorage.remove("theme");
      else appStorage.set("theme", value);
    },
    generated: (a: string) => appStorage.get("generated/" + a) === "1",
    verified: (a: string) => appStorage.get("verified/" + a),
    async verify(a: string, file: File, pass: string) {
      current(a);
      if (!file || file.size >= 1024)
        throw new PaymentError("Выберите файл копии MTL.");
      const k = await openBox(await file.text(), pass, "backup").catch(() => {
        throw new PaymentError("Неверный пароль копии или повреждённый файл.");
      });
      if (k.publicKey() !== a)
        throw new PaymentError("Эта копия принадлежит другому кошельку.");
      current(a);
      appStorage.set("verified/" + a, new Date().toISOString());
    },
    async changePassword(a: string, old: string, next: string) {
      const original = await authorize(a, old);
      if (old === next || next.length < 12 || next.length > 256)
        throw new PaymentError(
          "Выберите другой пароль длиной от 12 до 256 символов.",
        );
      const replacement = await seal(current(a), next, "local");
      const verified = await openBox(replacement, next, "local");
      check(
        verified.publicKey() === a && appStorage.get(prefix + a) === original,
      );
      current(a);
      appStorage.set(prefix + a, replacement);
      lock();
    },
    disableDevice(a: string) {
      current(a);
      return removeDevice(a);
    },
    async remove(a: string, password: string, confirmation: string) {
      check(confirmation === "УДАЛИТЬ");
      if (appStorage.get(prefix + address(a)) !== "watch")
        await authorize(a, password);
      lock();
      await removeDevice(a);
      detach(a);
      for (const field of [
        "verified/",
        "generated/",
        pendingPrefix,
        "timeout/",
        "assets/",
        "balance/",
        "name/",
        prefix,
      ])
        appStorage.remove(field + a);
    },
    affectsAccess(a: string, field: string | null) {
      if (field === null || field === groupSlot) return true;
      if (!field.startsWith(storagePrefix)) return false;
      field = field.slice(storagePrefix.length);
      return (
        (field.startsWith("timeout/") && group.valid()) ||
        (field.startsWith(prefix) && group.valid()) ||
        [prefix, "device/", "timeout/"].some((p) => field === p + a)
      );
    },
    name: (a: string) =>
      appStorage.get("name/" + a) || "Кошелёк " + a.slice(-5),
    rename: (a: string, name: string) =>
      appStorage.set("name/" + address(a), name.trim().slice(0, 32)),
    enrolled: (a: string) => !!appStorage.get("device/" + a),
    async supportsDevice() {
      if (android) return available();
      if (typeof PublicKeyCredential === "undefined") return false;
      const capabilities = await PublicKeyCredential.getClientCapabilities?.();
      return (
        capabilities?.["extension:prf"] === true &&
        capabilities.userVerifyingPlatformAuthenticator === true
      );
    },
    review,
    pending,
    inspectXdr,
    cosign: (a: string, raw: string) => cosign(raw, current(a)),
    beginSubmission(a: string, tx: string, original?: string) {
      const hash = original ? externalHash(tx, a, original) : signedHash(tx, a);
      const slot = pendingPrefix + a;
      if (pending(a))
        throw new PaymentError("Сначала проверьте предыдущий платёж.");
      try {
        appStorage.set(slot, hash);
      } catch {
        throw new PaymentError(
          "Не удалось сохранить хеш. Платёж не отправлен.",
        );
      }
      return { hash, response: paymentOutcome(hash, tx) };
    },
    checkPayment: (hash: string) => paymentOutcome(hash),
    forgetPayment,
    history,
    transferBalances,
    balance,
    build,
    swap,
    PaymentError,
    assets: (a: string): Awaited<ReturnType<typeof balance>>["assets"] =>
      JSON.parse(appStorage.get("assets/" + a) || "[]"),
    list: () =>
      Object.keys(localStorage)
        .filter((k) => k.startsWith(storagePrefix))
        .map((k) => k.slice(storagePrefix.length))
        .filter((k) => k.startsWith(prefix))
        .map((k) => address(k.slice(prefix.length))),
    async invoice(a: string, asset: string, amount: string, memo: string) {
      const uri = paymentUri(a, asset, amount, memo);
      return { uri, image: await QR.toDataURL(uri, { width: 720 }) };
    },
    qr: (a: string) => QR.toDataURL(address(a)),
    watch: (a: string) => add(address(a), "watch"),
    readonly: (a: string) => appStorage.get(prefix + a) === "watch",
    async attach(
      a: string,
      input: string | File,
      password: string,
      recovery = "",
    ) {
      const token = generation;
      const slot = prefix + address(a);
      const previous = appStorage.get(slot);
      if (previous !== null && previous !== "watch")
        throw new PaymentError("Ключ уже есть на устройстве.");
      let k: ReturnType<typeof key>;
      if (typeof input === "string") {
        k = importedKey(input);
      } else {
        if (input.size >= 1024)
          throw new PaymentError("Выберите файл копии MTL.");
        if (password === recovery)
          throw new PaymentError(
            "Пароли копии и устройства должны отличаться.",
          );
        k = await openBox(await input.text(), recovery, "backup").catch(() => {
          throw new PaymentError(
            "Неверный пароль копии или повреждённый файл.",
          );
        });
      }
      if (k.publicKey() !== a)
        throw new PaymentError(
          "Ключ принадлежит другому адресу. Проверьте выбранный кошелёк.",
        );
      const box = await localBox(k, password);
      const verified = await openBox(box, password, "local");
      check(
        verified.publicKey() === a &&
          generation === token &&
          appStorage.get(slot) === previous,
      );
      appStorage.set(slot, box);
    },
    async create(secret: string, password: string, file?: File, recovery = "") {
      if (file) check(file.size < 1024 && password !== recovery);
      const k = file
        ? await openBox(await file.text(), recovery, "backup")
        : secret
          ? importedKey(secret)
          : key();
      const existing = appStorage.get(prefix + k.publicKey());
      if (existing)
        throw new PaymentError(
          existing === "watch"
            ? "Этот адрес уже добавлен для наблюдения. Откройте его и добавьте ключ на устройстве."
            : "Ключ уже есть на устройстве.",
        );
      const box = await localBox(k, password);
      const a = await add(k.publicKey(), box).catch(() => {
        throw new PaymentError(
          "Не удалось сохранить ключ. Проверьте доступ к хранилищу сайта и свободное место.",
        );
      });
      if (!file && !secret) appStorage.set("generated/" + a, "1");
      if (file) appStorage.set("verified/" + a, new Date().toISOString());
      return a;
    },
    async unlock(a: string, password?: string) {
      lock();
      const token = generation;
      const device =
        password === undefined
          ? JSON.parse(appStorage.get("device/" + a) || "null")
          : null;
      const access = device ? await deviceKey(a, device.id) : null;
      try {
        const k = access
          ? await openBox(device.box, access.secret, "prf")
          : await openBox(appStorage.get(prefix + a)!, password!, "local");
        check(token === generation && k.publicKey() === a);
        active = k;
      } finally {
        if (android && access) new Uint8Array(access.secret).fill(0);
      }
    },
    async enroll(a: string) {
      current(a);
      const { secret, id } = await deviceKey(a);
      try {
        const box = await seal(current(a), secret, "prf");
        current(a);
        appStorage.set("device/" + a, JSON.stringify({ id, box }));
      } catch (e) {
        if (android) await forget(a, id);
        throw e;
      } finally {
        if (android) new Uint8Array(secret).fill(0);
      }
    },
    async container(
      a: string,
      pass: string,
      code: string,
      owner: string,
      device: string,
    ) {
      const token = generation;
      await authorize(a, pass);
      const box = await pack(current(a), code, owner, device);
      check(token === generation);
      return box;
    },
    async backup(a: string, recovery: string) {
      if (recovery.length < 12 || recovery.length > 256)
        throw new PaymentError(
          "Пароль копии должен содержать от 12 до 256 символов.",
        );
      const same = await openBox(
        appStorage.get(prefix + a)!,
        recovery,
        "local",
      ).then(
        () => true,
        () => false,
      );
      if (same)
        throw new PaymentError("Пароль копии должен отличаться от локального.");
      const box = await seal(current(a), recovery, "backup");
      current(a);
      if (android) return saveBackup(box);
      const link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([box]));
      link.download = "mtl-wallet.json";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 5000);
    },
    cached: (a: string) => appStorage.get("balance/" + a) || "Нет данных",
    async refresh(a: string) {
      const b = await balance(a);
      appStorage.set("assets/" + a, JSON.stringify(b.assets));
      appStorage.set("balance/" + a, b.value + " XLM · " + b.date);
      return b.seq;
    },
    approve: (a: string, raw: string) => sign(raw, current(a)),
  };
}
