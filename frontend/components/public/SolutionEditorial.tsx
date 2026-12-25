import type { Block, MediaAsset } from "@/lib/api";
import { ContentCards } from "./ContentCards";

export function SolutionEditorial({ block, media }: { block: Block; media?: Record<string, MediaAsset> }) {
  return <ContentCards block={{ ...block, variant: block.variant || "editorial" }} media={media} />;
}
