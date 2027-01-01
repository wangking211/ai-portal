"use client";

import { useEffect, useMemo, useState } from "react";
import type { BlockItem, MediaAsset } from "@/lib/api";
import { ResponsiveMedia } from "./ResponsiveMedia";
import { PublicLink } from "./PublicLink";
import { CategoryGlyph, hasCategoryGlyph } from "./CategoryGlyph";

function initials(title: string): string {
  const text = title.trim();
  if (!text) return "";
  const cjkChars = Array.from(text).filter((char) => /[\u3400-\u9fff]/.test(char));
  if (cjkChars.length >= 2) return cjkChars.slice(0, 2).join("");
  if (cjkChars.length === 1) return cjkChars[0];
  const words = text.split(/\s+/).filter(Boolean);
  if (words.length > 1) return words.map((word) => word[0]).join("").slice(0, 2).toUpperCase();
  return Array.from(text).slice(0, 2).join("").toUpperCase();
}

const STORAGE_PREFIX = "ai-portal:catalog:";

export function CatalogDirectory({
  items,
  media,
  locale = "zh-CN",
  previewMode = false,
}: {
  items: BlockItem[];
  media: Record<string, MediaAsset>;
  locale?: string;
  previewMode?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [restored, setRestored] = useState(false);

  useEffect(() => {
    if (previewMode || typeof window === "undefined") return;
    try {
      const raw = window.sessionStorage.getItem(`${STORAGE_PREFIX}block:${window.location.pathname}`);
      if (raw) {
        const saved = JSON.parse(raw) as { query?: string; category?: string };
        if (typeof saved.query === "string") setQuery(saved.query.slice(0, 80));
        if (typeof saved.category === "string") setCategory(saved.category.slice(0, 80));
      }
    } catch {
      // sessionStorage can be unavailable in hardened browser privacy modes.
    }
    setRestored(true);
  }, [previewMode]);

  useEffect(() => {
    if (previewMode || !restored || typeof window === "undefined") return;
    try {
      window.sessionStorage.setItem(
        `${STORAGE_PREFIX}block:${window.location.pathname}`,
        JSON.stringify({ query: query.slice(0, 80), category: category.slice(0, 80) }),
      );
    } catch {
      // ignore storage failures; filters still work for the current view
    }
  }, [query, category, restored, previewMode]);

  const categories = useMemo(
    () => Array.from(new Set(items.map((item) => item.category || "").filter(Boolean))),
    [items],
  );
  const visible = items.filter((item) => {
    const haystack = `${item.title || item.name || ""} ${item.body || item.summary || ""} ${item.category || ""}`.toLowerCase();
    const matchesQuery = !query.trim() || haystack.includes(query.trim().toLowerCase());
    const matchesCategory = !category || item.category === category;
    return matchesQuery && matchesCategory;
  });
  const filtered = Boolean(query.trim() || category);
  return (
    <>
      <div className="site-filters" role="search" aria-label="目录筛选">
        <label className="site-filter-field">
          <span className="site-visually-hidden">搜索名称、能力或场景</span>
          <input
            id="search"
            type="search"
            placeholder="搜索名称、能力或场景"
            aria-label="搜索名称、能力或场景"
            maxLength={80}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
        </label>
        <label className="site-filter-field">
          <span className="site-visually-hidden">按分类筛选</span>
          <select id="category" aria-label="分类" value={category} onChange={(event) => setCategory(event.target.value)}>
            <option value="">全部分类</option>
            {categories.map((item) => (
              <option key={item} value={item}>{item}</option>
            ))}
          </select>
        </label>
        {filtered ? (
          <button
            type="button"
            className="site-btn site-btn-secondary site-filter-clear"
            onClick={() => {
              setQuery("");
              setCategory("");
            }}
          >
            清除筛选
          </button>
        ) : null}
      </div>
      <p className="site-result-count" role="status" aria-live="polite">
        显示 {visible.length} / {items.length} 项{query.trim() ? ` · 搜索「${query.trim().slice(0, 40)}」` : ""}
      </p>
      <div className="site-cards variant-directory" id="catalog-results">
        {visible.map((item, index) => {
          const title = item.title || item.name || "";
          const body = item.body || item.summary || "";
          const rawImage = item.assetId ? media[item.assetId] : undefined;
          const image = rawImage && (!rawImage.approvalState || rawImage.approvalState === "approved") ? rawImage : undefined;
          const tag = item.status || item.category || "";
          const className = image ? "site-card site-photo-card" : "site-card site-product-card";
          const inner = image ? (
            <>
              <ResponsiveMedia image={image} sizes="(max-width: 767px) 100vw, (max-width: 1200px) 50vw, 33vw" />
              <div className="site-photo-text">
                {tag ? <span className="site-tag">{tag}</span> : null}
                <h3>{title}</h3>
                <p>{body}</p>
                {item.href ? <span className="site-more">了解详情 →</span> : null}
              </div>
            </>
          ) : (
            <>
              {hasCategoryGlyph(item.category) ? (
                <span className="site-glyph" aria-hidden="true">
                  <CategoryGlyph category={item.category} />
                </span>
              ) : (
                <span className="site-sig" aria-hidden="true">{initials(title)}</span>
              )}
              {tag ? <span className="site-tag">{tag}</span> : null}
              <h3>{title}</h3>
              <p>{body}</p>
              {item.href ? <span className="site-more">了解详情 →</span> : null}
            </>
          );
          return item.href ? (
            <PublicLink
              className={className}
              href={item.href}
              locale={locale}
              previewMode={previewMode}
              dataCategory={item.category || ""}
              key={`${item.href}-${index}`}
            >
              {inner}
            </PublicLink>
          ) : (
            <article className={className} data-category={item.category || ""} key={`${title}-${index}`}>
              {inner}
            </article>
          );
        })}
      </div>
      {visible.length === 0 ? (
        <div className="site-empty" id="empty-filter" role="status">
          <p>没有匹配的内容。</p>
          {filtered ? (
            <button
              type="button"
              className="site-btn site-btn-secondary"
              onClick={() => {
                setQuery("");
                setCategory("");
              }}
            >
              查看全部条目
            </button>
          ) : null}
        </div>
      ) : null}
    </>
  );
}
