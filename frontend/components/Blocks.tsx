import { LeadForm } from "./LeadForm";
import type { Block, MediaAsset } from "@/lib/api";
import { PublicHero } from "./public/PublicHero";
import { ContentCards } from "./public/ContentCards";
import { ProductGrid } from "./public/ProductGrid";
import { SolutionEditorial } from "./public/SolutionEditorial";
import { FeatureSplit } from "./public/FeatureSplit";
import { Timeline } from "./public/Timeline";
import { ContactCTA } from "./public/ContactCTA";

const CARD_TYPES = ["cards", "product_matrix", "solutions", "course_catalog"];

export function Blocks({
  blocks,
  media,
  youthGate = false,
}: {
  blocks: Block[];
  media?: Record<string, MediaAsset>;
  youthGate?: boolean;
}) {
  return (
    <div className="site-blocks">
      {blocks.map((block, index) => {
        const key = block.id || `${block.type}-${index}`;
        if (block.type === "hero") {
          return <PublicHero key={key} block={block} media={media} />;
        }
        if (CARD_TYPES.includes(block.type)) {
          if (block.type === "product_matrix") return <ProductGrid key={key} block={block} media={media} />;
          if (block.type === "solutions") return <SolutionEditorial key={key} block={block} media={media} />;
          return <ContentCards key={key} block={block} media={media} />;
        }
        if (block.type === "feature_split") {
          return <FeatureSplit key={key} block={block} media={media} />;
        }
        if (block.type === "feature_list" || block.type === "timeline" || block.type === "program_path") {
          return <Timeline key={key} block={{ ...block, type: block.type === "program_path" ? "timeline" : block.type }} />;
        }
        if (block.type === "cta") {
          return <ContactCTA key={key} block={block} />;
        }
        if (block.type === "lead_form") {
          return (
            <section className="site-section" key={key}>
              <div className="site-wrap site-lead-wrap">
                <h2>需求咨询</h2>
                <LeadForm youthGate={youthGate} />
              </div>
            </section>
          );
        }
        if (block.type === "content_ref") {
          const resolved = block.resolved;
          if (!resolved) return null;
          return (
            <section className="site-section" key={key}>
              <div className="site-wrap">
                <p className="typed-kicker">固定版本 r{block.revision}</p>
                <h2>{block.title || resolved.title}</h2>
                <p>{resolved.summary}</p>
                <a className="site-btn" href={resolved.href}>
                  查看详情
                </a>
              </div>
            </section>
          );
        }
        if (block.type === "faq") {
          return (
            <section className="site-section" key={key}>
              <div className="site-wrap">
                <h2>{block.title}</h2>
                <div className="site-faq">
                  {(block.items || []).map((item, itemIndex) => (
                    <details key={`${item.title || itemIndex}-${itemIndex}`}>
                      <summary>{item.title || item.name}</summary>
                      {item.body || item.summary ? <p>{item.body || item.summary}</p> : null}
                    </details>
                  ))}
                </div>
              </div>
            </section>
          );
        }
        return null;
      })}
    </div>
  );
}
