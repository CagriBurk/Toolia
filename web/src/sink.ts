import { useEffect, useRef } from "react";

/** Açık araç ekranının dosya alıcısı. Kutunun dışına bırakılan ya da yapıştırılan dosya buradan
 * araca verilir; yoksa tarayıcı dosyayı kendisi açıyor, yapıştırma da ekranı değiştiriyordu.
 * Ekranda tek alıcı olur; yan kutular (ör. filigran resmi) kayıt olmaz. */
export interface FileSink {
  take: (files: File[]) => void;
  busy: boolean;
}

let sink: { current: FileSink } | null = null;

export function currentSink(): FileSink | null {
  return sink?.current ?? null;
}

/** `take` null ise ekran şu an dosya almıyor. */
export function useFileSink(take: ((files: File[]) => void) | null, busy = false): void {
  const ref = useRef<FileSink>({ take: () => undefined, busy });
  ref.current = { take: take ?? (() => undefined), busy };
  const active = take !== null;
  useEffect(() => {
    if (!active) return;
    sink = ref;
    return () => {
      if (sink === ref) sink = null;
    };
  }, [active]);
}
