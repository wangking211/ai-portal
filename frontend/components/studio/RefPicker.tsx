"use client";

import { useEffect, useRef, useState } from "react";
import { describeFailure, studio, type OptionItem } from "@/lib/studio";
import { SourceBadge, swap } from "./fields";

/**
 * Ordered reference selector backed by the scoped options API (site owner + platform templates only).
 * Free-text IDs are not accepted: an entry can only be added from a server-returned option.
 */
export function RefPicker({
  label,
  siteId,
  locale,
  type,
  values,
  onChange,
  locked = false,
  disabled = false,
  maxItems = 40,
}: {
  label: string;
  siteId: string;
  locale: string;
  type: string;
  values: string[];
  onChange: (values: string[]) => void;
  locked?: boolean;
  disabled?: boolean;
  maxItems?: number;
}) {
  const [query, setQuery] = useState("");
  const [options, setOptions] = useState<OptionItem[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [known, setKnown] = useState<Record<string, OptionItem>>({});
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const controller = useRef<AbortController | null>(null);
  const off = disabled || locked;

  async function search(append: boolean) {
    controller.current?.abort();
    const ctl = new AbortController();
    controller.current = ctl;
    const result = await studio.options({ siteId, locale, type, q: query.trim() || undefined, cursor: append ? cursor : undefined, limit: 20 }, ctl.signal);
    if (ctl.signal.aborted) return;
    if (!result.ok) {
      if (!result.aborted) setError(describeFailure(result));
      return;
    }
    setError("");
    setOptions((current) => (append ? [...current, ...result.data.items] : result.data.items));
    setCursor(result.data.nextCursor);
    setKnown((current) => {
      const next = { ...current };
      for (const item of result.data.items) next[item.code] = item;
      return next;
    });
  }

  useEffect(() => {
    controller.current?.abort();
    setOptions([]);
    setCursor(null);
    setKnown({});
    setOpen(false);
    return () => controller.current?.abort();
  }, [siteId, locale, type]);

  return (
    <fieldset className="studio-fieldset">
      <legend>
        {label}
        <SourceBadge locked={locked} />
      </legend>
      {values.length === 0 ? <p className="muted">未选择</p> : null}
      <ol className="studio-refs">
        {values.map((ref, index) => (
          <li key={ref}>
            <code>{ref}</code> {known[ref] ? `· ${known[ref].title}` : null}
            {known[ref] && !known[ref].publishedOnSite ? <span className="studio-badge">本站未发布</span> : null}
            <button type="button" disabled={off || index === 0} onClick={() => onChange(swap(values, index, index - 1))} aria-label="上移">
              ↑
            </button>
            <button type="button" disabled={off || index === values.length - 1} onClick={() => onChange(swap(values, index, index + 1))} aria-label="下移">
              ↓
            </button>
            <button type="button" disabled={off} onClick={() => onChange(values.filter((item) => item !== ref))}>
              移除
            </button>
          </li>
        ))}
      </ol>
      {!off ? (
        <div className="studio-ref-search">
          <input aria-label={`搜索${label}`} value={query} maxLength={80} onChange={(event) => setQuery(event.target.value)} placeholder="按名称或编码搜索" />
          <button
            type="button"
            onClick={() => {
              setOpen(true);
              void search(false);
            }}
          >
            搜索授权目录
          </button>
        </div>
      ) : null}
      {error ? <p role="alert">{error}</p> : null}
      {open && !off ? (
        <ul className="studio-options">
          {options.length === 0 ? <li className="muted">没有可选条目（仅显示本站所有者与平台模板）</li> : null}
          {options.map((item) => (
            <li key={item.entityId}>
              <button type="button" disabled={values.includes(item.code) || values.length >= maxItems} onClick={() => onChange([...values, item.code])}>
                {values.includes(item.code) ? "已选" : "添加"}
              </button>
              <code>{item.code}</code> · {item.title}
              {item.hours ? ` · ${item.hours} 学时` : ""} · {item.state} · r{item.revision}
              {item.publishedOnSite ? null : <span className="studio-badge">本站未发布</span>}
              {item.readOnlySource ? <span className="studio-badge">平台模板</span> : null}
            </li>
          ))}
          {cursor ? (
            <li>
              <button type="button" onClick={() => void search(true)}>
                加载更多
              </button>
            </li>
          ) : null}
        </ul>
      ) : null}
    </fieldset>
  );
}
