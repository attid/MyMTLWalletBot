<script lang="ts">
  import { onDestroy, tick } from "svelte";
  let { receive }: { receive: (value: string) => void } = $props();
  let video = $state<HTMLVideoElement>();
  let active = $state(false),
    reading = $state(false),
    error = $state("");
  let stream: MediaStream | undefined,
    timer: ReturnType<typeof setTimeout>,
    generation = 0;
  function stop() {
    generation++;
    clearTimeout(timer);
    stream?.getTracks().forEach((t) => t.stop());
    stream = undefined;
    active = reading = false;
  }
  onDestroy(stop);
  async function scan(
    image: CanvasImageSource,
    width: number,
    height: number,
    id: number,
  ) {
    const { default: jsQR } = await import("jsqr");
    if (id !== generation) return false;
    const ratio = Math.min(1, 1600 / Math.max(width, height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
    const qr = jsQR(
      ctx.getImageData(0, 0, canvas.width, canvas.height).data,
      canvas.width,
      canvas.height,
    );
    if (!qr) return false;
    stop();
    if (!/^web\+stellar:(pay|tx)\?/.test(qr.data))
      error = "В QR нет ссылки SEP-7.";
    else receive(qr.data);
    return true;
  }
  async function start() {
    stop();
    error = "";
    active = true;
    const id = generation;
    try {
      const media = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" } },
        audio: false,
      });
      if (id !== generation) {
        media.getTracks().forEach((t) => t.stop());
        return;
      }
      stream = media;
      await tick();
      if (id !== generation || !video) return;
      video.srcObject = stream;
      await video.play();
      const frame = async () => {
        if (id !== generation || !video) return;
        try {
          if (
            video.videoWidth &&
            (await scan(video, video.videoWidth, video.videoHeight, id))
          )
            return;
          if (id === generation) timer = setTimeout(frame, 250);
        } catch {
          if (id === generation) {
            stop();
            error = "Ошибка чтения камеры. Выберите изображение.";
          }
        }
      };
      await frame();
    } catch {
      if (id === generation) {
        stop();
        error = "Камера недоступна. Разрешите доступ или выберите изображение.";
      }
    }
  }
  async function load(input: HTMLInputElement) {
    const f = input.files?.[0];
    input.value = "";
    if (!f) return;
    stop();
    error = "";
    reading = true;
    const id = generation;
    let img: ImageBitmap | undefined;
    try {
      if (
        f.size > 12 * 1024 * 1024 ||
        !["image/jpeg", "image/png", "image/webp"].includes(f.type)
      )
        throw Error();
      img = await createImageBitmap(f);
      if (!(await scan(img, img.width, img.height, id)) && id === generation)
        error = "QR-код не найден.";
    } catch {
      if (id === generation) error = "Выберите PNG, JPEG или WebP до 12 МБ.";
    } finally {
      img?.close();
      if (id === generation) reading = false;
    }
  }
</script>

<svelte:document
  onvisibilitychange={() => {
    if (document.hidden) stop();
  }}
/>
{#if active}
  <video bind:this={video} muted playsinline aria-label="Камера QR"></video>
  <button onclick={stop}>Остановить камеру</button>
{:else}
  <button disabled={reading} onclick={start}>Сканировать QR</button>
  <label>
    QR из изображения<input
      type="file"
      accept="image/jpeg,image/png,image/webp"
      disabled={reading}
      onchange={(e) => load(e.currentTarget)}
    />
  </label>
{/if}
{#if error}<p role="alert">{error}</p>{/if}

<style>
  video,
  input {
    display: block;
    width: 100%;
    margin: 8px 0;
  }
  video {
    max-height: 320px;
  }
  button {
    background: light-dark(#e1efee, #24474c);
    color: light-dark(#115953, #82eed6);
    border: 0;
    border-radius: 12px;
    padding: 12px;
    cursor: pointer;
    font: inherit;
    margin: 8px 0;
  }
  label {
    display: block;
    margin: 10px 0;
  }
</style>
