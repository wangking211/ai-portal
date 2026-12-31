"use client";

import { createContext, useContext, useEffect, useMemo, useState } from "react";
import type { TypedPayload } from "@/lib/api";
import { localeHref } from "@/lib/localeHref";

type CourseModule = { id: string; title: string; hours: number; summary: string; objectives?: string[]; practice?: string };
type ProgramStage = { id: string; title: string; goal?: string; courseRefs?: string[]; required?: boolean };

const PreviewModeContext = createContext(false);

/** Outbound link that becomes an inert, non-focusable label inside a draft preview. */
function OutLink({ href, locale, className, children }: { href: string; locale: string; className?: string; children: React.ReactNode }) {
  const previewMode = useContext(PreviewModeContext);
  if (previewMode) {
    return (
      <span className={className} aria-disabled="true" data-preview-inert="true">
        {children}
      </span>
    );
  }
  return (
    <a className={className} href={localeHref(href, locale)}>
      {children}
    </a>
  );
}

function textList(value: unknown): string[] {
  return Array.isArray(value) ? value.map((item) => String(item)).filter(Boolean) : [];
}

export function TypedContent({
  typed,
  locale,
  youthGate = false,
  previewMode = false,
}: {
  typed: TypedPayload;
  locale: string;
  youthGate?: boolean;
  previewMode?: boolean;
}) {
  return (
    <PreviewModeContext.Provider value={previewMode}>
      <TypedBody typed={typed} locale={locale} youthGate={youthGate} />
    </PreviewModeContext.Provider>
  );
}

function TypedBody({ typed, locale, youthGate }: { typed: TypedPayload; locale: string; youthGate: boolean }) {
  if (typed.kind.endsWith("_list") || typed.kind === "faculty_list") {
    return <TypedDirectory typed={typed} locale={locale} />;
  }
  if (!typed.item) return null;
  if (typed.kind === "course") return <CourseDetail typed={typed} locale={locale} youthGate={youthGate} />;
  if (typed.kind === "program") return <ProgramDetail typed={typed} locale={locale} />;
  if (typed.kind === "product") return <ProductDetail typed={typed} locale={locale} />;
  if (typed.kind === "project_template") return <ProjectDetail typed={typed} locale={locale} />;
  if (typed.kind === "faq") return <FaqDetail typed={typed} locale={locale} />;
  if (typed.kind === "article") return <ArticleDetail typed={typed} locale={locale} />;
  if (typed.kind === "service_offer") return <ServiceOfferDetail typed={typed} locale={locale} />;
  if (typed.kind === "case_study") return <CaseStudyDetail typed={typed} locale={locale} />;
  if (typed.kind === "insight") return <InsightDetail typed={typed} locale={locale} />;
  return <FacultyDetail typed={typed} locale={locale} />;
}

const CATALOG_FILTER_PREFIX = "ai-portal:catalog:";

