import { ArrowLeft } from "lucide-react";
import type { ReactNode } from "react";
import { t } from "../i18n";
import { useRoute } from "../router";
import { TOOLS, toolForRoute } from "../tools";
import Icon from "./Icon";
import ToolGlyph from "./ToolGlyph";

/** Araç ekranının başlığı: konum (Araçlar / grup / araç), grup renkli bant, simge, başlık ve açıklama.
 * Araç, geçerli rotadan (yoksa başlıktan) bulunur; bulunamazsa yalnızca geri bağlantısı ve başlık.
 * `title` Türkçe verilir, burada çevrilir (araç adlarının çevirisi i18n/en/home.json'da). */
export default function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  const route = useRoute();
  const tool = toolForRoute(route.path[0]) ?? TOOLS.find((x) => x.title === title);

  const wide = !!tool && ["organize", "md", "edit"].includes(tool.id); // çalışma ekranı: başlık az yer kaplar

  // Üst menüdeki "Araçlar" bağlantısı ekranda tek kalsın: bunun adı farklı.
  const back = (
    <a href="#/araclar" className="crumb-back" aria-label={t("Araçlara dön")}>
      {!tool && <Icon icon={ArrowLeft} size={16} />}
      {t("Araçlar")}
    </a>
  );

  return (
    <div className="page-header">
      <nav aria-label={t("Konum çubuğu")} className="crumbs">
        <ol>
          <li>{back}</li>
          {tool && (
            <>
              <li>{t(tool.group)}</li>
              <li aria-current="page">{t(tool.title)}</li>
            </>
          )}
        </ol>
      </nav>
      <div className="page-header-main">
        {tool && (
          <ToolGlyph id={tool.id} size={wide ? 40 : 56} />
        )}
        <div className="page-header-text">
          <h1>{t(title)}</h1>
          {tool && <p className="page-header-desc">{t(tool.description)}</p>}
        </div>
        {children && <div className="page-header-extra">{children}</div>}
      </div>
    </div>
  );
}
