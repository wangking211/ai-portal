import { Fragment } from "react";
import { LeadForm } from "./LeadForm";
import type { Block, MediaAsset } from "@/lib/api";
import { SolutionBlueprint } from "./public/SolutionBlueprint";
import { PublicHero } from "./public/PublicHero";
import { ContentCards } from "./public/ContentCards";
import { ProductGrid } from "./public/ProductGrid";
import { SolutionEditorial } from "./public/SolutionEditorial";
import { FeatureSplit } from "./public/FeatureSplit";
import { Timeline } from "./public/Timeline";
import { ContactCTA } from "./public/ContactCTA";
import { PublicLink } from "./public/PublicLink";

const CARD_TYPES = ["cards", "product_matrix", "solutions", "course_catalog"];

export function Blocks({
  blocks,
  media,
  youthGate = false,
  locale = "zh-CN",
  previewMode = false,
  theme = "",
  path = "",
}: {
  blocks: Block[];
  media?: Record<string, MediaAsset>;
  youthGate?: boolean;
  locale?: string;
  previewMode?: boolean;
  theme?: string;
  path?: string;
}) {
  const linkProps = { locale, previewMode };
  const solutionSlug = path.match(/^\/solutions\/([a-z0-9-]+)$/)?.[1] || "";
  return (
    <div className="site-blocks">
      {blocks.map((block, index) => {
        const key = block.id || `${block.type}-${index}`;
        if (block.type === "hero") {
          const hero = <PublicHero block={block} media={media} locale={locale} previewMode={previewMode} theme={theme} />;
          if (index === 0 && solutionSlug && theme === "mizhike-blue") {
            return (
              <Fragment key={key}>
                {hero}
                <SolutionBlueprint slug={solutionSlug} />
              </Fragment>
            );
          }
          return <Fragment key={key}>{hero}</Fragment>;
        }
        if (CARD_TYPES.includes(block.type)) {
          if (block.type === "product_matrix") return <ProductGrid key={key} block={block} media={media} locale={locale} previewMode={previewMode} />;
          if (block.type === "solutions") return <SolutionEditorial key={key} block={block} media={media} locale={locale} previewMode={previewMode} />;
          return <ContentCards key={key} block={block} media={media} locale={locale} previewMode={previewMode} />;
        }
        if (block.type === "feature_split") {
          return <FeatureSplit key={key} block={block} media={media} />;
        }
        if (block.type === "feature_list" || block.type === "timeline" || block.type === "program_path") {
          return <Timeline key={key} block={{ ...block, type: block.type === "program_path" ? "timeline" : block.type }} />;
        }
        if (block.type === "cta") {
          return <ContactCTA key={key} block={block} locale={locale} previewMode={previewMode} />;
        }
        if (block.type === "lead_form") {
          return (
            <section className="site-section" key={key}>
              <div className="site-wrap site-lead-wrap">
                <h2>需求咨询</h2>
                {previewMode ? (
                  <p className="typed-pending" data-preview-inert="true">
                    草稿预览模式不提供咨询提交；正式咨询入口需在发布并通过联调后开放。
                  </p>
                ) : (
                  <LeadForm youthGate={youthGate} variant={theme === "mizhike-blue" ? "website" : "default"} />
                )}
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
                <PublicLink className="site-btn" href={resolved.href} {...linkProps}>
                  查看详情
                </PublicLink>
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
