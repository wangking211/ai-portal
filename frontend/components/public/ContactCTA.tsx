import type { Block } from "@/lib/api";
import { PublicLink } from "./PublicLink";

export function ContactCTA({
  block,
  locale = "zh-CN",
  previewMode = false,
}: {
  block: Block;
  locale?: string;
  previewMode?: boolean;
}) {
  const label = block.label || "提交咨询";
  return (
    <section className="site-section">
      <div className="site-wrap">
        <div className="site-cta">
          <div>
            <h2>{block.title}</h2>
            {block.body ? <p>{block.body}</p> : null}
          </div>
          <PublicLink className="site-btn site-btn-light" href={block.href || "/contact"} locale={locale} previewMode={previewMode}>
            {label} <span aria-hidden="true">→</span>
          </PublicLink>
        </div>
      </div>
    </section>
  );
}