function TypedDirectory({ typed, locale }: { typed: TypedPayload; locale: string }) {
  const [query, setQuery] = useState("");
  const [direction, setDirection] = useState("");
  const [hours, setHours] = useState("");
  const [restored, setRestored] = useState(false);
  const [visibleLimit, setVisibleLimit] = useState(9);
  const items = typed.items || [];

  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      const raw = window.sessionStorage.getItem(`${CATALOG_FILTER_PREFIX}typed:${typed.kind}:${window.location.pathname}`);
      if (raw) {
        const saved = JSON.parse(raw) as { query?: string; direction?: string; hours?: string };
        if (typeof saved.query === "string") setQuery(saved.query.slice(0, 80));
        if (typeof saved.direction === "string") setDirection(saved.direction.slice(0, 80));
        if (saved.hours === "short" || saved.hours === "long") setHours(saved.hours);
      }
    } catch {
      // sessionStorage may be unavailable; filtering still works without persistence.
    }
    setRestored(true);
  }, [typed.kind]);

  useEffect(() => {
    if (!restored || typeof window === "undefined") return;
    try {
      window.sessionStorage.setItem(
        `${CATALOG_FILTER_PREFIX}typed:${typed.kind}:${window.location.pathname}`,
        JSON.stringify({ query: query.slice(0, 80), direction: direction.slice(0, 80), hours }),
      );
    } catch {
      // ignore storage failures
    }
  }, [query, direction, hours, restored, typed.kind]);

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
  useEffect(() => {
    setVisibleLimit(9);
  }, [query, direction, hours]);
  const faculty = typed.kind === "faculty_list";
  const humans = filtered.filter((item) => !item.aiLabeled);
  const ais = filtered.filter((item) => item.aiLabeled);
  const shown = typed.kind === "insight_list" ? filtered.slice(0, visibleLimit) : filtered;
  const filtersActive = Boolean(query.trim() || direction || hours);
  const clearFilters = () => {
    setQuery("");
    setDirection("");
    setHours("");
  };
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
                  : typed.kind === "service_offer_list"
                    ? "服务套餐"
                    : typed.kind === "case_study_list"
                      ? "客户案例"
                      : typed.kind === "insight_list"
                        ? "新闻与洞察"
                        : "课程目录"}
        </h1>
        {faculty ? <p className="typed-pending">师资安排待确认。当前仅展示角色职责，不展示未经授权的姓名、头像或资历。</p> : null}
        <form className="typed-filters" onSubmit={(event) => event.preventDefault()} role="search" aria-label="目录筛选">
          <label>
            搜索
            <input
              type="search"
              name="catalog-query"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              maxLength={80}
              placeholder="搜索课程、项目或角色"
            />
          </label>
          {directions.length ? (
            <label>
              分类
              <select name="catalog-category" value={direction} onChange={(event) => setDirection(event.target.value)}>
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
              <select name="catalog-hours" value={hours} onChange={(event) => setHours(event.target.value)}>
                <option value="">全部</option>
                <option value="short">8 学时及以内</option>
                <option value="long">8 学时以上</option>
              </select>
            </label>
          ) : null}
          {filtersActive ? (
            <button type="button" className="site-btn site-btn-secondary typed-filter-clear" onClick={clearFilters}>
              清除筛选
            </button>
          ) : null}
        </form>
        <p className="typed-result-count" role="status" aria-live="polite">
          显示 {filtered.length} / {items.length} 条
        </p>
        {filtered.length === 0 ? (
          <div className="typed-empty" role="status">
            <p>没有符合筛选的条目</p>
            {filtersActive ? (
              <button type="button" className="site-btn site-btn-secondary" onClick={clearFilters}>
                查看全部条目
              </button>
            ) : null}
          </div>
        ) : faculty ? (
          <>
            <h2>教学角色与真人档案</h2>
            {humans.length ? (
              <ul className="typed-grid">
                {humans.map((item) => (
                  <li key={item.entityId}>
                    <OutLink className="typed-card" href={item.href} locale={locale}>
                      <p className="typed-meta">教学角色</p>
                      <h2>{item.title}</h2>
                      <p>{item.summary}</p>
                    </OutLink>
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
                    <OutLink className="typed-card" href={item.href} locale={locale}>
                      <p className="typed-meta">AI 导师</p>
                      <h2>{item.title}</h2>
                      <p>{item.summary}</p>
                    </OutLink>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">当前没有已发布的 AI 导师条目。</p>
            )}
          </>
        ) : (
          <>
            <ul className="typed-grid">
              {shown.map((item) => (
                <li key={item.entityId}>
                  <OutLink className="typed-card" href={item.href} locale={locale}>
                    <p className="typed-meta">
                      {item.aiLabeled ? "AI 导师 · " : ""}
                      {item.hours ? `${item.hours} 学时 · ` : ""}
                      {typed.kind === "insight_list"
                        ? item.category || "新闻与洞察"
                        : typed.kind === "case_study_list"
                          ? item.category || "客户案例"
                          : typed.kind === "service_offer_list"
                            ? item.availability === "available"
                              ? "可咨询"
                              : "待审核 / 规划中"
                            : item.availability === "available"
                              ? "可咨询开班"
                              : "规划中"}
                    </p>
                    <h2>{item.title}</h2>
                    <p>{item.summary}</p>
                  </OutLink>
                </li>
              ))}
            </ul>
            {typed.kind === "insight_list" && filtered.length > shown.length ? (
              <div className="typed-pagination">
                <button
                  type="button"
                  className="site-btn site-btn-secondary"
                  onClick={() => setVisibleLimit((value) => value + 9)}
                >
                  加载更多（剩余 {filtered.length - shown.length} 条）
                </button>
              </div>
            ) : null}
          </>
        )}
      </div>
    </section>
  );
}

function Facts({ rows }: { rows: [string, unknown][] }) {
  const shown = rows.filter(([, value]) => value !== undefined && value !== null && String(value).trim() !== "");
  if (!shown.length) return null;
  return (
    <dl className="typed-facts">
      {shown.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{String(value)}</dd>
        </div>
      ))}
    </dl>
  );
}

