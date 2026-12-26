export function localeHref(path: string, locale: string): string {
  if (!locale || locale === "zh-CN") return path;
  return `${path}${path.includes("?") ? "&" : "?"}locale=${encodeURIComponent(locale)}`;
}
