import type { Block } from "@/lib/api";

export function Timeline({ block }: { block: Block }) {
  const isTimeline = block.type === "timeline";
  return (
    <section className="site-section">
      <div className="site-wrap">
        <h2>{block.title}</h2>
        <div className={`site-steps${isTimeline ? " is-timeline" : ""}`}>
          {(block.items || []).map((item, index) => (
            <article className="site-step" key={`${item.title || idx(index)}-${index}`}>
              {isTimeline ? <div className="site-step-num" aria-hidden="true">{String(index + 1).padStart(2, "0")}</div> : null}
              <h3>{item.title || item.name}</h3>
              {item.body || item.summary ? <p>{item.body || item.summary}</p> : null}
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}

function idx(value: number): string {
  return String(value);
}
