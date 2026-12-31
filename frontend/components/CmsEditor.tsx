"use client";

import { FormEvent, useEffect, useMemo, useRef, useState } from "react";

type BlockItem = {
  title?: string;
  body?: string;
  category?: string;
  status?: string;
  href?: string;
  assetId?: string;
  productId?: string;
};

type BlockAction = { label: string; href: string };

type Block = {
  id?: string;
  type: string;
  kicker?: string;
  title?: string;
  body?: string;
  href?: string;
  label?: string;
  assetId?: string;
  variant?: string;
  actions?: BlockAction[];
  items?: BlockItem[];
  entityId?: string;
  revision?: number;
};

type Page = { seo: { title: string; description: string }; blocks: Block[] };

type SiteConfig = {
  brand: string;
  theme: string;
  navigation: { label: string; path: string }[];
  icp: string;
  copyright: string;
  defaultSeo: { title: string; description: string };
};

type DraftView = {
  revision: number;
  editVersion?: number;
  state?: string;
  reviewNote?: string | null;
  pages: Record<string, Page>;
  brand?: string;
  theme?: string;
  navigation?: { label: string; path: string }[];
  icp?: string;
  copyright?: string;
  defaultSeo?: { title: string; description: string } | null;
};

type RevisionPayload = {
  locale: string;
  defaultLocale?: string;
  locales?: string[];
  draft: DraftView | null;
  published: { revision: number; pages?: Record<string, Page>; brand?: string; theme?: string; navigation?: { label: string; path: string }[]; icp?: string; copyright?: string; defaultSeo?: { title: string; description: string } | null } | null;
  revisions: { version: number; state: string; published_at: string | null; review_note?: string | null }[];
};

type MediaItem = {
  assetId: string;
  filename: string;
  mime: string;
  size: number;
  width: number;
  height: number;
  alt: string;
  approvalState: string;
  references: number;
  previewUrl: string;
};

const BLOCK_TYPES = [
  "hero",
  "cards",
  "product_matrix",
  "solutions",
  "course_catalog",
  "feature_split",
  "feature_list",
  "timeline",
  "cta",
  "lead_form",
  "faq",
  "program_path",
  "content_ref",
];
const CARD_TYPES = new Set(["cards", "product_matrix", "solutions", "course_catalog"]);
const LIST_TYPES = new Set(["feature_list", "timeline", "faq", "program_path"]);
const VARIANTS = ["grid", "featured", "compact", "editorial", "directory"];
const RESERVED_SEGMENTS = new Set(["api", "auth", "admin", "workspace", "rp", "preview", "static", "_next"]);

function blockId(index: number, prefix = "b"): string {
  return `${prefix}${String(index + 1).padStart(2, "0")}`;
}

function withStableIds(pages: Record<string, Page>): Record<string, Page> {
  const out: Record<string, Page> = {};
  for (const [route, page] of Object.entries(pages || {})) {
    const seen = new Set<string>();
    out[route] = {
      ...page,
      blocks: (page.blocks || []).map((block, index) => {
        let id = block.id && /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(block.id) ? block.id : blockId(index);
        while (seen.has(id)) id = `${blockId(index)}-${seen.size + 1}`;
        seen.add(id);
        const items = (block.items || []).map((item) => ({
          ...item,
          title: item.title || (item as { name?: string }).name,
          body: item.body || (item as { summary?: string }).summary,
        }));
        return { ...block, id, items: block.items ? items : block.items, title: block.title || (CARD_TYPES.has(block.type) ? "内容" : block.title) };
      }),
    };
  }
  return out;
}

