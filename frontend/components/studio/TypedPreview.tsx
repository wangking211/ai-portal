"use client";

import { useEffect, useState } from "react";
import { TypedContent } from "@/components/public/TypedContent";
import { describeFailure, studio, type PreviewPage } from "@/lib/studio";

const VIEWPORTS = [390, 768, 1440] as const;

/**
 * Renders a signed draft preview with the public renderer in inert mode.
 * The handle lives only in this component's props/memory: never in the URL, storage or analytics.
 */
export function TypedPreview({
  handle,
  theme,
  brand,
  onStale,
  onLoaded,
}: {
  handle: string;
  theme: string;
  brand: string;
  onStale: (reason: string) => void;
  onLoaded?: (page: PreviewPage) => void;
}) {
  const [page, setPage] = useState<PreviewPage | null>(null);
  const [error, setError] = useState("");
  const [width, setWidth] = useState<(typeof VIEWPORTS)[number]>(390);

  useEffect(() => {
    const controller = new AbortController();
    setPage(null);
    setError("");
    void studio.readPreview(handle, controller.signal).then((result) => {
      if (controller.signal.aborted) return;
      if (!result.ok) {
        if (result.aborted) return;
        const reason = result.status === 409 ? "草稿在预览生成后已变化，请重新生成候选" : result.status === 404 ? "预览已过期或无权查看" : describeFailure(result);
        setError(reason);
        if (result.status === 409 || result.status === 404) onStale(reason);
        return;
      }
      setPage(result.data);
      onLoaded?.(result.data);
    });
    return () => controller.abort();
  }, [handle, onStale, onLoaded]);

  if (error) return <p role="alert">{error}</p>;
  if (!page) return <p role="status">正在加载私有预览…</p>;
  const typed = page.page.typed;
  return (
    <section className="studio-preview" aria-label="草稿私有预览">
      <div className="studio-preview-bar">
        <strong>DRAFT · 未发布</strong>
        <span>
          {page.siteId} · {page.locale} · r{page.revision} · 绑定 g{page.bindingVersion} · {page.route}
        </span>
        <div role="group" aria-label="预览宽度">
          {VIEWPORTS.map((value) => (
            <button key={value} type="button" className={value === width ? "active" : undefined} aria-pressed={value === width} onClick={() => setWidth(value)}>
              {value}
            </button>
          ))}
        </div>
      </div>
      {page.facultyGrantPending ? <p className="typed-pending">师资授权在发布时由真实授权源重新校验；预览不代表授权有效。</p> : null}
      <div className="studio-preview-frame" style={{ width: `min(100%, ${width}px)` }}>
        <div className={`site-shell theme-${theme} layout-institutional`} lang={page.locale} data-preview-brand={brand}>
          <main className="site-main">{typed ? <TypedContent typed={typed} locale={page.locale} previewMode /> : <p>该类型没有详情页渲染。</p>}</main>
        </div>
      </div>
    </section>
  );
}
