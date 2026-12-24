import { LeadForm } from "./LeadForm";
import type { Block } from "@/lib/api";

export function Blocks({ blocks }: { blocks: Block[] }) {
  return (
    <div className="stack">
      {blocks.map((block, index) => {
        if (block.type === "hero") {
          return (
            <section className="hero" key={index}>
              {block.kicker ? <div className="kicker">{block.kicker}</div> : null}
              <h1>{block.title}</h1>
              <p>{block.body}</p>
            </section>
          );
        }
        if (["cards", "product_matrix", "solutions", "course_catalog", "program_path", "faq"].includes(block.type)) {
          return (
            <section key={index}>
              {block.title ? <h2>{block.title}</h2> : null}
              <div className="row">
                {(block.items || []).map((item, itemIndex) => (
                  <article className="item" key={itemIndex}>
                    <h3>{item.title || item.name}</h3>
                    {item.status ? <p className="status">{item.status}</p> : null}
                    <p>{item.body || item.summary}</p>
                  </article>
                ))}
              </div>
            </section>
          );
        }
        if (block.type === "cta") {
          return (
            <section className="hero" key={index}>
              <h2>{block.title}</h2>
              <a className="btn" href={block.href || "/contact"}>{block.label || "继续"}</a>
            </section>
          );
        }
        if (block.type === "lead_form") {
          return <LeadForm key={index} />;
        }
        return null;
      })}
    </div>
  );
}
