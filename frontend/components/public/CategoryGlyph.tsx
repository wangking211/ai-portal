/**
 * Unified geometric placeholder glyphs for the five capability domains.
 * Task pack allows unified geometric placeholders until official product icons are approved;
 * these are decorative (aria-hidden) and not official product logos.
 */
export const CATEGORY_GLYPHS: Record<string, string> = {
  企业智能与协作: "enterprise",
  知识与内容智能: "knowledge",
  学习与教育: "learning",
  人才与职业发展: "talent",
  产业与商业应用: "industry",
};

export function hasCategoryGlyph(category?: string): boolean {
  return Boolean(category && category in CATEGORY_GLYPHS);
}

export function CategoryGlyph({ category }: { category?: string }) {
  const kind = category ? CATEGORY_GLYPHS[category] : undefined;
  if (!kind) return null;
  const common = {
    viewBox: "0 0 24 24",
    width: 24,
    height: 24,
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.7,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
  };
  if (kind === "enterprise") {
    return (
      <svg {...common}>
        <rect x="3" y="3" width="7" height="7" rx="1.5" />
        <rect x="14" y="14" width="7" height="7" rx="1.5" />
        <path d="M10 6.5h4a3 3 0 0 1 3 3V14" />
        <path d="M14 17.5h-4a3 3 0 0 1-3-3V10" />
      </svg>
    );
  }
  if (kind === "knowledge") {
    return (
      <svg {...common}>
        <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z" />
        <path d="M4 20.5V5.5" />
        <path d="M8 7h8M8 11h6" />
      </svg>
    );
  }
  if (kind === "learning") {
    return (
      <svg {...common}>
        <path d="M3 9l9-4 9 4-9 4-9-4z" />
        <path d="M7 11.5V16c0 1.5 2.2 2.5 5 2.5s5-1 5-2.5v-4.5" />
        <path d="M21 9v5" />
      </svg>
    );
  }
  if (kind === "talent") {
    return (
      <svg {...common}>
        <circle cx="9" cy="8" r="3" />
        <path d="M3.5 20c0-3 2.5-5 5.5-5s5.5 2 5.5 5" />
        <path d="M16 8l4-3M17 5h3v3" />
      </svg>
    );
  }
  return (
    <svg {...common}>
      <path d="M4 21V8l6-4v17" />
      <path d="M10 10h8a2 2 0 0 1 2 2v9" />
      <path d="M3 21h18" />
      <path d="M7 10v.01M7 14v.01M14 14v.01M14 17v.01" />
    </svg>
  );
}
