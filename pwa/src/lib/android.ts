import { check, PaymentError } from "./domain";

export const android = import.meta.env?.VITE_ANDROID === "1";

type Bridge = {
  postMessage: (data: string) => void;
  onmessage: ((event: MessageEvent<string>) => void) | null;
};

async function request(op: string, account?: string, id?: string) {
  const bridge = (window as Window & { mtlBiometric?: Bridge }).mtlBiometric;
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
      bridge.postMessage(JSON.stringify({ token, op, account, id }));
    });
  } finally {
    bridge.onmessage = null;
  }
}

export async function available() {
  return (await request("available")) === "yes";
}

export async function biometric(account: string, existing?: string) {
  const id = existing ?? crypto.randomUUID();
  const result = await request(existing ? "unlock" : "enroll", account, id);
  if (!result)
    throw new PaymentError(
      "Биометрия не подтверждена. Вход по паролю доступен.",
    );
  const secret = Uint8Array.from(atob(result), (c) => c.charCodeAt(0));
  check(secret.length === 32);
  return { id, secret: secret.buffer };
}

export async function forget(account: string, id: string) {
  check((await request("delete", account, id)) === "ok");
}
