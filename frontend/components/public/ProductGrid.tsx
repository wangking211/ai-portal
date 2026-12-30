import type { Block, MediaAsset } from "@/lib/api";
import { ContentCards } from "./ContentCards";

export function ProductGrid({
  block,
  media,
  locale = "zh-CN",
  previewMode = false,
}: {
  block: Block;
  media?: Record<string, MediaAsset>;
  locale?: string;
  previewMode?: boolean;
}) {
  return <ContentCards block={block} media={media} locale={locale} previewMode={previewMode} />;
}
