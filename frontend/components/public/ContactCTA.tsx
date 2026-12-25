import type { Block } from "@/lib/api";

export function ContactCTA({ block }: { block: Block }) {
  return (
    <section className="site-section">
      <div className="site-wrap">
        <div className="site-cta">
          <div>
            <h2>{block.title}</h2>
            {block.body ? <p>{block.body}</p> : null}
          </div>
          <a className="site-btn site-btn-light" href={block.href || "/contact"}>{block.label || "提交咨询"} <span aria-hidden="true">→</span></a>
        </div>
      </div>
    </section>
  );
}
