"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { describeFailure, randomModuleId, studio, type ContentDetail } from "@/lib/studio";
import { Field, SourceBadge, str, strList, TextList } from "./fields";
import { ModuleEditor, moduleErrors, totalHours, type CourseModule } from "./ModuleEditor";
import { RefPicker } from "./RefPicker";

type Draft = Record<string, unknown>;
type Tab = { id: string; label: string };

const TABS: Record<string, Tab[]> = {
  course: [
    { id: "basic", label: "基本信息" },
    { id: "outline", label: "课程大纲" },
    { id: "outcome", label: "学习成果" },
    { id: "related", label: "关联内容" },
    { id: "source", label: "来源与师资" },
  ],
  program: [
    { id: "basic", label: "概览" },
    { id: "courses", label: "阶段与课程" },
    { id: "related", label: "项目和师资" },
  ],
  product: [
    { id: "basic", label: "定位与场景" },
    { id: "features", label: "能力与流程" },
    { id: "faq", label: "FAQ" },
    { id: "source", label: "来源" },
  ],
  faculty_role: [{ id: "basic", label: "角色职责" }],
  faculty_profile: [
    { id: "source", label: "来源及授权" },
    { id: "basic", label: "公开资料" },
    { id: "related", label: "关联课程" },
  ],
  project_template: [
    { id: "basic", label: "项目介绍" },
    { id: "tasks", label: "任务及成果" },
    { id: "rubric", label: "评价" },
    { id: "related", label: "关联课程与方案" },
  ],
  faq: [
    { id: "basic", label: "问答" },
    { id: "source", label: "来源与有效期" },
  ],
  consult_rule: [
    { id: "basic", label: "规则基础" },
    { id: "refs", label: "候选与排除" },
  ],
  service_offer: [
    { id: "basic", label: "基本与服务对象" },
    { id: "delivery", label: "路径与交付" },
    { id: "components", label: "服务组成" },
    { id: "source", label: "来源与边界" },
  ],
  case_study: [
    { id: "basic", label: "案例基础" },
    { id: "story", label: "挑战与方案" },
    { id: "proof", label: "成果与授权" },
  ],
  insight: [
    { id: "basic", label: "文章基础" },
    { id: "body", label: "正文分节" },
    { id: "meta", label: "标签与发布" },
  ],
  article: [
    { id: "basic", label: "文章基础" },
    { id: "blocks", label: "内容组件" },
  ],
};

const REQUIRED: Record<string, string[]> = {
  course: ["title", "description", "audience", "prerequisites", "outcome", "acceptance", "evaluation", "aiTutorRole"],
  program: ["title", "audience", "prerequisites", "outcome"],
  product: ["name", "summary"],
  faculty_role: ["title", "expertise", "verificationRequired"],
  faculty_profile: ["approvedBio"],
  project_template: ["title", "brief"],
  faq: ["question", "approvedAnswer", "approvedAt", "expiry", "reviewStatus"],
  consult_rule: ["title", "version", "goal"],
  service_offer: ["title", "summary", "audience"],
  case_study: ["id", "slug", "title", "summary", "clientName", "industry", "challenge", "solution", "permissionsStatus"],
  insight: ["id", "slug", "title", "category", "excerpt"],
  article: ["title", "summary"],
};

type Stage = { id: string; title: string; goal?: string; courseRefs?: string[]; required?: boolean };
type Feature = { text: string; claimState?: string; proofRef?: string | null };

function cleanList(value: unknown): string[] {
  return strList(value)
    .map((item) => item.trim())
    .filter(Boolean);
}

/** Drop empty optional entries so the server's strict validators see only real content. */
function normalize(type: string, draft: Draft): Draft {
  const next: Draft = { ...draft };
  for (const key of ["objectives", "workflow", "taskSteps", "fields"]) if (key in next) next[key] = cleanList(next[key]);
  if (type === "course" && Array.isArray(next.modules)) {
    next.modules = (next.modules as CourseModule[]).map((module) => {
      const entry: CourseModule = { id: module.id, title: module.title.trim(), hours: Number(module.hours), summary: module.summary.trim() };
      const objectives = cleanList(module.objectives);
      if (objectives.length) entry.objectives = objectives;
      if (module.practice?.trim()) entry.practice = module.practice.trim();
      return entry;
    });
    next.hours = totalHours(next.modules as CourseModule[]);
  }
  if (type === "product" && Array.isArray(next.features)) {
    next.features = (next.features as Feature[]).filter((item) => item.text.trim());
  }
  if (type === "service_offer") {
    for (const key of ["outcomes", "deliverables"]) if (key in next) next[key] = cleanList(next[key]);
  }
  if (type === "case_study") {
    for (const key of ["productRefs", "outcomes"]) if (key in next) next[key] = cleanList(next[key]);
  }
  if (type === "insight") {
    if ("tags" in next) next.tags = cleanList(next.tags);
  }
  return next;
}

