"use client";

import { useMemo, useState } from "react";
import type { TypedPayload } from "@/lib/api";
import { localeHref } from "@/lib/localeHref";

type CourseModule = { id: string; title: string; hours: number; summary: string };

export function TypedContent({
  typed,
  locale,
  youthGate = false,
}: {
  typed: TypedPayload;
  locale: string;
  youthGate?: boolean;
}) {
  if (typed.kind.endsWith("_list") || typed.kind === "faculty_list") {
    return <TypedDirectory typed={typed} locale={locale} />;
  }
  if (!typed.item) return null;
  if (typed.kind === "course") return <CourseDetail typed={typed} locale={locale} youthGate={youthGate} />;
  if (typed.kind === "program") return <ProgramDetail typed={typed} locale={locale} />;
  if (typed.kind === "product") return <ProductDetail typed={typed} locale={locale} />;
  if (typed.kind === "project_template") return <ProjectDetail typed={typed} locale={locale} />;
  return <FacultyDetail typed={typed} locale={locale} />;
}

function TypedDirectory({ typed, locale }: { typed: TypedPayload; locale: string }) {
  const [query, setQuery] = useState("");
  const [direction, setDirection] = useState("");
  const [hours, setHours] = useState("");
  const items = typed.items || [];
  const directions = Array.from(new Set(items.map((item) => item.category).filter(Boolean))) as string[];
  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return items.filter((item) => {
      if (direction && item.category !== direction) return false;
      if (hours === "short" && !(item.hours && item.hours <= 8)) return false;
      if (hours === "long" && !(item.hours && item.hours > 8)) return false;
      if (!needle) return true;
      return `${item.title} ${item.summary} ${item.audience || ""}`.toLowerCase().includes(needle);
    });
  }, [items, query, direction, hours]);
  const faculty = typed.kind === "faculty_list";
  const humans = filtered.filter((item) => !item.aiLabeled);
  const ais = filtered.filter((item) => item.aiLabeled);
  return (
    <section className="site-section typed-directory">
      <div className="site-wrap">
        <p className="typed-kicker">{faculty ? "师资安排" : "已发布内容"}</p>
        <h1>
          {faculty
            ? "师资与导师角色"
            : typed.kind === "program_list"
              ? "培养方案"
              : typed.kind === "product_list"
                ? "产品目录"
                : typed.kind === "project_list"
                  ? "项目模板"
                  : "课程目录"}
        </h1>
        {faculty ? <p className="typed-pending">师资安排待确认。当前仅展示角色职责，不展示未经授权的姓名、头像或资历。</p> : null}
        <form className="typed-filters" onSubmit={(event) => event.preventDefault()}>
          <label>
            搜索
            <input value={query} onChange={(event) => setQuery(event.target.value)} maxLength={80} />
          </label>
          {directions.length ? (
            <label>
              分类
              <select value={direction} onChange={(event) => setDirection(event.target.value)}>
                <option value="">全部</option>
                {directions.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          {typed.kind === "course_list" ? (
            <label>
              学时
              <select value={hours} onChange={(event) => setHours(event.target.value)}>
                <option value="">全部</option>
                <option value="short">8 学时及以内</option>
                <option value="long">8 学时以上</option>
              </select>
            </label>
          ) : null}
        </form>
        {filtered.length === 0 ? (
          <p role="status">没有符合筛选的条目</p>
        ) : faculty ? (
          <>
            <h2>教学角色与真人档案</h2>
            {humans.length ? (
              <ul className="typed-grid">
                {humans.map((item) => (
                  <li key={item.entityId}>
                    <a className="typed-card" href={localeHref(item.href, locale)}>
                      <p className="typed-meta">教学角色</p>
                      <h2>{item.title}</h2>
                      <p>{item.summary}</p>
                    </a>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="typed-pending">师资安排待确认。当前没有可公开的真人档案。</p>
            )}
            <h2>AI 导师</h2>
            {ais.length ? (
              <ul className="typed-grid">
                {ais.map((item) => (
                  <li key={item.entityId}>
                    <a className="typed-card" href={localeHref(item.href, locale)}>
                      <p className="typed-meta">AI 导师</p>
                      <h2>{item.title}</h2>
                      <p>{item.summary}</p>
                    </a>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">当前没有已发布的 AI 导师条目。</p>
            )}
          </>
        ) : (
          <ul className="typed-grid">
            {filtered.map((item) => (
              <li key={item.entityId}>
                <a className="typed-card" href={localeHref(item.href, locale)}>
                  <p className="typed-meta">
                    {item.aiLabeled ? "AI 导师 · " : ""}
                    {item.hours ? `${item.hours} 学时 · ` : ""}
                    {item.availability === "available" ? "可咨询开班" : "规划中"}
                  </p>
                  <h2>{item.title}</h2>
                  <p>{item.summary}</p>
                </a>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

function CourseDetail({ typed, locale, youthGate }: { typed: TypedPayload; locale: string; youthGate: boolean }) {
  const item = typed.item!;
  const payload = item.payload;
  const modules = (payload.modules as CourseModule[]) || [];
  const [expandAll, setExpandAll] = useState(false);
  return (
    <article className="typed-detail">
      <section className="site-section">
        <div className="site-wrap typed-detail-grid">
          <div>
            <p className="typed-kicker">{String(payload.id || item.slug)} · {item.hours} 学时</p>
            <h1>{item.title}</h1>
            <p>{String(payload.description || item.summary)}</p>
            <dl className="typed-facts">
              <div><dt>适用对象</dt><dd>{String(payload.audience || "")}</dd></div>
              <div><dt>先修</dt><dd>{String(payload.prerequisites || "")}</dd></div>
              <div><dt>教学方式</dt><dd>{String(payload.teachingMode || "")}</dd></div>
              <div><dt>学习成果</dt><dd>{String(payload.outcome || "")}</dd></div>
              <div><dt>验收</dt><dd>{String(payload.acceptance || "")}</dd></div>
              <div><dt>评价</dt><dd>{String(payload.evaluation || "")}</dd></div>
            </dl>
            <div className="typed-outline-head">
              <h2>课程大纲</h2>
              <button type="button" className="site-btn" onClick={() => setExpandAll((value) => !value)}>
                {expandAll ? "全部折叠" : "全部展开"}
              </button>
            </div>
            <div className="typed-modules">
              {modules.map((module) => (
                <details key={module.id} open={expandAll}>
                  <summary>
                    {module.title} · {module.hours} 学时
                  </summary>
                  <p>{module.summary}</p>
                </details>
              ))}
            </div>
            <h2>AI 导师角色</h2>
            <p>{String(payload.aiTutorRole || "")}</p>
            <p className="typed-pending">师资安排待确认。未映射真实课程源时不开放报名。</p>
          </div>
          <aside className="typed-aside">
            <h2>学习安排</h2>
            <p>{item.consultOnly ? "当前仅接受咨询，不展示虚构班期、费用或名额。" : "开班信息以授权课程源为准。"}</p>
            {youthGate ? <p>未成年人咨询需监护人知情同意。</p> : null}
            <a className="site-btn typed-cta" href={localeHref("/contact", locale)}>
              咨询课程
            </a>
          </aside>
        </div>
      </section>
    </article>
  );
}

function ProgramDetail({ typed, locale }: { typed: TypedPayload; locale: string }) {
  const item = typed.item!;
  const payload = item.payload;
  return (
    <article className="typed-detail">
      <section className="site-section">
        <div className="site-wrap typed-detail-grid">
          <div>
            <p className="typed-kicker">{String(payload.id || item.slug)} · {item.hours} 学时</p>
            <h1>{item.title}</h1>
            <p>{String(payload.outcome || item.summary)}</p>
            {payload.courseSelection === "elective" ? <p className="typed-pending">本方案为可选专题集合，不必全部修读。</p> : null}
            <dl className="typed-facts">
              <div><dt>适用对象</dt><dd>{String(payload.audience || "")}</dd></div>
              <div><dt>先修</dt><dd>{String(payload.prerequisites || "")}</dd></div>
            </dl>
            <h2>课程组成</h2>
            <ol className="typed-timeline">
              {(item.courses || []).map((course) => (
                <li key={course.id}>
                  {course.slug ? <a href={localeHref(`/courses/${course.slug}`, locale)}>{course.title}</a> : <span>{course.title}</span>}
                  {course.hours ? <span> · {course.hours} 学时</span> : null}
                  {course.unpublished ? <span> · 课程详情待发布</span> : null}
                </li>
              ))}
            </ol>
            <p className="typed-pending">师资安排待确认。</p>
          </div>
          <aside className="typed-aside">
            <a className="site-btn typed-cta" href={localeHref("/contact", locale)}>
              咨询培养方案
            </a>
          </aside>
        </div>
      </section>
    </article>
  );
}

function ProductDetail({ typed, locale }: { typed: TypedPayload; locale: string }) {
  const item = typed.item!;
  const payload = item.payload;
  const features = (payload.features as { text: string; claimState: string }[]) || [];
  const faq = (payload.faq as { q: string; a: string }[]) || [];
  return (
    <article className="typed-detail">
      <section className="site-section">
        <div className="site-wrap typed-detail-grid">
          <div>
            <p className="typed-kicker">{String(payload.tagline || "产品能力")}</p>
            <h1>{item.title}</h1>
            <p>{String(payload.summary || item.summary)}</p>
            <h2>要解决的问题</h2>
            <p>{String(payload.problem || "")}</p>
            <h2>适用场景</h2>
            <p>{String(payload.scenario || "")}</p>
            <h2>核心能力</h2>
            <ul>
              {features.map((feature) => (
                <li key={feature.text}>
                  {feature.text} · {feature.claimState === "verified" ? "已核验" : "规划中，待证据"}
                </li>
              ))}
            </ul>
            <h2>使用流程</h2>
            <ol className="typed-timeline">
              {((payload.workflow as string[]) || []).map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ol>
            {faq.length ? (
              <div className="site-faq">
                {faq.map((entry) => (
                  <details key={entry.q}>
                    <summary>{entry.q}</summary>
                    <p>{entry.a}</p>
                  </details>
                ))}
              </div>
            ) : null}
          </div>
          <aside className="typed-aside">
            <p>产品入口以 registry 与权益审核为准。未核验能力只提供咨询。</p>
            <a className="site-btn typed-cta" href={localeHref("/contact", locale)}>
              咨询应用方案
            </a>
          </aside>
        </div>
      </section>
    </article>
  );
}

function ProjectDetail({ typed, locale }: { typed: TypedPayload; locale: string }) {
  const item = typed.item!;
  const payload = item.payload;
  return (
    <article className="typed-detail">
      <section className="site-section">
        <div className="site-wrap">
          <p className="typed-kicker">项目模板 · 非学员成果</p>
          <h1>{item.title}</h1>
          <p>{String(payload.brief || item.summary)}</p>
          <p>关联课程：{Array.isArray(payload.courseRefs) ? payload.courseRefs.join("、") : "待发布"}</p>
          <p className="typed-pending">样例仅供教学说明，不会作为公开作品。</p>
          <a className="site-btn typed-cta" href={localeHref("/contact", locale)}>
            咨询项目安排
          </a>
        </div>
      </section>
    </article>
  );
}

function FacultyDetail({ typed, locale }: { typed: TypedPayload; locale: string }) {
  const item = typed.item!;
  const payload = item.payload;
  const isProfile = item.type === "faculty_profile";
  return (
    <article className="typed-detail">
      <section className="site-section">
        <div className="site-wrap">
          <p className="typed-kicker">{item.aiLabeled || payload.aiLabeled ? "AI 导师" : "教学角色"}</p>
          <h1>{isProfile ? String(payload.publicDisplayName || item.title) : item.title}</h1>
          {item.aiLabeled || payload.aiLabeled ? <p>该角色为 AI 导师，不假扮人类，不作正式终评，可转人工。</p> : null}
          <p>{String(payload.expertise || payload.approvedBio || item.summary)}</p>
          {!isProfile ? <p className="typed-pending">师资安排待确认。公开姓名与头像需完成授权、核验和有效期审核。</p> : null}
          {payload.verificationRequired ? <p>核验要求：{String(payload.verificationRequired)}</p> : null}
          <a className="site-btn typed-cta" href={localeHref("/contact", locale)}>
            咨询师资安排
          </a>
        </div>
      </section>
    </article>
  );
}
