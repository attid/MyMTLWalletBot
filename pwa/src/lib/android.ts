import { check, PaymentError } from "./domain";

export const android = import.meta.env?.VITE_ANDROID === "1";

type Bridge = {
  postMessage: (data: string) => void;
  onmessage: ((event: MessageEvent<string>) => void) | null;
};

async function request(
  data:
    | { op: "save"; box: string }
    | { op: "available" }
    | { op: "unlock" | "enroll" | "delete"; account: string; id: string },
) {
  const host = window as Window & { mtlBiometric?: Bridge; mtlBackup?: Bridge };
  const bridge = data.op === "save" ? host.mtlBackup : host.mtlBiometric;
  check(bridge && !bridge.onmessage);
  const token = crypto.randomUUID();
  try {
    return await new Promise<string>((resolve, reject) => {
      const timeout = setTimeout(() => reject(Error()), 90000);
      bridge.onmessage = ({ data }) => {
        const response = JSON.parse(data);
        if (response.token !== token) return;
        clearTimeout(timeout);
        resolve(response.value);
      };
      bridge.postMessage(JSON.stringify({ token, ...data }));
    });
  } finally {
    bridge.onmessage = null;
  }
}

export async function available() {
  return (await request({ op: "available" })) === "yes";
}

export async function biometric(account: string, existing?: string) {
  const id = existing ?? crypto.randomUUID();
  const result = await request({
    op: existing ? "unlock" : "enroll",
    account,
    id,
  });
  if (!result)
    throw new PaymentError(
      "Биометрия не подтверждена. Вход по паролю доступен.",
    );
  const secret = Uint8Array.from(atob(result), (c) => c.charCodeAt(0));
  check(secret.length === 32);
  return { id, secret: secret.buffer };
}

export async function forget(account: string, id: string) {
  check((await request({ op: "delete", account, id })) === "ok");
}

export async function saveBackup(box: string) {
  const result = await request({ op: "save", box }).catch(() => "error");
  if (result !== "saved")
    throw new PaymentError(
      result === "cancel"
        ? "Сохранение копии отменено."
        : "Не удалось подтвердить сохранение копии. Проверьте файл и повторите попытку.",
    );
}