function validate(type: string, draft: Draft): string[] {
  const errors = (REQUIRED[type] || []).filter((key) => !str(draft[key]).trim()).map((key) => `${key} 必填`);
  if (type === "course") errors.push(...moduleErrors((draft.modules as CourseModule[]) || []));
  if (type === "program") {
    const refs = strList(draft.courseRefs);
    if (!refs.length) errors.push("至少选择一门课程");
    for (const stage of (draft.stages as Stage[]) || []) {
      if (!stage.title.trim()) errors.push("阶段标题必填");
      for (const ref of stage.courseRefs || []) if (!refs.includes(ref)) errors.push(`阶段课程 ${ref} 不在方案课程中`);
    }
  }
  if (type === "product" && !((draft.features as Feature[]) || []).some((item) => item.text.trim())) errors.push("至少一项能力");
  if (type === "faq" && !Array.isArray(draft.sourceRefs)) errors.push("来源引用必须为 JSON 数组");
  if (type === "faq" && Array.isArray(draft.sourceRefs) && !draft.sourceRefs.length) errors.push("至少一条来源引用");
  if (type === "consult_rule") {
    if (!Array.isArray(draft.audience) || !draft.audience.length) errors.push("受众必须为非空 JSON 数组");
    if (!Array.isArray(draft.publishedEntityRefs) || !draft.publishedEntityRefs.length) errors.push("至少一个已发布候选引用");
  }
  if (type === "service_offer") {
    const components = draft.serviceComponents;
    if (!Array.isArray(components) || !components.length) errors.push("至少配置一个服务组成");
    if (!Array.isArray(draft.learningPath)) errors.push("学习路径必须为 JSON 数组");
    if (!Array.isArray(draft.modules)) errors.push("内容大纲必须为 JSON 数组");
    const href = str(draft.consultHref).trim() || "/contact";
    if (!href.startsWith("/") || href.startsWith("//") || href !== href.trim()) errors.push("咨询入口必须为站内相对路径（例如 /contact）");
  }
  if (type === "case_study") {
    const status = str(draft.permissionsStatus).trim();
    if (!["pending", "approved", "withdrawn"].includes(status)) errors.push("客户授权状态必须为 pending / approved / withdrawn");
    if (!Array.isArray(draft.productRefs)) errors.push("关联产品必须为 JSON 数组");
    if (!Array.isArray(draft.outcomes)) errors.push("成果必须为 JSON 数组");
  }
  if (type === "insight") {
    const sections = draft.body;
    if (!Array.isArray(sections) || !sections.length) errors.push("至少一个正文分节");
    else if (sections.length > 30) errors.push("正文分节不能超过 30 个");
    else {
      for (const [index, section] of sections.entries()) {
        if (!section || typeof section !== "object" || !Array.isArray((section as { paragraphs?: unknown }).paragraphs) || !(section as { paragraphs: unknown[] }).paragraphs.length) {
          errors.push(`正文分节 ${index + 1} 至少需要一段正文`);
        }
      }
    }
    if (!Array.isArray(draft.tags)) errors.push("标签必须为 JSON 数组");
    const published = str(draft.publishedAt).trim();
    const updated = str(draft.updatedAt).trim();
    if ((published && !/^\d{4}-\d{2}-\d{2}$/.test(published)) || (updated && !/^\d{4}-\d{2}-\d{2}$/.test(updated))) errors.push("日期格式必须为 YYYY-MM-DD");
  }
  if (type === "article") {
    if (!draft.seo || typeof draft.seo !== "object") errors.push("SEO 必须为 JSON 对象");
    const blocks = draft.blocks;
    if (!Array.isArray(blocks) || !blocks.length) errors.push("至少一个内容组件");
    else if (blocks.length > 40) errors.push("内容组件不能超过 40 个");
    else {
      const ids = blocks.map((block) => (block && typeof block === "object" ? String((block as { id?: unknown }).id || "") : ""));
      if (ids.some((id) => !id)) errors.push("每个组件必须有唯一 id");
      if (new Set(ids).size !== ids.length) errors.push("组件 id 不能重复");
    }
  }
  return errors;
}

