import { address, check, key, PaymentError, review, sign } from "./domain";
import { seal, openBox, prf } from "./vault";
import { balance, build, history, submit } from "./network";
import QR from "qrcode";
const prefix = "mtl-test-v1/";
export function wallet() {
  let active: ReturnType<typeof key> | undefined;
  let generation = 0;
  function lock() {
    generation++;
    active = undefined;
  }
  function current(a: string) {
    check(active?.publicKey() === a);
    return active!;
  }
  async function add(a: string, box: string) {
    check(!localStorage.getItem(prefix + a));
    localStorage.setItem(prefix + a, box);
    return a;
  }
  return {
    lock,
    name: (a: string) =>
      localStorage.getItem("name/" + a) || "Кошелёк " + a.slice(-5),
    rename: (a: string, name: string) =>
      localStorage.setItem("name/" + address(a), name.trim().slice(0, 32)),
    enrolled: (a: string) => !!localStorage.getItem("device/" + a),
    async supportsDevice() {
      if (typeof PublicKeyCredential === "undefined") return false;
      const capabilities = await PublicKeyCredential.getClientCapabilities?.();
      return (
        capabilities?.["extension:prf"] === true &&
        capabilities.userVerifyingPlatformAuthenticator === true
      );
    },
    review,
    submit,
    history,
    build,
    PaymentError,
    assets: (a: string): Awaited<ReturnType<typeof balance>>["assets"] =>
      JSON.parse(localStorage.getItem("assets/" + a) || "[]"),
    list: () =>
      Object.keys(localStorage)
        .filter((k) => k.startsWith(prefix))
        .map((k) => address(k.slice(prefix.length))),
    qr: (a: string) => QR.toDataURL(address(a)),
    watch: (a: string) => add(address(a), "watch"),
    readonly: (a: string) => localStorage.getItem(prefix + a) === "watch",
    async create(secret: string, password: string, file?: File, recovery = "") {
      if (file) check(file.size < 1024 && password !== recovery);
      const k = file
        ? await openBox(await file.text(), recovery, "backup")
        : key(secret);
      return add(k.publicKey(), await seal(k, password, "local"));
    },
    async unlock(a: string, password?: string) {
      const token = ++generation;
      const device =
        password === undefined
          ? JSON.parse(localStorage.getItem("device/" + a) || "null")
          : null;
      const k = device
        ? await openBox(device.box, (await prf(a, device.id)).secret, "prf")
        : await openBox(localStorage.getItem(prefix + a)!, password!, "local");
      check(token === generation && k.publicKey() === a);
      active = k;
    },
    async enroll(a: string) {
      const { secret, id } = await prf(a);
      const box = await seal(current(a), secret, "prf");
      localStorage.setItem("device/" + a, JSON.stringify({ id, box }));
    },
    async backup(a: string, recovery: string) {
      const box = await seal(current(a), recovery, "backup");
      const link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([box]));
      link.download = "mtl-testnet.json";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 5000);
    },
    cached: (a: string) => localStorage.getItem("balance/" + a) || "Нет данных",
    async refresh(a: string) {
      const b = await balance(a);
      localStorage.setItem("assets/" + a, JSON.stringify(b.assets));
      localStorage.setItem("balance/" + a, b.value + " XLM · " + b.date);
      return b.seq;
    },
    approve: (a: string, raw: string) => sign(raw, current(a)),
  };
}
