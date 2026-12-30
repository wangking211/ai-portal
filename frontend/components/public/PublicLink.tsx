import { localeHref } from "@/lib/localeHref";

const INTERNAL_PATH = /^\/(?!\/)/;

function resolveHref(href: string, locale: string): { href: string; external: boolean } {
  const value = (href || "").trim();
  if (INTERNAL_PATH.test(value) && !value.includes("\\")) {
    return { href: localeHref(value, locale), external: false };
  }
  if (/^https:\/\//i.test(value)) {
    return { href: value, external: true };
  }
  return { href: localeHref("/", locale), external: false };
}

/**
 * Public link boundary: locale preservation, inert draft preview rendering and safe target handling.
 * Preview mode never emits an interactive anchor (including approved CTA blocks).
 */
export function PublicLink({
  href,
  locale = "zh-CN",
  previewMode = false,
  className,
  children,
  ariaCurrent,
  ariaLabel,
  dataCategory,
}: {
  href: string;
  locale?: string;
  previewMode?: boolean;
  className?: string;
  children: React.ReactNode;
  ariaCurrent?: "page";
  ariaLabel?: string;
  dataCategory?: string;
}) {
  if (previewMode) {
    return (
      <span
        className={className}
        aria-disabled="true"
        aria-label={ariaLabel}
        data-preview-inert="true"
        data-category={dataCategory}
      >
        {children}
      </span>
    );
  }
  const target = resolveHref(href, locale);
  return (
    <a
      className={className}
      href={target.href}
      aria-label={ariaLabel}
      aria-current={ariaCurrent}
      data-category={dataCategory}
      {...(target.external ? { target: "_blank", rel: "noopener noreferrer" } : {})}
    >
      {children}
    </a>
  );
}
