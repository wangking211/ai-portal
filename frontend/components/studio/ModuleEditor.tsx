"use client";

import { randomModuleId } from "@/lib/studio";
import { SourceBadge, swap, TextList } from "./fields";

export type CourseModule = { id: string; title: string; hours: number; summary: string; objectives?: string[]; practice?: string };

export function totalHours(modules: CourseModule[]): number {
  return Math.round(modules.reduce((sum, item) => sum + (Number(item.hours) || 0), 0) * 100) / 100;
}

/** Course outline. Module IDs are random and never reused, so delete-then-add cannot collide. */
export function ModuleEditor({ modules, onChange, locked = false, disabled = false }: { modules: CourseModule[]; onChange: (modules: CourseModule[]) => void; locked?: boolean; disabled?: boolean }) {
  const off = disabled || locked;
  const update = (index: number, patch: Partial<CourseModule>) => onChange(modules.map((item, itemIndex) => (itemIndex === index ? { ...item, ...patch } : item)));
  return (
    <section aria-label="课程大纲">
      <h4>
        课程大纲 · {modules.length} 章 · 合计 {totalHours(modules)} 学时
        <SourceBadge locked={locked} />
      </h4>
      {modules.map((module, index) => (
        <fieldset key={module.id} className="studio-fieldset studio-module">
          <legend>
            第 {index + 1} 章 <code>{module.id}</code>
          </legend>
          <label className="studio-field">
            <span>章节标题 *</span>
            <input value={module.title} maxLength={160} disabled={off} onChange={(event) => update(index, { title: event.target.value })} />
          </label>
          <label className="studio-field">
            <span>学时 *</span>
            <input type="number" min={0} max={400} step={0.5} value={module.hours} disabled={off} onChange={(event) => update(index, { hours: Number(event.target.value) })} />
          </label>
          <label className="studio-field">
            <span>章节说明 *</span>
            <textarea rows={2} maxLength={400} value={module.summary} disabled={off} onChange={(event) => update(index, { summary: event.target.value })} />
          </label>
          <TextList label="章节目标" values={module.objectives || []} maxItems={8} disabled={off} onChange={(objectives) => update(index, { objectives })} />
          <label className="studio-field">
            <span>实践任务</span>
            <textarea rows={2} maxLength={400} value={module.practice || ""} disabled={off} onChange={(event) => update(index, { practice: event.target.value })} />
          </label>
          <div className="studio-row">
            <button type="button" disabled={off || index === 0} onClick={() => onChange(swap(modules, index, index - 1))}>
              上移
            </button>
            <button type="button" disabled={off || index === modules.length - 1} onClick={() => onChange(swap(modules, index, index + 1))}>
              下移
            </button>
            <button type="button" disabled={off || modules.length <= 1} onClick={() => onChange(modules.filter((_, itemIndex) => itemIndex !== index))}>
              删除章节
            </button>
          </div>
        </fieldset>
      ))}
      <button
        type="button"
        disabled={off || modules.length >= 60}
        onClick={() => onChange([...modules, { id: randomModuleId(new Set(modules.map((item) => item.id))), title: "新章节", hours: 1, summary: "待补充章节说明" }])}
      >
        增加章节
      </button>
    </section>
  );
}

export function moduleErrors(modules: CourseModule[]): string[] {
  const errors: string[] = [];
  const seen = new Set<string>();
  if (!modules.length) errors.push("至少需要一个章节");
  modules.forEach((module, index) => {
    if (seen.has(module.id)) errors.push(`第 ${index + 1} 章 ID 重复`);
    seen.add(module.id);
    if (!module.title.trim()) errors.push(`第 ${index + 1} 章缺少标题`);
    if (!module.summary.trim()) errors.push(`第 ${index + 1} 章缺少说明`);
    if (!(Number(module.hours) >= 0 && Number(module.hours) <= 400)) errors.push(`第 ${index + 1} 章学时无效`);
  });
  return errors;
}
