import type { MediaAsset } from "@/lib/api";

export function ResponsiveMedia({
  image,
  sizes,
  priority = false,
}: {
  image: MediaAsset;
  sizes: string;
  priority?: boolean;
}) {
  return (
    <img
      src={image.url}
      srcSet={image.srcSet}
      sizes={sizes}
      alt={image.alt}
      width={image.width}
      height={image.height}
      loading={priority ? "eager" : "lazy"}
      fetchPriority={priority ? "high" : "auto"}
      decoding="async"
    />
  );
}
