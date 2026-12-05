import { useEffect, useRef, useState } from "react";
import { t } from "../i18n";
import { passwords } from "../passwords";
import { holdThumb, thumbnail, type PdfRef } from "../pdf";

interface Props {
  file: PdfRef;
  page: number;
  rotate: number;
  width?: number;
}

/** Görünür olunca çizilen sayfa küçük resmi. Ek döndürme CSS ile gösterilir. */
export default function Thumb({ file, page, rotate, width = 150 }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [visible, setVisible] = useState(false);
  // Resim yüklenemedi (adres serbest bırakılmış olabilir): bir kez yeniden iste.
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => e.isIntersecting && setVisible(true), {
      rootMargin: "400px",
    });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  useEffect(() => {
    if (!visible) return;
    let alive = true;
    let release: (() => void) | null = null;
    thumbnail(file, page, width, passwords.get(file.id))
      .then((u) => {
        if (!alive) return;
        // Gösterilen adres önbellekten düşse de bu bileşen kaldırılana kadar serbest bırakılmaz.
        release = holdThumb(u);
        setSrc(u);
      })
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
      release?.();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible, file.id, file.version, file.updated, page, width, attempt]);

  const onError = () => {
    setSrc(null);
    if (attempt === 0) setAttempt(1);
    else setFailed(true);
  };

  return (
    <div ref={ref} className={`thumb-box${!src && !failed ? " loading" : ""}`}>
      {src ? (
        <img
          src={src}
          alt=""
          draggable={false}
          style={{ transform: `rotate(${rotate}deg)` }}
          onError={onError}
        />
      ) : (
        <span className="thumb-placeholder">{failed ? t("Çizilemedi") : ""}</span>
      )}
    </div>
  );
}