function newId(): string {
  return `b-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;
}

function templateBlock(type: string): Block {
  const id = newId();
  if (type === "hero") return { id, type, title: "新主视觉标题", body: "请编辑主视觉说明", variant: "split", actions: [] };
  if (CARD_TYPES.has(type)) {
    return { id, type, title: "新内容区", variant: type === "product_matrix" ? "grid" : "grid", items: [{ title: "新条目", body: "请编辑摘要" }] };
  }
  if (type === "feature_split") return { id, type, title: "新图文模块", body: "请编辑说明" };
  if (LIST_TYPES.has(type)) return { id, type, title: "新列表", items: [{ title: "步骤或要点" }] };
  if (type === "cta") return { id, type, title: "立即咨询", body: "请编辑说明", href: "/contact", label: "提交咨询" };
  if (type === "content_ref") return { id, type, title: "引用已发布内容", entityId: "course-gen-101", revision: 1 };
  return { id, type: "lead_form" };
}

function normalizeRouteInput(value: string): string | null {
  let route = value.trim();
  if (!route.startsWith("/")) route = `/${route}`;
  if (route !== "/" && route.endsWith("/")) route = route.slice(0, -1);
  if (!/^\/(?:[a-z0-9]+(?:-[a-z0-9]+)*)?(?:\/(?:[a-z0-9]+(?:-[a-z0-9]+)*))*$/.test(route)) return null;
  const first = route.split("/").filter(Boolean)[0];
  if (first && RESERVED_SEGMENTS.has(first)) return null;
  return route;
}

function readConfig(source: DraftView | RevisionPayload["published"] | null | undefined, fallback: SiteConfig): SiteConfig {
  if (!source) return fallback;
  return {
    brand: source.brand || fallback.brand,
    theme: source.theme || fallback.theme,
    navigation: (source.navigation || fallback.navigation || []).map((item) => ({ label: item.label, path: item.path })),
    icp: source.icp || "",
    copyright: source.copyright || "",
    defaultSeo: source.defaultSeo || fallback.defaultSeo,
  };
}

function pageRouteMeta(route: string): string {
  if (route === "/") return "首页";
  if (route.startsWith("/products/")) return "产品详情";
  if (route.startsWith("/solutions/")) return "方案详情";
  if (route.startsWith("/courses/")) return "课程详情";
  if (route === "/products") return "产品列表";
  if (route === "/solutions") return "方案列表";
  if (route === "/courses") return "课程列表";
  return "页面";
}

export function CmsEditor({ siteId, csrfToken, roles }: { siteId: string; csrfToken: string; roles: string[] }) {
  const [data, setData] = useState<RevisionPayload | null>(null);
  const [route, setRoute] = useState("/");
  const [locale, setLocale] = useState("zh-CN");
  const [pages, setPages] = useState<Record<string, Page>>({});
  const [serverPages, setServerPages] = useState<Record<string, Page>>({});
  const [baseline, setBaseline] = useState("");
  const [config, setConfig] = useState<SiteConfig>({ brand: "", theme: "corporate-blue", navigation: [], icp: "", copyright: "", defaultSeo: { title: "", description: "" } });
  const [configBaseline, setConfigBaseline] = useState("");
  const [message, setMessage] = useState("");
  const [conflict, setConflict] = useState(false);
  const [loading, setLoading] = useState(true);
  const [media, setMedia] = useState<MediaItem[]>([]);
  const [mediaMessage, setMediaMessage] = useState("");
  const [pageSearch, setPageSearch] = useState("");
  const [previewWidth, setPreviewWidth] = useState<"desktop" | "tablet" | "mobile">("desktop");
  const [previewNonce, setPreviewNonce] = useState(0);
  const [mobileStep, setMobileStep] = useState<"pages" | "preview" | "props">("pages");
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const canEdit = roles.includes("site_editor") || roles.includes("tenant_admin") || roles.includes("platform_admin");
  const canPublish = roles.includes("site_reviewer") || roles.includes("tenant_admin") || roles.includes("platform_admin");
  const canEditSite = canEdit;
  const current = pages[route];
  const routes = useMemo(() => Object.keys(pages).sort(), [pages]);
  const filteredRoutes = useMemo(() => {
    const query = pageSearch.trim().toLowerCase();
    if (!query) return routes;
    return routes.filter((item) => item.toLowerCase().includes(query) || pageRouteMeta(item).includes(query));
  }, [routes, pageSearch]);
  const dirty = JSON.stringify(pages) !== baseline || JSON.stringify(config) !== configBaseline;
  const configDirty = JSON.stringify(config) !== configBaseline;
  const editableDraft = data?.draft && data.draft.state === "draft" ? data.draft : null;

  async function loadMedia() {
    const response = await fetch(`/api/admin/sites/${siteId}/media`);
    if (response.ok) {
      const payload = await response.json();
      setMedia(payload.media || []);
    }
  }

  async function reload(nextLocale = locale) {
    setLoading(true);
    const response = await fetch(`/api/admin/sites/${siteId}/revisions?locale=${encodeURIComponent(nextLocale)}`);
    if (!response.ok) {
      setMessage(response.status === 403 ? "无权访问该站点" : "无法读取站点版本");
      setLoading(false);
      return;
    }
    const payload = (await response.json()) as RevisionPayload;
    const source = withStableIds(payload.draft?.pages || payload.published?.pages || {});
    const fallbackConfig: SiteConfig = {
      brand: siteId,
      theme: "corporate-blue",
      navigation: [{ label: "首页", path: "/" }],
      icp: "",
      copyright: "",
      defaultSeo: { title: "", description: "" },
    };
    const nextConfig = readConfig(payload.draft || payload.published, fallbackConfig);
    setData(payload);
    setPages(source);
    setServerPages(source);
    setBaseline(JSON.stringify(source));
    setConfig(nextConfig);
    setConfigBaseline(JSON.stringify(nextConfig));
    if (source && !source[route]) {
      setRoute(Object.keys(source).find((item) => item === "/") || Object.keys(source)[0] || "/");
    }
    setConflict(false);
    setLoading(false);
    setPreviewNonce((value) => value + 1);
    void loadMedia();
  }

  useEffect(() => {
    void reload(locale);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [siteId, locale]);

  function updatePage(next: Page) {
    setPages((prev) => ({ ...prev, [route]: next }));
  }

  function updateBlock(index: number, patch: Partial<Block>) {
    if (!current) return;
    const blocks = current.blocks.slice();
    blocks[index] = { ...blocks[index], ...patch };
    updatePage({ ...current, blocks });
  }

  function confirmDiscard(): boolean {
    if (!dirty) return true;
    return window.confirm("当前有未保存修改，切换将丢弃这些修改。继续？");
  }

  function buildChanges() {
    const changes: { action: string; route: string; page?: Page }[] = [];
    for (const [pageRoute, page] of Object.entries(pages)) {
      if (JSON.stringify(page) !== JSON.stringify(serverPages[pageRoute])) {
        changes.push({ action: "upsert", route: pageRoute, page });
      }
    }
    for (const pageRoute of Object.keys(serverPages)) {
      if (!(pageRoute in pages)) changes.push({ action: "delete", route: pageRoute });
    }
    return changes;
  }

  async function saveDraft(event?: FormEvent<HTMLFormElement>) {
    if (event) event.preventDefault();
    if (!current) return;
    const changes = buildChanges();
    if (!changes.length && !configDirty && editableDraft) {
      setMessage("没有待保存的修改。");
      return;
    }
    const response = await fetch(`/api/admin/sites/${siteId}/pages/batch`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({
        locale,
        changes,
        config: configDirty || !editableDraft ? config : undefined,
        expectedEditVersion: editableDraft?.editVersion,
        basePublishedRevision: data?.published?.revision ?? 0,
        schemaVersion: "portal.cms/v2",
      }),
    });
    let payload: { detail?: string; issues?: string[]; revision?: number; editVersion?: number } = {};
    try {
      payload = await response.json();
    } catch {
      payload = { detail: "保存失败" };
    }
    if (response.status === 409) {
      setConflict(true);
      const latest = await fetch(`/api/admin/sites/${siteId}/revisions?locale=${encodeURIComponent(locale)}`);
      if (latest.ok) {
        const server = (await latest.json()) as RevisionPayload;
        setServerPages(withStableIds(server.draft?.pages || server.published?.pages || {}));
      }
      setMessage("版本冲突：本地编辑已保留。请对照服务器版本后重新加载、手工合并或另存。");
      return;
    }
    if (!response.ok) {
      const issues = payload.issues?.length ? `：${payload.issues.join("；")}` : "";
      setMessage((payload.detail || "保存失败，未保存内容仍保留在编辑器中。") + issues);
      return;
    }
    setMessage(`草稿已保存，版本 ${payload.revision}，编辑序号 ${payload.editVersion}`);
    await reload(locale);
  }

  async function submitReview() {
    const revision = editableDraft?.revision;
    if (!revision) {
      setMessage("请先保存草稿，再提交审核。");
      return;
    }
    const response = await fetch(`/api/admin/sites/${siteId}/submit`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({
        locale,
        revision,
        expectedEditVersion: editableDraft?.editVersion,
        basePublishedRevision: data?.published?.revision ?? 0,
      }),
    });
    const payload = await response.json();
    setMessage(response.ok ? `已提交审核，版本 ${payload.revision}` : payload.detail || "提交失败");
    if (response.ok) await reload(locale);
  }

  async function publish() {
    const revision = data?.draft?.revision;
    if (!revision) return;
    const response = await fetch(`/api/admin/sites/${siteId}/publish`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({ locale, revision, expectedPointer: data?.published?.revision ?? 0 }),
    });
    const payload = await response.json();
    if (response.ok) {
      setMessage(`已发布版本 ${payload.revision}`);
      await reload(locale);
    } else {
      const issues = payload.issues?.length ? `：${payload.issues.join("；")}` : "";
      setMessage((payload.detail || "发布失败") + issues);
    }
  }

  async function reject() {
    const revision = data?.draft?.revision;
    const reason = window.prompt("退回原因");
    if (!revision || !reason) return;
    const response = await fetch(`/api/admin/sites/${siteId}/reject`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({ locale, revision, reason }),
    });
    const payload = await response.json();
    setMessage(response.ok ? "已退回草稿" : payload.detail || "退回失败");
    if (response.ok) await reload(locale);
  }

  async function rollback(revision: number) {
    const response = await fetch(`/api/admin/sites/${siteId}/rollback`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({ locale, revision, expectedPointer: data?.published?.revision ?? 0 }),
    });
    const payload = await response.json();
    setMessage(response.ok ? `已回滚到版本 ${payload.revision}` : payload.detail || "回滚失败");
    if (response.ok) await reload(locale);
  }

  function createPage() {
    const input = window.prompt("新页面路由（例如 /products/new-product）", "/new-page");
    if (!input) return;
    const normalized = normalizeRouteInput(input);
    if (!normalized) {
      setMessage("路由无效或使用保留前缀。请使用小写字母、数字与连字符。");
      return;
    }
    if (normalized in pages) {
      setMessage("路由已存在，请使用复制或重命名。");
      return;
    }
    const page: Page = {
      seo: { title: "新页面｜" + config.brand, description: "请填写页面 SEO 描述。" },
      blocks: [
        { id: newId(), type: "hero", title: "新页面标题", body: "请编辑页面说明", variant: "split", actions: [] },
        { id: newId(), type: "cta", title: "预约方案交流", body: "告诉我们您的业务需求。", href: "/contact", label: "提交咨询" },
      ],
    };
    setPages((prev) => ({ ...prev, [normalized]: page }));
    setRoute(normalized);
    setMessage(`已新建页面草稿 ${normalized}，保存后写入服务器。`);
  }

  function duplicatePage() {
    if (!current) return;
    const input = window.prompt("复制到新路由", route === "/" ? "/home-copy" : `${route}-copy`);
    if (!input) return;
    const normalized = normalizeRouteInput(input);
    if (!normalized) {
      setMessage("路由无效或使用保留前缀。");
      return;
    }
    if (normalized in pages) {
      setMessage("路由已存在。");
      return;
    }
    const copy = JSON.parse(JSON.stringify(current)) as Page;
    copy.blocks = copy.blocks.map((block) => ({ ...block, id: newId(), actions: block.actions ? [...block.actions] : undefined, items: block.items ? [...block.items] : undefined }));
    setPages((prev) => ({ ...prev, [normalized]: copy }));
    setRoute(normalized);
    setMessage(`已复制页面到 ${normalized}。`);
  }

  function renamePage() {
    if (!current) return;
    if (route === "/") {
      setMessage("首页路由不可重命名。");
      return;
    }
    const input = window.prompt("重命名路由（发布后需要 301 重定向方案，草稿阶段仅本地改名）", route);
    if (!input || input === route) return;
    const normalized = normalizeRouteInput(input);
    if (!normalized) {
      setMessage("路由无效或使用保留前缀。");
      return;
    }
    if (normalized in pages) {
      setMessage("目标路由已存在。");
      return;
    }
    setPages((prev) => {
      const next: Record<string, Page> = {};
      for (const [key, value] of Object.entries(prev)) next[key === route ? normalized : key] = value;
      return next;
    });
    setConfig((prev) => ({
      ...prev,
      navigation: prev.navigation.map((item) => (item.path === route ? { ...item, path: normalized } : item)),
    }));
    setRoute(normalized);
    setMessage(`已重命名草稿路由为 ${normalized}。`);
  }

  function deletePage() {
    if (!current || route === "/") {
      setMessage("首页不可删除。");
      return;
    }
    if (!window.confirm(`确认将页面 ${route} 标记为删除？保存草稿后生效，历史版本仍保留。`)) return;
    setPages((prev) => {
      const next = { ...prev };
      delete next[route];
      return next;
    });
    setRoute(Object.keys(pages).find((item) => item !== route) || "/");
    setMessage(`已从草稿移除 ${route}，保存后生效。`);
  }

  async function uploadMedia(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    setUploading(true);
    setMediaMessage("正在上传并校验图片…");
    const response = await fetch(`/api/admin/sites/${siteId}/media`, {
      method: "POST",
      headers: { "X-CSRF-Token": csrfToken },
      body: data,
    });
    let payload: { detail?: string; assetId?: string } = {};
    try {
      payload = await response.json();
    } catch {
      payload = {};
    }
    setUploading(false);
    if (!response.ok) {
      setMediaMessage(payload.detail || "上传失败");
      return;
    }
    setMediaMessage(`素材 ${payload.assetId} 已上传，状态为待审核；未批准前不会进入公开页面。`);
    form.reset();
    await loadMedia();
  }

  async function approveMedia(assetId: string) {
    const response = await fetch(`/api/admin/sites/${siteId}/media/${assetId}/approve`, {
      method: "POST",
      headers: { "X-CSRF-Token": csrfToken },
    });
    const payload = await response.json();
    setMediaMessage(response.ok ? `已批准素材 ${assetId}` : payload.detail || "批准失败");
    if (response.ok) await loadMedia();
  }

  if (loading) return <p>正在加载已有草稿…</p>;
  if (!current) {
    return (
      <div className="stack cms-empty">
        <label>
          语言
          <select
            value={locale}
            onChange={(event) => {
              if (!confirmDiscard()) return;
              setLocale(event.target.value);
            }}
          >
            {(data?.locales || ["zh-CN", "en-US"]).map((item) => (
              <option key={item} value={item}>{item}</option>
            ))}
          </select>
        </label>
        <p>当前语言或路由没有可编辑页面。可切换语言，或从默认语言复制后另存草稿。</p>
        {canEdit && data?.defaultLocale && data.defaultLocale !== locale ? (
          <button
            type="button"
            onClick={async () => {
              const response = await fetch(`/api/admin/sites/${siteId}/revisions?locale=${encodeURIComponent(data.defaultLocale || "zh-CN")}`);
              if (!response.ok) return;
              const payload = (await response.json()) as RevisionPayload;
              const source = withStableIds(payload.draft?.pages || payload.published?.pages || {});
              const sourceConfig = readConfig(payload.draft || payload.published, config);
              setPages(source);
              setBaseline("");
              setConfig(sourceConfig);
              setConfigBaseline(JSON.stringify(sourceConfig));
              setRoute(Object.keys(source).find((item) => item === "/") || Object.keys(source)[0] || "/");
              setMessage(`已从 ${data.defaultLocale} 复制 ${Object.keys(source).length} 个页面到编辑器，保存后创建 ${locale} 草稿。`);
            }}
          >
            从 {data.defaultLocale} 复制页面到编辑器
          </button>
        ) : null}
        <p role="status">{message}</p>
      </div>
    );
  }

  const previewRevision = data?.draft?.revision || data?.published?.revision || "";
  const previewHref = `/admin/preview?siteId=${siteId}&locale=${locale}&route=${encodeURIComponent(route)}&revision=${previewRevision}&_=${previewNonce}`;

  return (
    <div className="cms-workbench">
      <div className="cms-toolbar">
        <div className="cms-toolbar-title">
          <strong>{siteId}</strong>
          <span className={`cms-state ${editableDraft?.state || "published"}`}>{editableDraft?.state || (data?.published ? "published" : "draft")}</span>
          {dirty ? <span className="cms-dirty">● 未保存</span> : <span className="cms-clean">已同步</span>}
        </div>
        <label className="cms-inline-field">
          语言
          <select
            value={locale}
            onChange={(event) => {
              if (!confirmDiscard()) return;
              setLocale(event.target.value);
            }}
          >
            {(data?.locales || ["zh-CN", "en-US"]).map((item) => (
              <option key={item} value={item}>{item}</option>
            ))}
          </select>
        </label>
        <a className="cms-link" href={previewHref} target="_blank" rel="noreferrer">打开鉴权预览</a>
        {canEdit && editableDraft?.state !== "in_review" ? (
          <>
            <button className="btn cms-save" type="button" onClick={() => void saveDraft()}>保存草稿</button>
            <button className="cms-secondary" type="button" onClick={() => void submitReview()}>提交审核</button>
          </>
        ) : null}
        {canPublish ? (
          <>
            <button className="cms-secondary" type="button" onClick={() => void publish()}>发布已审核版本</button>
            <button className="cms-secondary" type="button" onClick={() => void reject()}>退回草稿</button>
          </>
        ) : null}
      </div>

      <p className="cms-status" role="status">{message}</p>
      {data?.draft?.reviewNote ? <p className="banner">上次退回：{data.draft.reviewNote}</p> : null}
      {data?.draft?.state === "in_review" ? <p className="banner">当前语言正在审核，退回前不能改写该版本。</p> : null}
      {!data?.draft && data?.published ? <p className="banner">当前没有草稿，编辑器已按已发布版本初始化。保存后会创建新草稿。</p> : null}
      {conflict ? (
        <div className="banner cms-conflict">
          <p>服务器当前页面标题：{serverPages[route]?.seo.title || "无"}（本地未保存修改已保留）</p>
          <button type="button" onClick={() => void reload(locale)}>重新加载服务器版本</button>
        </div>
      ) : null}

      <div className="cms-mobile-steps" role="tablist" aria-label="手机编辑步骤">
        <button type="button" className={mobileStep === "pages" ? "active" : undefined} onClick={() => setMobileStep("pages")}>站点页面</button>
        <button type="button" className={mobileStep === "preview" ? "active" : undefined} onClick={() => setMobileStep("preview")}>预览审核</button>
        <button type="button" className={mobileStep === "props" ? "active" : undefined} onClick={() => setMobileStep("props")}>属性</button>
      </div>
      <div className={`cms-columns mobile-step-${mobileStep}`}>
        <aside className="cms-panel cms-left" aria-label="页面与素材">
          <div className="cms-panel-head">
            <h2>页面</h2>
            <span className="muted">{routes.length} 页</span>
          </div>
          <input
            className="cms-search"
            type="search"
            placeholder="搜索路由或类型"
            aria-label="搜索页面"
            value={pageSearch}
            onChange={(event) => setPageSearch(event.target.value)}
          />
          {canEdit && editableDraft?.state !== "in_review" ? (
            <div className="cms-button-row">
              <button type="button" onClick={createPage}>新建页面</button>
              <button type="button" onClick={duplicatePage}>复制</button>
              <button type="button" onClick={renamePage}>重命名</button>
              <button type="button" onClick={deletePage}>删除</button>
            </div>
          ) : null}
          <ul className="cms-page-tree">
            {filteredRoutes.map((item) => (
              <li key={item}>
                <button
                  type="button"
                  className={item === route ? "active" : undefined}
                  onClick={() => {
                    if (!confirmDiscard()) return;
                    setRoute(item);
                  }}
                >
                  <span>{item}</span>
                  <small>{pageRouteMeta(item)}</small>
                </button>
              </li>
            ))}
          </ul>
          <div className="cms-panel-head cms-media-head">
            <h2>素材库</h2>
            <span className="muted">{media.length} 项</span>
          </div>
          {canEdit ? (
            <form className="cms-upload" onSubmit={uploadMedia}>
              <label>
                选择图片（PNG / JPEG / WebP，≤5MB）
                <input ref={fileRef} type="file" name="file" accept="image/png,image/jpeg,image/webp" required />
              </label>
              <label>
                替代文本 alt
                <input name="alt" maxLength={200} placeholder="描述图片内容" />
              </label>
              <label>
                来源说明
                <input name="source" maxLength={200} placeholder="自有/授权/生成说明" />
              </label>
              <button type="submit" disabled={uploading}>{uploading ? "上传中…" : "上传素材"}</button>
            </form>
          ) : null}
          <p className="muted" role="status">{mediaMessage}</p>
          <ul className="cms-media-list">
            {media.map((item) => (
              <li key={item.assetId}>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={item.previewUrl} alt={item.alt || item.filename} width={72} height={54} loading="lazy" />
                <div>
                  <strong>{item.assetId}</strong>
                  <small>{item.width}×{item.height} · 引用 {item.references}</small>
                  <span className={`cms-approval ${item.approvalState}`}>{item.approvalState === "approved" ? "已批准" : "待审核"}</span>
                  {canPublish && item.approvalState !== "approved" ? (
                    <button type="button" onClick={() => void approveMedia(item.assetId)}>批准</button>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        </aside>

        <section className="cms-panel cms-center" aria-label="页面预览">
          <div className="cms-preview-toolbar">
            <h2>页面预览</h2>
            <div className="cms-viewport-switch" role="group" aria-label="预览宽度">
              <button type="button" className={previewWidth === "desktop" ? "active" : undefined} onClick={() => setPreviewWidth("desktop")}>桌面 1440</button>
              <button type="button" className={previewWidth === "tablet" ? "active" : undefined} onClick={() => setPreviewWidth("tablet")}>平板 768</button>
              <button type="button" className={previewWidth === "mobile" ? "active" : undefined} onClick={() => setPreviewWidth("mobile")}>手机 390</button>
              <button type="button" onClick={() => setPreviewNonce((value) => value + 1)}>刷新</button>
            </div>
          </div>
          <p className="muted cms-preview-note">草稿预览不会对匿名访客公开；保存草稿后预览更新为已保存版本。</p>
          <div className={`cms-preview-frame width-${previewWidth}`}>
            <iframe title="页面草稿预览" src={previewHref} />
          </div>
        </section>

        <aside className="cms-panel cms-right" aria-label="属性编辑">
          {canEdit && editableDraft?.state !== "in_review" ? (
            <form className="cms-props" onSubmit={(event) => void saveDraft(event)}>
              <h2>页面属性</h2>
              <label>SEO 标题<input value={current.seo.title} onChange={(event) => updatePage({ ...current, seo: { ...current.seo, title: event.target.value } })} required /></label>
              <label>SEO 描述<textarea value={current.seo.description} onChange={(event) => updatePage({ ...current, seo: { ...current.seo, description: event.target.value } })} required /></label>

              <details className="cms-config-panel">
                <summary>站点配置（品牌 / 主题 / 导航 / SEO）</summary>
                {canEditSite ? (
                  <div className="cms-config-fields">
                    <label>品牌名称<input value={config.brand} onChange={(event) => setConfig({ ...config, brand: event.target.value })} /></label>
                    <label>
                      主题
                      <select value={config.theme} onChange={(event) => setConfig({ ...config, theme: event.target.value })}>
                        <option value="corporate-blue">corporate-blue 公司蓝</option>
                        <option value="mizhike-blue">mizhike-blue 官网品牌蓝（mizhike.com）</option>
                        <option value="education-blue">education-blue 教育蓝</option>
                        <option value="brand">brand 经典</option>
                        <option value="talent-engineer">talent-engineer 工程师</option>
                        <option value="talent-college">talent-college 院校</option>
                        <option value="talent-youth">talent-youth 青少年</option>
                        <option value="talent-career">talent-career 职业</option>
                        <option value="talent-global">talent-global 国际</option>
                        <option value="talent-enterprise">talent-enterprise 企业</option>
                        <option value="talent-educator">talent-educator 教育者</option>
                      </select>
                    </label>
                    <label>ICP 备案<input value={config.icp} onChange={(event) => setConfig({ ...config, icp: event.target.value })} /></label>
                    <label>版权信息<input value={config.copyright} onChange={(event) => setConfig({ ...config, copyright: event.target.value })} /></label>
                    <label>站点默认标题<input value={config.defaultSeo.title} onChange={(event) => setConfig({ ...config, defaultSeo: { ...config.defaultSeo, title: event.target.value } })} /></label>
                    <label>站点默认描述<textarea value={config.defaultSeo.description} onChange={(event) => setConfig({ ...config, defaultSeo: { ...config.defaultSeo, description: event.target.value } })} /></label>
                    <fieldset>
                      <legend>导航</legend>
                      {config.navigation.map((item, index) => (
                        <div className="cms-nav-row" key={`${index}-${item.path}`}>
                          <input aria-label="导航名称" value={item.label} onChange={(event) => {
                            const navigation = config.navigation.slice();
                            navigation[index] = { ...item, label: event.target.value };
                            setConfig({ ...config, navigation });
                          }} />
                          <input aria-label="导航路径" value={item.path} onChange={(event) => {
                            const navigation = config.navigation.slice();
                            navigation[index] = { ...item, path: event.target.value };
                            setConfig({ ...config, navigation });
                          }} />
                          <button type="button" onClick={() => setConfig({ ...config, navigation: config.navigation.filter((_, itemIndex) => itemIndex !== index) })}>移除</button>
                        </div>
                      ))}
                      <button type="button" onClick={() => setConfig({ ...config, navigation: [...config.navigation, { label: "新导航", path: "/" }] })}>新增导航</button>
                    </fieldset>
                  </div>
                ) : <p className="muted">当前角色不能编辑站点配置。</p>}
              </details>

              <h2>内容块（{current.blocks.length}）</h2>
              {current.blocks.map((block, index) => (
                <fieldset className="cms-block" key={block.id || index}>
                  <legend>块 {index + 1} · {block.type}</legend>
                  <div className="cms-block-actions">
                    <label>
                      类型
                      <select value={block.type} onChange={(event) => updateBlock(index, { type: event.target.value })}>
                        {BLOCK_TYPES.map((item) => <option key={item} value={item}>{item}</option>)}
                      </select>
                    </label>
                    <button type="button" disabled={index === 0} onClick={() => {
                      const blocks = current.blocks.slice();
                      [blocks[index - 1], blocks[index]] = [blocks[index], blocks[index - 1]];
                      updatePage({ ...current, blocks });
                    }}>上移</button>
                    <button type="button" disabled={index === current.blocks.length - 1} onClick={() => {
                      const blocks = current.blocks.slice();
                      [blocks[index + 1], blocks[index]] = [blocks[index], blocks[index + 1]];
                      updatePage({ ...current, blocks });
                    }}>下移</button>
                    <button type="button" onClick={() => {
                      const copy = { ...block, id: newId(), items: block.items ? [...block.items] : undefined, actions: block.actions ? [...block.actions] : undefined };
                      const blocks = current.blocks.slice();
                      blocks.splice(index + 1, 0, copy);
                      updatePage({ ...current, blocks });
                    }}>复制</button>
                    <button type="button" onClick={() => {
                      if (!window.confirm("确认删除该内容块？")) return;
                      updatePage({ ...current, blocks: current.blocks.filter((_, itemIndex) => itemIndex !== index) });
                    }}>删除此块</button>
                  </div>
                  {"kicker" in block || block.type === "hero" ? (
                    <label>眉题<input value={block.kicker || ""} onChange={(event) => updateBlock(index, { kicker: event.target.value })} /></label>
                  ) : null}
                  {block.type !== "lead_form" ? (
                    <label>标题<input value={block.title || ""} onChange={(event) => updateBlock(index, { title: event.target.value })} /></label>
                  ) : null}
                  {block.type !== "lead_form" ? (
                    <label>正文<textarea value={block.body || ""} onChange={(event) => updateBlock(index, { body: event.target.value })} /></label>
                  ) : null}
                  {block.type === "hero" || block.type === "feature_split" ? (
                    <label>
                      图片素材
                      <select value={block.assetId || ""} onChange={(event) => updateBlock(index, { assetId: event.target.value || undefined })}>
                        <option value="">无图布局</option>
                        {media.map((item) => <option key={item.assetId} value={item.assetId}>{item.assetId} · {item.approvalState === "approved" ? "已批准" : "待审核"}</option>)}
                      </select>
                    </label>
                  ) : null}
                  {block.type === "hero" ? (
                    <label>
                      Hero 布局
                      <select value={block.variant || "split"} onChange={(event) => updateBlock(index, { variant: event.target.value })}>
                        <option value="split">split 左文右图</option>
                      </select>
                    </label>
                  ) : null}
                  {CARD_TYPES.has(block.type) ? (
                    <label>
                      卡片布局 variant
                      <select value={block.variant || "grid"} onChange={(event) => updateBlock(index, { variant: event.target.value })}>
                        {VARIANTS.map((item) => <option key={item} value={item}>{item}</option>)}
                      </select>
                    </label>
                  ) : null}
                  {block.type === "content_ref" ? (
                    <>
                      <label>实体 ID<input value={block.entityId || ""} onChange={(event) => updateBlock(index, { entityId: event.target.value })} /></label>
                      <label>固定 revision<input type="number" min={1} value={block.revision || 1} onChange={(event) => updateBlock(index, { revision: Number(event.target.value) || 1 })} /></label>
                    </>
                  ) : null}
                  {block.type === "cta" ? (
                    <div className="cms-two">
                      <label>按钮文字<input value={block.label || ""} onChange={(event) => updateBlock(index, { label: event.target.value })} /></label>
                      <label>链接<input value={block.href || ""} onChange={(event) => updateBlock(index, { href: event.target.value })} /></label>
                    </div>
                  ) : null}
                  {block.type === "hero" ? (
                    <div className="cms-actions-editor">
                      <strong>行动按钮（0–2）</strong>
                      {(block.actions || []).map((action, actionIndex) => (
                        <div className="cms-nav-row" key={actionIndex}>
                          <input aria-label="按钮文字" value={action.label} onChange={(event) => {
                            const actions = (block.actions || []).slice();
                            actions[actionIndex] = { ...action, label: event.target.value };
                            updateBlock(index, { actions });
                          }} />
                          <input aria-label="按钮链接" value={action.href} onChange={(event) => {
                            const actions = (block.actions || []).slice();
                            actions[actionIndex] = { ...action, href: event.target.value };
                            updateBlock(index, { actions });
                          }} />
                          <button type="button" onClick={() => updateBlock(index, { actions: (block.actions || []).filter((_, itemIndex) => itemIndex !== actionIndex) })}>移除</button>
                        </div>
                      ))}
                      {(block.actions || []).length < 2 ? (
                        <button type="button" onClick={() => updateBlock(index, { actions: [...(block.actions || []), { label: "了解更多", href: "/contact" }] })}>新增按钮</button>
                      ) : null}
                    </div>
                  ) : null}
                  {CARD_TYPES.has(block.type) || LIST_TYPES.has(block.type) ? (
                    <div className="cms-items-editor">
                      <strong>条目</strong>
                      {(block.items || []).map((item, itemIndex) => (
                        <div className="cms-item-card" key={itemIndex}>
                          <div className="cms-two">
                            <label>条目标题<input value={item.title || ""} onChange={(event) => {
                              const items = (block.items || []).slice();
                              items[itemIndex] = { ...item, title: event.target.value };
                              updateBlock(index, { items });
                            }} /></label>
                            {CARD_TYPES.has(block.type) ? (
                              <label>分类<input value={item.category || ""} onChange={(event) => {
                                const items = (block.items || []).slice();
                                items[itemIndex] = { ...item, category: event.target.value };
                                updateBlock(index, { items });
                              }} /></label>
                            ) : null}
                          </div>
                          <label>条目正文<textarea value={item.body || ""} onChange={(event) => {
                            const items = (block.items || []).slice();
                            items[itemIndex] = { ...item, body: event.target.value };
                            updateBlock(index, { items });
                          }} /></label>
                          {CARD_TYPES.has(block.type) ? (
                            <div className="cms-two">
                              <label>链接<input value={item.href || ""} onChange={(event) => {
                                const items = (block.items || []).slice();
                                items[itemIndex] = { ...item, href: event.target.value };
                                updateBlock(index, { items });
                              }} /></label>
                              <label>状态<input value={item.status || ""} onChange={(event) => {
                                const items = (block.items || []).slice();
                                items[itemIndex] = { ...item, status: event.target.value };
                                updateBlock(index, { items });
                              }} /></label>
                            </div>
                          ) : null}
                          {CARD_TYPES.has(block.type) ? (
                            <div className="cms-two">
                              <label>图片素材
                                <select value={item.assetId || ""} onChange={(event) => {
                                  const items = (block.items || []).slice();
                                  items[itemIndex] = { ...item, assetId: event.target.value || undefined };
                                  updateBlock(index, { items });
                                }}>
                                  <option value="">无图</option>
                                  {media.map((asset) => <option key={asset.assetId} value={asset.assetId}>{asset.assetId}</option>)}
                                </select>
                              </label>
                              <label>产品 ID<input value={item.productId || ""} onChange={(event) => {
                                const items = (block.items || []).slice();
                                items[itemIndex] = { ...item, productId: event.target.value || undefined };
                                updateBlock(index, { items });
                              }} /></label>
                            </div>
                          ) : null}
                          <button type="button" onClick={() => updateBlock(index, { items: (block.items || []).filter((_, i) => i !== itemIndex) })}>删除条目</button>
                        </div>
                      ))}
                      <button type="button" onClick={() => updateBlock(index, { items: [...(block.items || []), { title: "新条目", body: "请编辑" }] })}>新增条目</button>
                    </div>
                  ) : null}
                </fieldset>
              ))}
              <div className="cms-add-block">
                <label>
                  插入模板块
                  <select
                    defaultValue=""
                    onChange={(event) => {
                      if (!event.target.value) return;
                      updatePage({ ...current, blocks: [...current.blocks, templateBlock(event.target.value)] });
                      event.target.value = "";
                    }}
                  >
                    <option value="">选择类型…</option>
                    {BLOCK_TYPES.map((item) => <option key={item} value={item}>{item}</option>)}
                  </select>
                </label>
              </div>
            </form>
          ) : <p className="muted">当前角色不能编辑草稿，或该版本正在审核。</p>}
        </aside>
      </div>

      <section className="cms-history">
        <h2>历史版本</h2>
        <table className="table">
          <thead><tr><th>版本</th><th>状态</th><th>发布时间</th><th>说明</th><th></th></tr></thead>
          <tbody>
            {(data?.revisions || []).map((item) => (
              <tr key={item.version}>
                <td>{item.version}</td>
                <td>{item.state}</td>
                <td>{item.published_at || "—"}</td>
                <td>{item.review_note || "—"}</td>
                <td>{canPublish && item.state === "published" ? <button type="button" onClick={() => void rollback(item.version)}>回滚到此版本</button> : null}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
