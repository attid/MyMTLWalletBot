import { isTestnet } from "./stellar-network";
import { check, key, PaymentError } from "./domain";
import { seal, openBox, prf, wrapAppKey, unwrapAppKey } from "./vault";

export const groupSlot = isTestnet ? "mtl-testnet-app-v1" : "mtl-public/app-v1";
type Group = {
  password: string;
  device?: { id: string; box: string };
  members: Record<string, string>;
};
const label = isTestnet ? "MTL Wallet · Testnet" : "MTL Wallet";
const read = (): Group | null =>
  JSON.parse(localStorage.getItem(groupSlot) ?? "null");
const wipe = (value: ArrayBuffer) => new Uint8Array(value).fill(0);
function save(group: Group, before: string | null) {
  check(localStorage.getItem(groupSlot) === before);
  if (Object.keys(group.members).length)
    localStorage.setItem(groupSlot, JSON.stringify(group));
  else localStorage.removeItem(groupSlot);
}
export function groupInfo(a: string) {
  try {
    const group = read();
    const members = Object.keys(group?.members ?? {});
    return { members, joined: members.includes(a), device: !!group?.device };
  } catch {
    return { members: [], joined: false, device: false };
  }
}
export function detach(a: string) {
  const before = localStorage.getItem(groupSlot);
  const group = read();
  if (group?.members[a]) {
    delete group.members[a];
    save(group, before);
  }
}

export async function configure(
  k: ReturnType<typeof key>,
  action: "join" | "enable" | "disable" | "change",
  pass: string,
  validate: () => void,
  next = "",
) {
  const before = localStorage.getItem(groupSlot);
  const existing = read();
  const a = k.publicKey();
  if (action === "join") check(!existing?.members[a]);
  else check(existing?.members[a]);
  const raw = existing
    ? await unwrapAppKey(existing.password, pass).catch(() => {
        throw new PaymentError(
          "Неверный пароль приложения или повреждена запись общего входа.",
        );
      })
    : crypto.getRandomValues(new Uint8Array(32)).buffer;
  try {
    const group: Group = existing ?? {
      password: await wrapAppKey(raw, pass),
      members: {},
    };
    if (action === "join") {
      const box = await seal(k, raw, "member");
      check((await openBox(box, raw, "member")).publicKey() === a);
      group.members[a] = box;
    } else if (action === "enable") {
      const { id, secret } = await prf(label).catch(() => {
        throw new PaymentError(
          "PRF недоступен. Общий пароль приложения продолжает работать.",
        );
      });
      group.device = { id, box: await wrapAppKey(raw, secret) };
    } else if (action === "disable") {
      delete group.device;
    } else {
      if (next === pass)
        throw new PaymentError("Выберите другой пароль приложения.");
      group.password = await wrapAppKey(raw, next);
    }
    if (!existing || action === "change") {
      const test = await unwrapAppKey(
        group.password,
        action === "change" ? next : pass,
      );
      try {
        check(
          (await openBox(group.members[a], test, "member")).publicKey() === a,
        );
      } finally {
        wipe(test);
      }
    }
    validate();
    save(group, before);
  } finally {
    wipe(raw);
  }
}

export function groupSession() {
  let session: { raw: ArrayBuffer; snapshot: string } | undefined;
  function close() {
    if (session) wipe(session.raw);
    session = undefined;
  }
  function valid() {
    return !!session && localStorage.getItem(groupSlot) === session.snapshot;
  }
  return {
    close,
    valid,
    async unlock(a: string, pass: string | undefined, validate: () => void) {
      close();
      const snapshot = localStorage.getItem(groupSlot);
      const group = read();
      check(snapshot && group?.members[a]);
      const device = group.device;
      if (pass === undefined) check(device);
      const raw =
        pass !== undefined
          ? await unwrapAppKey(group.password, pass)
          : await unwrapAppKey(
              device!.box,
              (await prf(label, device!.id)).secret,
            );
      try {
        const k = await openBox(group.members[a], raw, "member");
        validate();
        check(
          k.publicKey() === a && snapshot === localStorage.getItem(groupSlot),
        );
        session = { raw, snapshot };
        return k;
      } catch (e) {
        wipe(raw);
        throw e;
      }
    },
    async switchTo(a: string) {
      check(valid());
      const group = read();
      check(group?.members[a]);
      const k = await openBox(group.members[a], session!.raw, "member");
      check(valid() && k.publicKey() === a);
      return k;
    },
  };
}
