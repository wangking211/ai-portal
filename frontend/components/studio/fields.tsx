"use client";

export function SourceBadge({ locked }: { locked: boolean }) {
  if (!locked) return null;
  return (
    <span className="studio-badge" title="由授权源维护，Studio 只读">
      来源锁定
    </span>
  );
}

export function Field({
  label,
  value,
  onChange,
  multiline = false,
  maxLength,
  required = false,
  locked = false,
  disabled = false,
  type = "text",
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  multiline?: boolean;
  maxLength?: number;
  required?: boolean;
  locked?: boolean;
  disabled?: boolean;
  type?: "text" | "number";
}) {
  const off = disabled || locked;
  return (
    <label className="studio-field">
      <span>
        {label}
        {required ? <span aria-hidden="true"> *</span> : null}
        <SourceBadge locked={locked} />
      </span>
      {multiline ? (
        <textarea value={value} rows={4} maxLength={maxLength} required={required} disabled={off} onChange={(event) => onChange(event.target.value)} />
      ) : (
        <input type={type} value={value} maxLength={maxLength} required={required} disabled={off} onChange={(event) => onChange(event.target.value)} />
      )}
    </label>
  );
}

/** Ordered list of short strings (objectives, workflow steps, task steps). */
export function TextList({
  label,
  values,
  onChange,
  maxItems = 12,
  maxLength = 200,
  locked = false,
  disabled = false,
}: {
  label: string;
  values: string[];
  onChange: (values: string[]) => void;
  maxItems?: number;
  maxLength?: number;
  locked?: boolean;
  disabled?: boolean;
}) {
  const off = disabled || locked;
  return (
    <fieldset className="studio-fieldset">
      <legend>
        {label}
        <SourceBadge locked={locked} />
      </legend>
      {values.map((value, index) => (
        <div key={index} className="studio-row">
          <input
            aria-label={`${label} ${index + 1}`}
            value={value}
            maxLength={maxLength}
            disabled={off}
            onChange={(event) => onChange(values.map((item, itemIndex) => (itemIndex === index ? event.target.value : item)))}
          />
          <button type="button" disabled={off || index === 0} onClick={() => onChange(swap(values, index, index - 1))} aria-label="上移">
            ↑
          </button>
          <button type="button" disabled={off || index === values.length - 1} onClick={() => onChange(swap(values, index, index + 1))} aria-label="下移">
            ↓
          </button>
          <button type="button" disabled={off} onClick={() => onChange(values.filter((_, itemIndex) => itemIndex !== index))}>
            删除
          </button>
        </div>
      ))}
      <button type="button" disabled={off || values.length >= maxItems} onClick={() => onChange([...values, ""])}>
        增加
      </button>
    </fieldset>
  );
}

export function swap<T>(items: T[], from: number, to: number): T[] {
  const next = [...items];
  [next[from], next[to]] = [next[to], next[from]];
  return next;
}

export function str(value: unknown): string {
  return value === undefined || value === null ? "" : String(value);
}

export function strList(value: unknown): string[] {
  return Array.isArray(value) ? value.map((item) => String(item)) : [];
}