function JsonField({
  label,
  value,
  onChange,
  disabled,
}: {
  label: string;
  value: unknown;
  onChange: (value: unknown) => void;
  disabled: boolean;
}) {
  const [raw, setRaw] = useState(() => JSON.stringify(value ?? [], null, 2));
  const [invalid, setInvalid] = useState(false);
  useEffect(() => {
    setRaw(JSON.stringify(value ?? [], null, 2));
    setInvalid(false);
  }, [value]);
  return (
    <label className="studio-field">
      <span>{label}</span>
      <textarea
        value={raw}
        rows={6}
        disabled={disabled}
        onChange={(event) => {
          const next = event.target.value;
          setRaw(next);
          try {
            onChange(JSON.parse(next));
            setInvalid(false);
          } catch {
            setInvalid(true);
          }
        }}
      />
      {invalid ? <span role="alert">JSON 格式无效，未保存该字段</span> : null}
    </label>
  );
}

export function EntityEditor({
  csrfToken,
  detail,
  siteId,
  locale,
  canEdit,
  onSaved,
  onDirty,
  onBusy,
}: {
  csrfToken: string;
  detail: ContentDetail;
  siteId: string;
  locale: string;
  canEdit: boolean;
  onSaved: (message: string) => void;
  onDirty: (dirty: boolean) => void;
  onBusy: (busy: boolean) => void;
}) {
  const initial = useMemo(() => detail.payload || {}, [detail]);
  const [draft, setDraft] = useState<Draft>(initial);
  const [tab, setTab] = useState((TABS[detail.type] || [{ id: "basic" }])[0].id);
  const [errors, setErrors] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const locked = new Set(detail.sourceLocked || []);
  const readOnly = !canEdit || Boolean(detail.readOnlySource);

  useEffect(() => {
    setDraft(initial);
    setErrors([]);
    setTab((TABS[detail.type] || [{ id: "basic" }])[0].id);
  }, [initial, detail.type]);

  const dirty = JSON.stringify(draft) !== JSON.stringify(initial);
  useEffect(() => onDirty(dirty), [dirty, onDirty]);

  const set = (key: string) => (value: unknown) => setDraft((current) => ({ ...current, [key]: value }));
  const text = (key: string, label: string, options: { multiline?: boolean; maxLength?: number } = {}) => (
    <Field
      key={key}
      label={label}
      value={str(draft[key])}
      onChange={set(key)}
      multiline={options.multiline}
      maxLength={options.maxLength}
      required={(REQUIRED[detail.type] || []).includes(key)}
      locked={locked.has(key)}
      disabled={readOnly}
    />
  );
  const list = (key: string, label: string, maxItems = 12, maxLength = 200) => (
    <TextList key={key} label={label} values={strList(draft[key])} onChange={set(key)} maxItems={maxItems} maxLength={maxLength} locked={locked.has(key)} disabled={readOnly} />
  );
  const refs = (key: string, label: string, type: string) => (
    <RefPicker key={key} label={label} siteId={siteId} locale={locale} type={type} values={strList(draft[key])} onChange={set(key)} locked={locked.has(key)} disabled={readOnly} />
  );
  const readonlyFact = (key: string, label: string) => (
    <p key={key}>
      {label}：<code>{draft[key] === undefined || draft[key] === null || draft[key] === "" ? "未映射" : JSON.stringify(draft[key])}</code>
      <SourceBadge locked />
    </p>
  );

  async function save() {
    if (readOnly || inFlight.current) return;
    const payload = normalize(detail.type, draft);
    const problems = validate(detail.type, payload);
    setErrors(problems);
    if (problems.length) return;
    inFlight.current = true;
    setBusy(true);
    onBusy(true);
    try {
      const result = await studio.revise(csrfToken, detail.entityId, { expectedEditVersion: detail.editVersion, payload });
      if (result.ok) {
        onSaved(result.data.unchanged ? "内容无变化，未生成新修订" : `已保存为新草稿修订 r${result.data.revision}；线上发布快照未改变`);
        return;
      }
      setErrors([result.status === 409 ? "其他编辑者已保存新版本，请刷新后在最新版本上修改（本地修改仍保留在表单中）" : describeFailure(result)]);
    } finally {
      inFlight.current = false;
      setBusy(false);
      onBusy(false);
    }
  }

  const modules = (draft.modules as CourseModule[]) || [];
  const stages = (draft.stages as Stage[]) || [];
  const features = (draft.features as Feature[]) || [];
  const faq = (draft.faq as { q: string; a: string }[]) || [];
  const rubric = (draft.rubric as { criterion: string; description: string }[]) || [];
  const courseRefs = strList(draft.courseRefs);

  function body() {
    switch (`${detail.type}:${tab}`) {
      case "course:basic":
        return [
          text("title", "课程名称", { maxLength: 160 }),
          text("description", "课程简介", { multiline: true, maxLength: 800 }),
          text("audience", "适用对象", { maxLength: 240 }),
          text("prerequisites", "先修要求", { maxLength: 240 }),
          text("teachingMode", "教学方式", { maxLength: 240 }),
          text("level", "难度", { maxLength: 40 }),
          text("stage", "阶段", { maxLength: 80 }),
          list("objectives", "课程目标"),
        ];
      case "course:outline":
        return <ModuleEditor modules={modules} onChange={(next) => setDraft((current) => ({ ...current, modules: next, hours: totalHours(next) }))} locked={locked.has("modules")} disabled={readOnly} />;
      case "course:outcome":
        return [
          text("outcome", "学习成果", { multiline: true, maxLength: 400 }),
          text("acceptance", "验收方式", { multiline: true, maxLength: 400 }),
          text("evaluation", "考核评价", { multiline: true, maxLength: 400 }),
          text("aiTutorRole", "AI 导师角色", { multiline: true, maxLength: 600 }),
        ];
      case "course:related":
        return [refs("relatedProgramRefs", "关联培养方案", "program"), refs("projectRefs", "关联项目模板", "project_template"), refs("teacherRefs", "关联师资档案", "faculty_profile")];
      case "course:source":
        return [readonlyFact("sourceCourseId", "源课程"), readonlyFact("sourceRevision", "源修订"), <p key="note">源映射与开班信息只由 AICourse 同步，Studio 不可修改；未映射时公开页只提供咨询。</p>];
      case "program:basic":
        return [
          text("title", "方案名称", { maxLength: 160 }),
          text("audience", "适用对象", { maxLength: 240 }),
          text("prerequisites", "先修要求", { maxLength: 240 }),
          text("outcome", "培养成果", { multiline: true, maxLength: 400 }),
          <Field key="hours" label="方案学时" type="number" value={str(draft.hours)} onChange={(value) => set("hours")(Number(value))} disabled={readOnly} />,
        ];
      case "program:courses":
        return (
          <>
            {refs("courseRefs", "方案课程（按修读顺序）", "course")}
            <label className="studio-field">
              <span>课程口径</span>
              <select value={str(draft.courseSelection) || "required"} disabled={readOnly} onChange={(event) => set("courseSelection")(event.target.value)}>
                <option value="required">全部必修</option>
                <option value="elective">可选专题集合</option>
              </select>
            </label>
            <fieldset className="studio-fieldset">
              <legend>培养阶段</legend>
              {stages.map((stage, index) => (
                <div key={stage.id} className="studio-module">
                  <input aria-label={`阶段 ${index + 1} 标题`} value={stage.title} maxLength={120} disabled={readOnly} onChange={(event) => set("stages")(stages.map((item, i) => (i === index ? { ...item, title: event.target.value } : item)))} />
                  <input aria-label={`阶段 ${index + 1} 目标`} value={stage.goal || ""} maxLength={240} disabled={readOnly} onChange={(event) => set("stages")(stages.map((item, i) => (i === index ? { ...item, goal: event.target.value } : item)))} />
                  <label>
                    <input type="checkbox" checked={stage.required !== false} disabled={readOnly} onChange={(event) => set("stages")(stages.map((item, i) => (i === index ? { ...item, required: event.target.checked } : item)))} />
                    必修阶段
                  </label>
                  <div>
                    {courseRefs.map((ref) => (
                      <label key={ref}>
                        <input
                          type="checkbox"
                          disabled={readOnly}
                          checked={(stage.courseRefs || []).includes(ref)}
                          onChange={(event) =>
                            set("stages")(
                              stages.map((item, i) =>
                                i === index ? { ...item, courseRefs: event.target.checked ? [...(item.courseRefs || []), ref] : (item.courseRefs || []).filter((value) => value !== ref) } : item,
                              ),
                            )
                          }
                        />
                        {ref}
                      </label>
                    ))}
                  </div>
                  <button type="button" disabled={readOnly} onClick={() => set("stages")(stages.filter((_, i) => i !== index))}>
                    删除阶段
                  </button>
                </div>
              ))}
              <button
                type="button"
                disabled={readOnly || stages.length >= 12}
                onClick={() => set("stages")([...stages, { id: randomModuleId(new Set(stages.map((item) => item.id))).replace("m-", "s-"), title: "新阶段", goal: "", courseRefs: [], required: true }])}
              >
                增加阶段
              </button>
            </fieldset>
          </>
        );
      case "program:related":
        return [refs("projectRefs", "关联项目模板", "project_template"), refs("facultyRoleRefs", "导师角色", "faculty_role")];
      case "product:basic":
        return [
          text("name", "产品名称", { maxLength: 120 }),
          text("tagline", "一句话定位", { maxLength: 160 }),
          text("summary", "产品摘要", { multiline: true, maxLength: 800 }),
          text("audience", "适用对象", { maxLength: 240 }),
          text("problem", "要解决的问题", { maxLength: 240 }),
          text("scenario", "适用场景", { multiline: true, maxLength: 400 }),
          text("deliverables", "交付物", { maxLength: 240 }),
        ];
      case "product:features":
        return (
          <>
            <fieldset className="studio-fieldset">
              <legend>核心能力（核验状态只读）</legend>
              {features.map((feature, index) => {
                const verified = feature.claimState === "verified";
                return (
                  <div key={index} className="studio-row">
                    <input
                      aria-label={`能力 ${index + 1}`}
                      value={feature.text}
                      maxLength={160}
                      disabled={readOnly || verified}
                      onChange={(event) => set("features")(features.map((item, i) => (i === index ? { ...item, text: event.target.value } : item)))}
                    />
                    <span className="studio-badge">{verified ? "已核验 · 来源锁定" : "规划中"}</span>
                    <button type="button" disabled={readOnly} onClick={() => set("features")(features.filter((_, i) => i !== index))}>
                      删除
                    </button>
                  </div>
                );
              })}
              <button type="button" disabled={readOnly} onClick={() => set("features")([...features, { text: "", claimState: "planned", proofRef: null }])}>
                增加能力（规划中）
              </button>
            </fieldset>
            {list("workflow", "使用流程", 12, 120)}
          </>
        );
      case "product:faq":
        return (
          <fieldset className="studio-fieldset">
            <legend>FAQ</legend>
            {faq.map((entry, index) => (
              <div key={index} className="studio-module">
                <input aria-label={`问题 ${index + 1}`} value={entry.q} maxLength={160} disabled={readOnly} onChange={(event) => set("faq")(faq.map((item, i) => (i === index ? { ...item, q: event.target.value } : item)))} />
                <textarea aria-label={`回答 ${index + 1}`} value={entry.a} maxLength={400} rows={2} disabled={readOnly} onChange={(event) => set("faq")(faq.map((item, i) => (i === index ? { ...item, a: event.target.value } : item)))} />
                <button type="button" disabled={readOnly} onClick={() => set("faq")(faq.filter((_, i) => i !== index))}>
                  删除
                </button>
              </div>
            ))}
            <button type="button" disabled={readOnly || faq.length >= 12} onClick={() => set("faq")([...faq, { q: "", a: "" }])}>
              增加问答
            </button>
          </fieldset>
        );
      case "product:source":
        return [readonlyFact("registryRef", "Registry 来源"), readonlyFact("capabilityClaimsState", "能力核验状态"), <p key="note">能力是否已上线只由 registry 与证据核验决定，Studio 不能标记已核验。</p>];
      case "faculty_role:basic":
        return [
          text("title", "角色名称", { maxLength: 120 }),
          <label key="kind" className="studio-field">
            <span>角色类型</span>
            <select value={str(draft.kind)} disabled={readOnly} onChange={(event) => set("kind")(event.target.value)}>
              <option value="human_role_template">真人教学角色模板</option>
              <option value="ai_role_template">AI 导师角色（公开明示 AI）</option>
            </select>
          </label>,
          text("expertise", "职责与能力", { multiline: true, maxLength: 240 }),
          text("verificationRequired", "核验要求", { maxLength: 240 }),
          <p key="note" className="muted">角色模板不得填写真实姓名；真人档案只能由授权源生成。</p>,
        ];
      case "faculty_profile:source":
        return [
          readonlyFact("providerRef", "授权来源"),
          readonlyFact("subjectRef", "主体"),
          readonlyFact("grantVersion", "授权版本"),
          readonlyFact("expiry", "有效期"),
          readonlyFact("kind", "类型"),
          readonlyFact("aiLabeled", "AI 明示"),
          readonlyFact("aiTeacherRef", "AI 教师"),
          readonlyFact("courseRevision", "课程版本"),
          readonlyFact("knowledgeRevision", "知识库版本"),
          <p key="note">发布时服务端按真实授权重新匹配；授权撤回后详情、列表与媒体立即隐藏。</p>,
        ];
      case "faculty_profile:basic":
        return [
          readonlyFact("publicDisplayName", "公开姓名"),
          readonlyFact("verifiedCredentialClaims", "已核验资历"),
          readonlyFact("portraitRef", "授权头像"),
          text("approvedBio", "公开简介", { multiline: true, maxLength: 800 }),
          list("fields", "领域", 12, 64),
        ];
      case "faculty_profile:related":
        return [refs("roleRefs", "教学角色", "faculty_role"), refs("courseRefs", "关联课程", "course")];
      case "project_template:basic":
        return [text("title", "项目名称", { maxLength: 160 }), text("brief", "项目背景", { multiline: true, maxLength: 800 }), text("audience", "适用对象", { maxLength: 240 })];
      case "project_template:tasks":
        return [list("taskSteps", "任务步骤 / 里程碑", 12, 240), text("deliverables", "交付成果", { multiline: true, maxLength: 400 }), text("evidenceRequirements", "证据要求", { multiline: true, maxLength: 400 })];
      case "project_template:rubric":
        return (
          <fieldset className="studio-fieldset">
            <legend>评价量规</legend>
            {rubric.map((entry, index) => (
              <div key={index} className="studio-module">
                <input aria-label={`标准 ${index + 1}`} value={entry.criterion} maxLength={120} disabled={readOnly} onChange={(event) => set("rubric")(rubric.map((item, i) => (i === index ? { ...item, criterion: event.target.value } : item)))} />
                <textarea aria-label={`说明 ${index + 1}`} value={entry.description} maxLength={400} rows={2} disabled={readOnly} onChange={(event) => set("rubric")(rubric.map((item, i) => (i === index ? { ...item, description: event.target.value } : item)))} />
                <button type="button" disabled={readOnly} onClick={() => set("rubric")(rubric.filter((_, i) => i !== index))}>
                  删除
                </button>
              </div>
            ))}
            <button type="button" disabled={readOnly || rubric.length >= 10} onClick={() => set("rubric")([...rubric, { criterion: "", description: "" }])}>
              增加标准
            </button>
          </fieldset>
        );
      case "project_template:related":
        return [refs("courseRefs", "关联课程", "course"), refs("programRefs", "关联培养方案", "program"), <p key="note" className="muted">项目模板不是学员作品，样例不得作为成果发布。</p>];
      case "faq:basic":
        return [
          text("question", "问题", { maxLength: 160 }),
          text("approvedAnswer", "已审核回答", { multiline: true, maxLength: 800 }),
          <p key="note" className="muted">FAQ 复用统一内容信封与发布/回滚流程；公开前仍须审核通过。</p>,
        ];
      case "faq:source":
        return [
          text("approvedAt", "审核时间（UTC）", { maxLength: 40 }),
          text("expiry", "有效期至（UTC）", { maxLength: 40 }),
          <label key="reviewStatus" className="studio-field">
            <span>审核状态</span>
            <select value={str(draft.reviewStatus || "draft")} disabled={readOnly} onChange={(event) => set("reviewStatus")(event.target.value)}>
              <option value="draft">草稿</option>
              <option value="approved">已审核</option>
              <option value="retired">已下线</option>
            </select>
          </label>,
          <JsonField key="sourceRefs" label="来源引用 JSON（sourceId / revision / publicUrl）" value={draft.sourceRefs ?? []} onChange={set("sourceRefs")} disabled={readOnly} />,
        ];
      case "consult_rule:basic":
        return [
          text("title", "规则名称", { maxLength: 120 }),
          text("version", "规则版本", { maxLength: 64 }),
          text("goal", "规则目标关键词", { maxLength: 120 }),
          <JsonField key="audience" label="受众（JSON 字符串数组，例如 转岗学习者）" value={draft.audience ?? []} onChange={set("audience")} disabled={readOnly} />,
          <JsonField key="prerequisites" label="允许的基础（JSON 数组，可空）" value={draft.prerequisites ?? []} onChange={set("prerequisites")} disabled={readOnly} />,
        ];
      case "consult_rule:refs":
        return [
          <JsonField key="publishedEntityRefs" label="已发布候选引用（JSON：entityId / revision）" value={draft.publishedEntityRefs ?? []} onChange={set("publishedEntityRefs")} disabled={readOnly} />,
          <JsonField key="exclusions" label="排除项（JSON 数组，可空）" value={draft.exclusions ?? []} onChange={set("exclusions")} disabled={readOnly} />,
          <p key="note" className="muted">规则仅从已发布候选选择并返回 consultOnly，不承诺费用/班期/录取；发布后由公开咨询 API 使用。</p>,
        ];
      case "service_offer:basic":
        return [
          text("title", "服务名称", { maxLength: 160 }),
          text("summary", "服务摘要", { multiline: true, maxLength: 800 }),
          text("audience", "适用对象", { maxLength: 240 }),
          text("durationText", "周期说明（例如 8 周）", { maxLength: 80 }),
          text("format", "交付方式（例如 课程 + 项目辅导）", { maxLength: 80 }),
          text("prerequisites", "先修 / 基础要求", { maxLength: 300 }),
          text("consultHref", "咨询入口（站内路径，例如 /contact）", { maxLength: 200 }),
          <p key="note" className="muted">本类型仅配置展示内容；价格、订单、支付、退款与权益字段不允许写入，正式交易由权威模块负责。</p>,
        ];
      case "service_offer:delivery":
        return [
          list("outcomes", "预期成果", 12, 240),
          list("deliverables", "交付标准", 12, 240),
          <JsonField
            key="learningPath"
            label="学习路径 JSON（stage / title / summary）"
            value={draft.learningPath ?? []}
            onChange={set("learningPath")}
            disabled={readOnly}
          />,
          <JsonField
            key="modules"
            label="内容大纲 JSON（title / summary）"
            value={draft.modules ?? []}
            onChange={set("modules")}
            disabled={readOnly}
          />,
        ];
      case "service_offer:components":
        return [
          <JsonField
            key="serviceComponents"
            label="服务组成 JSON（product / componentType / title / summary）"
            value={draft.serviceComponents ?? []}
            onChange={set("serviceComponents")}
            disabled={readOnly}
          />,
          <p key="note" className="muted">只描述服务组成与展示说明；不包含价格、支付、订单、权益或授权字段。</p>,
        ];
      case "service_offer:source":
        return [
          text("offerRef", "正式目录引用（可选）", { maxLength: 128 }),
          text("offerVersion", "正式目录版本（可选）", { maxLength: 64 }),
          <p key="note" className="muted">正式服务目录、价格与履约由权威模块维护；此引用仅用于后续绑定，CMS 不能修改价格、权益或订单。</p>,
        ];
      case "case_study:basic":
        return [
          text("id", "实体 ID（小写字母/数字/-）", { maxLength: 60 }),
          text("slug", "URL slug（小写字母/数字/-）", { maxLength: 60 }),
          text("title", "案例标题", { maxLength: 160 }),
          text("summary", "案例摘要", { multiline: true, maxLength: 400 }),
          text("clientName", "客户名称（须经客户确认可公开）", { maxLength: 120 }),
          text("industry", "所属行业", { maxLength: 80 }),
          text("publishedAt", "公开日期（YYYY-MM-DD，可选）", { maxLength: 10 }),
        ];
      case "case_study:story":
        return [
          text("challenge", "业务挑战", { multiline: true, maxLength: 2000 }),
          text("solution", "解决方案", { multiline: true, maxLength: 3000 }),
          <JsonField key="productRefs" label="关联产品 ID（JSON 数组，可选）" value={draft.productRefs ?? []} onChange={set("productRefs")} disabled={readOnly} />,
        ];
      case "case_study:proof":
        return [
          list("outcomes", "成果（仅客户确认可公开的内容）", 10, 300),
          text("quote", "客户评价（可选，须经授权）", { multiline: true, maxLength: 600 }),
          text("permissionsStatus", "客户授权状态（pending / approved / withdrawn）", { maxLength: 20 }),
          text("seoTitle", "SEO 标题（可选）", { maxLength: 160 }),
          text("seoDescription", "SEO 描述（可选）", { maxLength: 300 }),
          <p key="note" className="muted">仅 permissionsStatus=approved 的案例可发布与公开；pending/withdrawn 案例发布会被服务端拒绝且不会出现在公开页面或 API。客户名称、成果与评价必须由业务负责人取得客户授权后填写。</p>,
        ];
      case "insight:basic":
        return [
          text("id", "实体 ID（小写字母/数字/-）", { maxLength: 60 }),
          text("slug", "URL slug（小写字母/数字/-）", { maxLength: 60 }),
          text("title", "文章标题", { maxLength: 160 }),
          text("category", "分类（例如 实践方法 / 行业观察 / 公司动态）", { maxLength: 40 }),
          text("excerpt", "摘要", { multiline: true, maxLength: 400 }),
          text("author", "作者/团队（可选）", { maxLength: 80 }),
        ];
      case "insight:body":
        return [
          <JsonField
            key="body"
            label="正文分节 JSON（[{ heading?: string, paragraphs: string[] }]，1-30 节）"
            value={draft.body ?? []}
            onChange={set("body")}
            disabled={readOnly}
          />,
          <p key="note" className="muted">正文按分节编辑：每节可含小标题与多段纯文本；不支持 HTML。发布审核通过后才会出现在 /insights 与公开 API。</p>,
        ];
      case "insight:meta":
        return [
          list("tags", "标签（最多 8 个）", 8, 30),
          text("publishedAt", "发布日期（YYYY-MM-DD，可选）", { maxLength: 10 }),
          text("updatedAt", "更新日期（YYYY-MM-DD，可选）", { maxLength: 10 }),
          text("seoTitle", "SEO 标题（可选）", { maxLength: 160 }),
          text("seoDescription", "SEO 描述（可选）", { maxLength: 300 }),
        ];
      case "article:basic":
        return [
          text("title", "文章标题", { maxLength: 160 }),
          text("summary", "摘要", { multiline: true, maxLength: 600 }),
          <JsonField key="seo" label="SEO（JSON 对象：title / description）" value={draft.seo ?? { title: "", description: "" }} onChange={set("seo")} disabled={readOnly} />,
          <p key="note" className="muted">文章为 006B-01 R1 fixture 类型：严格 schema、通用组件与发布流程；生产默认关闭。</p>,
        ];
      case "article:blocks":
        return [
          <JsonField key="blocks" label="内容组件 JSON（hero / rich_text / content_ref / cta，最多 40 个且 id 唯一）" value={draft.blocks ?? []} onChange={set("blocks")} disabled={readOnly} />,
          <p key="note" className="muted">content_ref 仅能引用已发布已授权课程/产品/方案；未解析引用可在草稿保留，但发布会被阻止。</p>,
        ];
      default:
        return null;
    }
  }

  return (
    <section aria-label="内容编辑">
      <nav className="admin-content-tabs" aria-label="编辑分区">
        {(TABS[detail.type] || []).map((item) => (
          <button key={item.id} type="button" className={tab === item.id ? "active" : undefined} onClick={() => setTab(item.id)}>
            {item.label}
          </button>
        ))}
      </nav>
      {detail.readOnlySource ? <p className="typed-pending">共享模板或其他组织拥有的源内容只读；可在站点展示中设置本站覆盖文案。</p> : null}
      {locked.size ? <p className="muted">来源锁定字段：{Array.from(locked).join("、")}</p> : null}
      <div className="studio-editor-body">{body()}</div>
      {errors.length ? (
        <ul role="alert" className="studio-warnings">
          {errors.map((error) => (
            <li key={error}>{error}</li>
          ))}
        </ul>
      ) : null}
      {!readOnly ? (
        <button type="button" className="site-btn" disabled={busy || !dirty} onClick={() => void save()}>
          {busy ? "保存中…" : "保存为新草稿修订"}
        </button>
      ) : null}
    </section>
  );
}