function CourseDetail({ typed, locale, youthGate }: { typed: TypedPayload; locale: string; youthGate: boolean }) {
  const item = typed.item!;
  const payload = item.payload;
  const modules = (payload.modules as CourseModule[]) || [];
  const objectives = textList(payload.objectives);
  const plannedHours = modules.reduce((sum, module) => sum + (Number(module.hours) || 0), 0);
  const [expandAll, setExpandAll] = useState(false);
  return (
    <article className="typed-detail">
      <section className="site-section">
        <div className="site-wrap typed-detail-grid">
          <div>
            <p className="typed-kicker">
              {String(payload.id || item.slug)} · {String(item.hours ?? payload.hours ?? "")} 学时
              {payload.level ? ` · ${String(payload.level)}` : ""}
            </p>
            <h1>{item.title}</h1>
            <p>{String(payload.description || item.summary)}</p>
            <Facts
              rows={[
                ["适用对象", payload.audience],
                ["先修", payload.prerequisites],
                ["阶段", payload.stage],
                ["教学方式", payload.teachingMode],
                ["学习成果", payload.outcome],
                ["验收", payload.acceptance],
                ["评价", payload.evaluation],
              ]}
            />
            {objectives.length ? (
              <>
                <h2>学习目标</h2>
                <ul>
                  {objectives.map((entry) => (
                    <li key={entry}>{entry}</li>
                  ))}
                </ul>
              </>
            ) : null}
            <div className="typed-outline-head">
              <h2>课程大纲</h2>
              <button type="button" className="site-btn" onClick={() => setExpandAll((value) => !value)}>
                {expandAll ? "全部折叠" : "全部展开"}
              </button>
            </div>
            <p className="typed-outline-meta">
              共 {modules.length} 个模块 · 计划 {plannedHours} 学时（未映射真实课程源时不开放报名）
            </p>
            <div className="typed-modules">
              {modules.map((module) => (
                <details key={module.id} open={expandAll}>
                  <summary>
                    {module.title} · {module.hours} 学时
                  </summary>
                  <p>{module.summary}</p>
                  {module.objectives?.length ? (
                    <ul>
                      {module.objectives.map((entry) => (
                        <li key={entry}>{entry}</li>
                      ))}
                    </ul>
                  ) : null}
                  {module.practice ? <p>实践：{module.practice}</p> : null}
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
            <OutLink className="site-btn typed-cta" href="/contact" locale={locale}>
              咨询课程
            </OutLink>
          </aside>
        </div>
      </section>
    </article>
  );
}

function ProgramDetail({ typed, locale }: { typed: TypedPayload; locale: string }) {
  const item = typed.item!;
  const payload = item.payload;
  const stages = (payload.stages as ProgramStage[]) || [];
  const courses = item.courses || [];
  const courseById = new Map(courses.map((course) => [course.id, course]));
  return (
    <article className="typed-detail">
      <section className="site-section">
        <div className="site-wrap typed-detail-grid">
          <div>
            <p className="typed-kicker">{String(payload.id || item.slug)} · {String(item.hours ?? payload.hours ?? "")} 学时</p>
            <h1>{item.title}</h1>
            <p>{String(payload.outcome || item.summary)}</p>
            {payload.courseSelection === "elective" ? <p className="typed-pending">本方案为可选专题集合，不必全部修读。</p> : null}
            <Facts
              rows={[
                ["适用对象", payload.audience],
                ["先修", payload.prerequisites],
              ]}
            />
            {stages.length ? (
              <>
                <h2>培养阶段</h2>
                <ol className="typed-timeline">
                  {stages.map((stage) => (
                    <li key={stage.id}>
                      <strong>{stage.title}</strong>
                      {stage.required === false ? <span> · 选修</span> : <span> · 必修</span>}
                      {stage.goal ? <p>{stage.goal}</p> : null}
                      {stage.courseRefs?.length ? (
                        <p>
                          {stage.courseRefs
                            .map((ref) => {
                              const course = courseById.get(ref);
                              return course && !course.unpublished && course.slug ? course.title : "待发布课程";
                            })
                            .join("、")}
                        </p>
                      ) : null}
                    </li>
                  ))}
                </ol>
              </>
            ) : null}
            <h2>课程组成</h2>
            <ol className="typed-timeline">
              {courses.map((course) => (
                <li key={course.id}>
                  {course.unpublished || !course.slug ? (
                    <span>待发布课程</span>
                  ) : (
                    <OutLink href={`/courses/${course.slug}`} locale={locale}>
                      {course.title}
                    </OutLink>
                  )}
                  {!course.unpublished && course.hours ? <span> · {course.hours} 学时</span> : null}
                  {course.unpublished || !course.slug ? <span> · 课程详情待发布</span> : null}
                </li>
              ))}
            </ol>
            <p className="typed-pending">师资安排待确认。</p>
          </div>
          <aside className="typed-aside">
            <OutLink className="site-btn typed-cta" href="/contact" locale={locale}>
              咨询培养方案
            </OutLink>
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
            {payload.problem ? (
              <>
                <h2>要解决的问题</h2>
                <p>{String(payload.problem)}</p>
              </>
            ) : null}
            {payload.scenario ? (
              <>
                <h2>适用场景</h2>
                <p>{String(payload.scenario)}</p>
              </>
            ) : null}
            <h2>核心能力</h2>
            <ul>
              {features.map((feature) => (
                <li key={feature.text}>
                  {feature.text} · {feature.claimState === "verified" ? "已核验" : "规划中，待证据"}
                </li>
              ))}
            </ul>
            {textList(payload.workflow).length ? (
              <>
                <h2>使用流程</h2>
                <ol className="typed-timeline">
                  {textList(payload.workflow).map((step) => (
                    <li key={step}>{step}</li>
                  ))}
                </ol>
              </>
            ) : null}
            {payload.deliverables ? (
              <>
                <h2>交付物</h2>
                <p>{String(payload.deliverables)}</p>
              </>
            ) : null}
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
            <OutLink className="site-btn typed-cta" href="/contact" locale={locale}>
              咨询应用方案
            </OutLink>
          </aside>
        </div>
      </section>
    </article>
  );
}

function ProjectDetail({ typed, locale }: { typed: TypedPayload; locale: string }) {
  const item = typed.item!;
  const payload = item.payload;
  const steps = textList(payload.taskSteps);
  const rubric = (payload.rubric as { criterion: string; description: string }[]) || [];
  return (
    <article className="typed-detail">
      <section className="site-section">
        <div className="site-wrap">
          <p className="typed-kicker">项目模板 · 非学员成果</p>
          <h1>{item.title}</h1>
          <p>{String(payload.brief || item.summary)}</p>
          {payload.audience ? <p>适用对象：{String(payload.audience)}</p> : null}
          {steps.length ? (
            <>
              <h2>任务步骤</h2>
              <ol className="typed-timeline">
                {steps.map((step) => (
                  <li key={step}>{step}</li>
                ))}
              </ol>
            </>
          ) : null}
          <Facts
            rows={[
              ["交付成果", payload.deliverables],
              ["证据要求", payload.evidenceRequirements],
            ]}
          />
          {rubric.length ? (
            <>
              <h2>评价标准</h2>
              <ul>
                {rubric.map((entry) => (
                  <li key={entry.criterion}>
                    <strong>{entry.criterion}</strong>：{entry.description}
                  </li>
                ))}
              </ul>
            </>
          ) : null}
          <p>关联课程：{textList(payload.courseRefs).length ? textList(payload.courseRefs).join("、") : "待发布"}</p>
          <p className="typed-pending">样例仅供教学说明，不会作为公开作品。</p>
          <OutLink className="site-btn typed-cta" href="/contact" locale={locale}>
            咨询项目安排
          </OutLink>
        </div>
      </section>
    </article>
  );
}

function FaqDetail({ typed, locale }: { typed: TypedPayload; locale: string }) {
  const item = typed.item!;
  const payload = item.payload;
  const refs = Array.isArray(payload.sourceRefs) ? (payload.sourceRefs as { sourceId?: string; revision?: string; publicUrl?: string }[]) : [];
  return (
    <article className="typed-detail">
      <section className="site-section">
        <div className="site-wrap">
          <p className="typed-kicker">常见问题</p>
          <h1>{String(payload.question || item.title)}</h1>
          <p>{String(payload.approvedAnswer || item.summary)}</p>
          <p className="muted">有效期至：{String(payload.expiry || "")} · 状态：{String(payload.reviewStatus || "")}</p>
          {refs.length ? (
            <ul>
              {refs.map((ref, index) => (
                <li key={`${ref.sourceId}-${index}`}>
                  来源：{String(ref.sourceId || "")} · 版本 {String(ref.revision || "")} ·{" "}
                  {ref.publicUrl ? (
                    <a href={ref.publicUrl} rel="noreferrer noopener" target="_blank">
                      查看来源
                    </a>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : null}
          <p className="typed-pending">内容仅供参考，不构成费用、班期、录取或就业承诺。</p>
          <OutLink className="site-btn typed-cta" href="/contact" locale={locale}>
            仍有疑问，提交咨询
          </OutLink>
        </div>
      </section>
    </article>
  );
}

function ArticleDetail({ typed, locale }: { typed: TypedPayload; locale: string }) {
  const item = typed.item!;
  const payload = item.payload;
  const blocks = Array.isArray(payload.blocks) ? (payload.blocks as { id?: string; kind?: string; data?: Record<string, unknown> }[]) : [];
  return (
    <article className="typed-detail article-detail">
      {blocks.map((block) => {
        const data = block.data || {};
        if (block.kind === "hero") {
          return (
            <section key={block.id} className="site-section">
              <div className="site-wrap">
                <h1>{String(data.headline || item.title)}</h1>
                <p>{String(data.summary || item.summary)}</p>
              </div>
            </section>
          );
        }
        if (block.kind === "rich_text") {
          const paragraphs = Array.isArray(data.paragraphs) ? data.paragraphs.map((value) => String(value)) : [];
          return (
            <section key={block.id} className="site-section">
              <div className="site-wrap">
                {paragraphs.map((paragraph, index) => (
                  <p key={index}>{paragraph}</p>
                ))}
              </div>
            </section>
          );
        }
        if (block.kind === "content_ref") {
          const resolved = (data.resolved || null) as { entityId?: string; title?: string; href?: string } | null;
          if (!resolved) return null;
          return (
            <section key={block.id} className="site-section">
              <div className="site-wrap">
                <p className="typed-kicker">相关内容</p>
                <OutLink className="site-btn" href={String(resolved.href || "/contact")} locale={locale}>
                  {String(resolved.title || resolved.entityId || "查看内容")}
                </OutLink>
              </div>
            </section>
          );
        }
        if (block.kind === "live_query") {
          const items = Array.isArray(data.items)
            ? (data.items as { entityId?: string; title?: string; summary?: string; href?: string }[])
            : [];
          if (!items.length) return null;
          return (
            <section key={block.id} className="site-section">
              <div className="site-wrap">
                <p className="typed-kicker">最新内容</p>
                <ul>
                  {items.map((entry, index) => (
                    <li key={`${entry.entityId || index}`}>
                      <OutLink className="site-btn" href={String(entry.href || "/contact")} locale={locale}>
                        {String(entry.title || entry.entityId || "查看内容")}
                      </OutLink>
                      {entry.summary ? <p>{String(entry.summary)}</p> : null}
                    </li>
                  ))}
                </ul>
              </div>
            </section>
          );
        }
        if (block.kind === "cta") {
          return (
            <section key={block.id} className="site-section">
              <div className="site-wrap">
                <OutLink className="site-btn typed-cta" href={String(data.href || "/contact")} locale={locale}>
                  {String(data.label || "咨询")}
                </OutLink>
              </div>
            </section>
          );
        }
        return null;
      })}
    </article>
  );
}

type ServiceOfferPath = { stage?: string; title: string; summary: string };
type ServiceOfferModule = { title: string; summary: string };
type ServiceOfferComponent = { product: string; componentType: string; title: string; summary: string };

type InsightSection = { heading?: string; paragraphs?: string[] };

function InsightDetail({ typed, locale }: { typed: TypedPayload; locale: string }) {
  const item = typed.item!;
  const payload = item.payload;
  const sections = Array.isArray(payload.body) ? (payload.body as InsightSection[]) : [];
  const tags = textList(payload.tags);
  const publishedAt = typeof payload.publishedAt === "string" ? payload.publishedAt : "";
  const updatedAt = typeof payload.updatedAt === "string" ? payload.updatedAt : "";
  return (
    <article className="typed-detail insight-detail">
      <section className="site-section">
        <div className="site-wrap typed-detail-grid">
          <div>
            <p className="typed-kicker">新闻与洞察{payload.category ? ` · ${String(payload.category)}` : ""}</p>
            <h1>{item.title}</h1>
            <p>{String(payload.excerpt || item.summary)}</p>
            <Facts
              rows={[
                ["作者 / 团队", payload.author],
                ["发布日期", publishedAt],
                ["更新日期", updatedAt],
              ]}
            />
            {sections.map((section, index) => (
              <section key={`${section.heading || "section"}-${index}`}>
                {section.heading ? <h2>{section.heading}</h2> : null}
                {(section.paragraphs || []).map((paragraph, paragraphIndex) => (
                  <p key={paragraphIndex}>{paragraph}</p>
                ))}
              </section>
            ))}
            {tags.length ? <p className="typed-meta">标签：{tags.join(" · ")}</p> : null}
          </div>
          <aside className="typed-aside">
            <h2>交流与咨询</h2>
            <p>本文为知习行团队整理的方法或观点说明，不构成效果承诺；具体方案请结合业务场景沟通。</p>
            <OutLink className="site-btn" href="/contact" locale={locale}>
              联系我们
            </OutLink>
          </aside>
        </div>
      </section>
    </article>
  );
}

function CaseStudyDetail({ typed, locale }: { typed: TypedPayload; locale: string }) {
  const item = typed.item!;
  const payload = item.payload;
  const outcomes = textList(payload.outcomes);
  const productRefs = textList(payload.productRefs);
  const publishedAt = typeof payload.publishedAt === "string" ? payload.publishedAt : "";
  return (
    <article className="typed-detail case-study-detail">
      <section className="site-section">
        <div className="site-wrap typed-detail-grid">
          <div>
            <p className="typed-kicker">客户案例{payload.industry ? ` · ${String(payload.industry)}` : ""}</p>
            <h1>{item.title}</h1>
            <p>{String(payload.summary || item.summary)}</p>
            <Facts
              rows={[
                ["客户", payload.clientName],
                ["行业", payload.industry],
                ["公开日期", publishedAt],
              ]}
            />
            <h2>业务挑战</h2>
            <p>{String(payload.challenge || "")}</p>
            <h2>解决方案</h2>
            <p>{String(payload.solution || "")}</p>
            {outcomes.length ? (
              <>
                <h2>成果</h2>
                <ul>
                  {outcomes.map((entry) => (
                    <li key={entry}>{entry}</li>
                  ))}
                </ul>
              </>
            ) : null}
            {payload.quote ? (
              <>
                <h2>客户评价</h2>
                <blockquote className="typed-quote">
                  <p>{String(payload.quote)}</p>
                </blockquote>
              </>
            ) : null}
            {productRefs.length ? (
              <>
                <h2>关联产品</h2>
                <p className="typed-meta">{productRefs.join(" · ")}</p>
              </>
            ) : null}
          </div>
          <aside className="typed-aside">
            <h2>咨询类似方案</h2>
            <p>本案例仅展示经客户授权确认并审核发布的内容，不包含未经确认的客户信息或效果数据。</p>
            <OutLink className="site-btn" href="/contact" locale={locale}>
              预约沟通
            </OutLink>
          </aside>
        </div>
      </section>
    </article>
  );
}

function ServiceOfferDetail({ typed, locale }: { typed: TypedPayload; locale: string }) {
  const item = typed.item!;
  const payload = item.payload;
  const outcomes = textList(payload.outcomes);
  const deliverables = textList(payload.deliverables);
  const learningPath = Array.isArray(payload.learningPath) ? (payload.learningPath as ServiceOfferPath[]) : [];
  const modules = Array.isArray(payload.modules) ? (payload.modules as ServiceOfferModule[]) : [];
  const components = Array.isArray(payload.serviceComponents) ? (payload.serviceComponents as ServiceOfferComponent[]) : [];
  const consultHref =
    typeof payload.consultHref === "string" && payload.consultHref.startsWith("/") && !payload.consultHref.startsWith("//")
      ? payload.consultHref
      : "/contact";
  return (
    <article className="typed-detail service-offer-detail">
      <section className="site-section">
        <div className="site-wrap typed-detail-grid">
          <div>
            <p className="typed-kicker">
              服务套餐
              {payload.durationText ? ` · ${String(payload.durationText)}` : ""}
              {payload.format ? ` · ${String(payload.format)}` : ""}
            </p>
            <h1>{item.title}</h1>
            <p>{String(payload.summary || item.summary)}</p>
            <Facts
              rows={[
                ["适用对象", payload.audience],
                ["先修 / 基础", payload.prerequisites],
                ["交付方式", payload.format],
                ["开放方式", payload.purchaseMode === "consult_only" ? "仅展示与服务咨询（不含价格、订单或权益配置）" : "以官方渠道为准"],
              ]}
            />
            {components.length ? (
              <>
                <h2>服务组成</h2>
                <ul className="typed-grid">
                  {components.map((component) => (
                    <li className="typed-card" key={`${component.product}-${component.componentType}-${component.title}`}>
                      <p className="typed-meta">
                        {component.product} · {component.componentType}
                      </p>
                      <h3>{component.title}</h3>
                      <p>{component.summary}</p>
                    </li>
                  ))}
                </ul>
              </>
            ) : null}
            {outcomes.length ? (
              <>
                <h2>预期成果</h2>
                <ul>
                  {outcomes.map((entry) => (
                    <li key={entry}>{entry}</li>
                  ))}
                </ul>
              </>
            ) : null}
            {learningPath.length ? (
              <>
                <h2>学习路径</h2>
                <ol className="typed-timeline">
                  {learningPath.map((entry, index) => (
                    <li key={`${entry.title}-${index}`}>
                      <strong>{entry.stage ? `${entry.stage} · ` : ""}{entry.title}</strong>
                      <p>{entry.summary}</p>
                    </li>
                  ))}
                </ol>
              </>
            ) : null}
            {modules.length ? (
              <>
                <h2>内容大纲</h2>
                <div className="typed-modules">
                  {modules.map((module, index) => (
                    <details key={`${module.title}-${index}`}>
                      <summary>{module.title}</summary>
                      <p>{module.summary}</p>
                    </details>
                  ))}
                </div>
              </>
            ) : null}
            {deliverables.length ? (
              <>
                <h2>交付标准</h2>
                <ul>
                  {deliverables.map((entry) => (
                    <li key={entry}>{entry}</li>
                  ))}
                </ul>
              </>
            ) : null}
          </div>
          <aside className="typed-aside">
            <h2>咨询与开通</h2>
            <p>本页仅展示已审核发布的服务内容与交付说明，不展示或配置价格、订单、支付、退款与权益。正式价格、开班或服务安排以官方权威渠道为准。</p>
            <OutLink className="site-btn typed-cta" href={consultHref} locale={locale}>
              咨询服务安排
            </OutLink>
          </aside>
        </div>
      </section>
    </article>
  );
}

function FacultyDetail({ typed, locale }: { typed: TypedPayload; locale: string }) {
  const item = typed.item!;
  const payload = item.payload;
  const isProfile = item.type === "faculty_profile";
  const claims = textList(payload.verifiedCredentialClaims);
  return (
    <article className="typed-detail">
      <section className="site-section">
        <div className="site-wrap">
          <p className="typed-kicker">{item.aiLabeled || payload.aiLabeled ? "AI 导师" : "教学角色"}</p>
          <h1>{isProfile ? String(payload.publicDisplayName || item.title) : item.title}</h1>
          {item.aiLabeled || payload.aiLabeled ? <p>该角色为 AI 导师，不假扮人类，不作正式终评，可转人工。</p> : null}
          <p>{String(payload.expertise || payload.approvedBio || item.summary)}</p>
          {isProfile && claims.length ? (
            <ul>
              {claims.map((claim) => (
                <li key={claim}>{claim}</li>
              ))}
            </ul>
          ) : null}
          {!isProfile ? <p className="typed-pending">师资安排待确认。公开姓名与头像需完成授权、核验和有效期审核。</p> : null}
          {payload.verificationRequired ? <p>核验要求：{String(payload.verificationRequired)}</p> : null}
          <OutLink className="site-btn typed-cta" href="/contact" locale={locale}>
            咨询师资安排
          </OutLink>
        </div>
      </section>
    </article>
  );
}
