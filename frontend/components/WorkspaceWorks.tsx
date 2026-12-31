"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import {
  WORK_CATEGORY_LABELS,
  WORK_SOURCE_FILTER_NOTES,
  WORK_SOURCE_OPTIONS,
  formatWorkTime,
  workCategoryLabel,
  workPermissionLabel,
  workSourceFromProduct,
  workSourceLabel,
  workSourceStatusLabel,
  workSourceTone,
  workStateLabel,
  workStateTone,
} from "@/lib/works";
import type { EligibleWork, WorkListing, WorkspaceSite } from "@/lib/works";

type NoticeTone = "" | "error" | "notice";

const CATEGORY_OPTIONS: [string, string][] = [
  ["software", "软件"],
  ["hardware", "硬件"],
  ["design", "设计"],
  ["research", "研究"],
  ["content", "内容"],
];

function sourceText(status: string): string {
  if (status === "AVAILABLE") return "来源可回源核验";
  if (status === "UNAVAILABLE") return "来源暂不可用，未展示为已核验";
  if (status === "DENIED") return "源授权已撤销或版本失效";
  return workSourceStatusLabel(status);
}

function errorText(status: number, detail: string): string {
  if (status === 401) return "登录会话已失效，请重新登录。";
  if (status === 403) return "无权操作该作品，或未通过安全校验。";
  if (status === 404) return detail === "showcase disabled" ? "作品中心未启用。" : "作品不存在或已被撤回。";
  if (status === 409) return "作品状态或版本已变化，请刷新后重试。";
  if (status === 413) return "请求内容过大。";
  if (status === 422) return "作品信息无效，请检查标题、摘要与分类。";
  if (status === 503) return "作品来源暂不可用，未展示缓存内容；可稍后重试或先撤回不安全作品。";
  return "操作未完成，请稍后重试。";
}

function detailFrom(payload: unknown): string {
  if (!payload || typeof payload !== "object") return "";
  const detail = (payload as { detail?: unknown }).detail;
  return typeof detail === "string" ? detail : "";
}

function featuredFirst(items: WorkListing[]): WorkListing[] {
  return [...items].sort((left, right) => {
    const featuredDiff = Number(Boolean(right.featured)) - Number(Boolean(left.featured));
    if (featuredDiff !== 0) return featuredDiff;
    const orderDiff = Number(left.sortOrder || 0) - Number(right.sortOrder || 0);
    if (orderDiff !== 0) return orderDiff;
    return String(right.publishedAt || right.updatedAt || "").localeCompare(String(left.publishedAt || left.updatedAt || ""));
  });
}

function EditListingForm({
  listing,
  busy,
  onCancel,
  onSave,
  onError,
}: {
  listing: WorkListing;
  busy: boolean;
  onCancel: () => void;
  onSave: (event: FormEvent<HTMLFormElement>, listing: WorkListing) => void;
  onError: (message: string) => void;
}) {
  return (
    <form className="wc-edit-form" onSubmit={(event) => onSave(event, listing)}>
      <label>
        公开标题
        <input name="title" defaultValue={listing.title} required maxLength={120} />
      </label>
      <label>
        公开摘要
        <textarea name="summary" defaultValue={listing.summary} rows={3} maxLength={400} />
      </label>
      <label>
        展示分类
        <select name="category" defaultValue={listing.category}>
          {CATEGORY_OPTIONS.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <p className="wc-fineprint">
        仅修改 Portal 展示信息；来源作品、不可变 revision、digest 与授权校验不由本表单修改。发布后需通过新版本重新审核。
      </p>
      <input type="hidden" name="expectedEditVersion" value={listing.editVersion} />
      <div className="wc-actions">
        <button className="btn" type="submit" disabled={busy}>
          {busy ? "保存中…" : "保存修改"}
        </button>
        <button className="wc-link" type="button" onClick={onCancel} disabled={busy}>
          取消
        </button>
        <button
          className="wc-link"
          type="button"
          onClick={() =>
            onError("来源版本和授权由源系统与发布回源校验共同锁定；如需更新内容，请在 AICourse 产生新 revision 后重新导入。")
          }
        >
          查看锁定说明
        </button>
      </div>
    </form>
  );
}

export function WorkspaceWorks({ csrfToken }: { csrfToken: string }) {
  const [items, setItems] = useState<WorkListing[]>([]);
  const [eligible, setEligible] = useState<EligibleWork[]>([]);
  const [sites, setSites] = useState<WorkspaceSite[]>([]);
  const [sourceStatus, setSourceStatus] = useState("UNAVAILABLE");
  const [eligibleError, setEligibleError] = useState("");
  const [loading, setLoading] = useState(true);
  const [fatal, setFatal] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const [picked, setPicked] = useState("");
  const [editingId, setEditingId] = useState("");
  const [formVersion, setFormVersion] = useState(0);
  const [stateFilter, setStateFilter] = useState("all");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [sourceFilter, setSourceFilter] = useState("all");

  const fail = useCallback((message: string) => {
    setNotice("");
    setError(message);
  }, []);
  const succeed = useCallback((message: string) => {
    setError("");
    setNotice(message);
  }, []);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const response = await fetch("/api/workspace/works", { cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as
        | {
            items?: WorkListing[];
            eligible?: EligibleWork[];
            eligibleError?: string | null;
            sourceStatus?: string;
            sites?: WorkspaceSite[];
            detail?: string;
          }
        | null;
      if (!response.ok) {
        setItems([]);
        setEligible([]);
        setSites([]);
        setFatal(errorText(response.status, detailFrom(payload)));
        return;
      }
      setItems(Array.isArray(payload?.items) ? payload.items : []);
      setEligible(Array.isArray(payload?.eligible) ? payload.eligible : []);
      setSites(Array.isArray(payload?.sites) ? payload.sites : []);
      setSourceStatus(payload?.sourceStatus || "UNAVAILABLE");
      setEligibleError(payload?.eligibleError || "");
      setFatal("");
      setEditingId((current) => (payload?.items?.some((item) => item.listingId === current) ? current : ""));
    } catch {
      setItems([]);
      setEligible([]);
      setSites([]);
      setFatal("网络不可用，无法读取作品中心。");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  const selectedEligible = useMemo(
    () => eligible.find((item) => `${item.ownerProduct}::${item.workId}::${item.revisionId}` === picked) || null,
    [eligible, picked],
  );
  const published = useMemo(() => items.filter((item) => item.state === "published"), [items]);
  const featured = useMemo(() => featuredFirst(published).slice(0, 5), [published]);
  const recent = useMemo(
    () => [...items].sort((left, right) => String(right.updatedAt || "").localeCompare(String(left.updatedAt || ""))).slice(0, 5),
    [items],
  );
  const counts = useMemo(
    () => ({
      all: items.length,
      draft: items.filter((item) => item.state === "draft").length,
      reviewing: items.filter((item) => item.state === "in_review" || item.state === "approved").length,
      published: published.length,
      attention: items.filter((item) => item.state === "draft" || item.state === "rejected").length,
      withdrawn: items.filter((item) => item.state === "withdrawn").length,
    }),
    [items, published.length],
  );
  const filtered = useMemo(
    () =>
      items.filter((item) => {
        if (stateFilter !== "all" && item.state !== stateFilter) return false;
        if (categoryFilter !== "all" && item.category !== categoryFilter) return false;
        if (sourceFilter !== "all" && workSourceFromProduct(item.ownerProduct) !== sourceFilter) return false;
        return true;
      }),
    [items, stateFilter, categoryFilter, sourceFilter],
  );
  const sourceFilterNote = sourceFilter !== "all" && sourceFilter !== "aicourse" ? WORK_SOURCE_FILTER_NOTES[sourceFilter] || "该来源尚未接入。" : "";

  function clearFilters() {
    setStateFilter("all");
    setCategoryFilter("all");
    setSourceFilter("all");
  }

  async function createDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedEligible) {
      fail("请选择一项已授权的源作品。");
      return;
    }
    const form = event.currentTarget;
    const data = new FormData(form);
    if (data.get("confirm") !== "yes") {
      fail("请先确认来源、版本、权限和可用性。");
      return;
    }
    setBusy("create");
    try {
      const response = await fetch("/api/workspace/works", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify({
          siteId: String(data.get("siteId") || ""),
          ownerProduct: selectedEligible.ownerProduct,
          workId: selectedEligible.workId,
          revisionId: selectedEligible.revisionId,
          slug: String(data.get("slug") || ""),
          title: String(data.get("title") || ""),
          summary: String(data.get("summary") || ""),
        }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        fail(errorText(response.status, detailFrom(payload)));
        return;
      }
      form.reset();
      setPicked("");
      setFormVersion((value) => value + 1);
      succeed("展示草稿已创建。请核对信息后提交审核；发布前仍会回源核验 revision、digest 与授权。");
      await reload();
    } catch {
      fail("网络不可用，未创建草稿。");
    } finally {
      setBusy("");
    }
  }

  async function act(listing: WorkListing, action: "submit" | "withdraw") {
    setBusy(`${action}-${listing.listingId}`);
    try {
      const response = await fetch(`/api/workspace/works/${encodeURIComponent(listing.listingId)}/${action}`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify({ expectedEditVersion: listing.editVersion }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        fail(errorText(response.status, detailFrom(payload)));
        return;
      }
      succeed(action === "submit" ? "已提交审核，等待运营审核与发布。" : "作品已撤回；公开入口、个人主页、机构展厅、sitemap 与预览将不可访问。");
      await reload();
    } catch {
      fail("网络不可用，操作未完成。");
    } finally {
      setBusy("");
    }
  }

  async function saveEdit(event: FormEvent<HTMLFormElement>, listing: WorkListing) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setBusy(`edit-${listing.listingId}`);
    try {
      const response = await fetch(`/api/workspace/works/${encodeURIComponent(listing.listingId)}`, {
        method: "PATCH",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify({
          expectedEditVersion: Number(data.get("expectedEditVersion") || listing.editVersion),
          title: String(data.get("title") || ""),
          summary: String(data.get("summary") || ""),
          category: String(data.get("category") || listing.category),
        }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        fail(errorText(response.status, detailFrom(payload)));
        return;
      }
      setEditingId("");
      succeed("展示信息已更新，提交审核前可继续修改。");
      await reload();
    } catch {
      fail("网络不可用，修改未保存。");
    } finally {
      setBusy("");
    }
  }

  if (fatal) {
    return (
      <section className="ws-section">
        <div className="ws-empty wc-fatal" role="alert">
          <h2>作品中心暂不可用</h2>
          <p>{fatal}</p>
          <div className="wc-actions">
            <button className="btn" type="button" onClick={() => void reload()}>
              重试
            </button>
            <a href="/workspace/growth">返回我的成长</a>
            <a href="/workspace">返回工作台</a>
          </div>
          <p className="wc-fineprint">
            关闭 AI_PORTAL_SHOWCASE_ENABLED 或来源不可用时，作品中心不会展示缓存作品，也不会绕过源授权、年龄与团队授权检查。
          </p>
        </div>
      </section>
    );
  }

  return (
    <div className="wc-shell">
      <section className="wc-toolbar" aria-label="作品中心操作">
        <a className="btn" href="#works-list">
          我的作品
        </a>
        <a className="btn btn-secondary" href="#import-work">
          创建作品
        </a>
        <a className="wc-link" href="#import-work">
          导入课程成果
        </a>
        <a className="wc-link" href="/workspace/growth">
          返回我的成长
        </a>
      </section>

      {error ? (
        <p className="wc-alert" role="alert">
          {error}
        </p>
      ) : null}
      {notice ? (
        <p className="wc-notice" role="status">
          {notice}
        </p>
      ) : null}

      <section className="wc-summary" aria-label="作品状态摘要">
        <article className="wc-stat">
          <span>全部作品</span>
          <strong>{counts.all}</strong>
        </article>
        <article className="wc-stat">
          <span>草稿</span>
          <strong>{counts.draft}</strong>
        </article>
        <article className="wc-stat">
          <span>审核中</span>
          <strong>{counts.reviewing}</strong>
        </article>
        <article className="wc-stat">
          <span>已发布</span>
          <strong>{counts.published}</strong>
        </article>
        <article className={`wc-stat ${counts.attention ? "is-attention" : ""}`}>
          <span>待完善</span>
          <strong>{counts.attention}</strong>
        </article>
      </section>

      {!loading && sourceStatus !== "AVAILABLE" ? (
        <p className="wc-alert" role="status">
          {sourceText(sourceStatus)}。当前不会把旧数据当作已核验来源展示；仍可撤回作品。
        </p>
      ) : null}

      <section className="wc-section" aria-labelledby="works-featured-title">
        <div className="wc-section-head">
          <h2 id="works-featured-title">精选作品</h2>
          <span className="ws-muted">最多展示 5 项已发布作品 · 只展示已通过源授权核验的 listing 投影</span>
        </div>
        {loading ? (
          <p className="ws-muted">正在读取精选作品…</p>
        ) : featured.length === 0 ? (
          <div className="wc-empty">
            <p>还没有已发布的代表作品。先提交审核，发布后这里会展示 3–5 项精选。</p>
          </div>
        ) : (
          <div className="wc-card-grid">
            {featured.map((item) => (
              <article className="wc-card" key={item.listingId}>
                <div className="wc-card-head">
                  <h3>{item.title}</h3>
                  <span className={`ws-status ${workStateTone(item.state)}`}>{workStateLabel(item.state)}</span>
                </div>
                <p>{item.summary || "暂无公开摘要。"}</p>
                <p className="wc-meta">
                  {workSourceLabel(workSourceFromProduct(item.ownerProduct))} · {workCategoryLabel(item.category)} · 更新 {formatWorkTime(item.updatedAt)}
                </p>
                {item.sourceStatus === "AVAILABLE" ? (
                  <a className="wc-link" href={`/works/${encodeURIComponent(item.slug)}`}>
                    查看公开页
                  </a>
                ) : (
                  <span className="wc-fineprint">来源当前不可核验，公开页已隐藏。</span>
                )}
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="wc-section" id="import-work" aria-labelledby="works-import-title">
        <div className="wc-section-head">
          <h2 id="works-import-title">导入课程成果 / 创建作品</h2>
          <span className="ws-muted">Portfolio listing only；不复制原始附件、成绩或导师私密评语</span>
        </div>
        <div className="wc-import-layout">
          <form key={formVersion} className="wc-import-form" onSubmit={(event) => void createDraft(event)}>
            <div className="wc-form-grid">
              <label>
                展示站点
                <select name="siteId" required defaultValue={sites[0]?.siteId || "corporate"}>
                  {(sites.length ? sites : [{ siteId: "corporate", slug: "corporate", label: "知习行官网" }]).map((site) => (
                    <option key={site.siteId} value={site.siteId}>
                      {site.label}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                来源
                <select value="aicourse" onChange={() => undefined} aria-label="导入来源">
                  <option value="aicourse">AICourse（唯一已接入来源）</option>
                </select>
              </label>
            </div>
            <label>
              已授权源作品
              <select name="eligible" value={picked} onChange={(event) => setPicked(event.target.value)} required>
                <option value="">{eligible.length ? "选择本人已获授权的成年作品" : "暂无可导入的已授权源作品"}</option>
                {eligible.map((item) => (
                  <option key={`${item.ownerProduct}-${item.workId}-${item.revisionId}`} value={`${item.ownerProduct}::${item.workId}::${item.revisionId}`}>
                    {item.title} · {item.revisionId}
                  </option>
                ))}
              </select>
            </label>
            {eligibleError ? (
              <p className="wc-warn" role="status">
                源作品列表暂不可用，未展示旧缓存。请稍后重试。
              </p>
            ) : null}
            {selectedEligible ? (
              <div className="wc-preview" aria-label="导入前核验预览">
                <strong>导入前核验</strong>
                <dl>
                  <div>
                    <dt>来源</dt>
                    <dd>AICourse / {selectedEligible.ownerProduct}</dd>
                  </div>
                  <div>
                    <dt>作品与版本</dt>
                    <dd>
                      {selectedEligible.workId} / {selectedEligible.revisionId}
                    </dd>
                  </div>
                  <div>
                    <dt>展示用途</dt>
                    <dd>{workPermissionLabel(selectedEligible.permission)}</dd>
                  </div>
                  <div>
                    <dt>授权与可用性</dt>
                    <dd>
                      {selectedEligible.adultVerified ? "成年已验证" : "年龄未通过"} ·{" "}
                      {selectedEligible.teamConsentsComplete ? "团队授权完整" : "团队授权不完整"} ·{" "}
                      {selectedEligible.reviewKind === "teacher_review" ? "导师教学评价" : selectedEligible.reviewKind}
                    </dd>
                  </div>
                </dl>
                <p className="wc-fineprint">确认后仅创建 Portal listing 草稿，不自动发布；审核与发布前会再次回源核验不可变版本与授权。</p>
              </div>
            ) : null}
            <div className="wc-form-grid">
              <label>
                公开 slug
                <input name="slug" required pattern="[a-z0-9-]{1,64}" maxLength={64} placeholder="例如 env-monitor-demo" />
              </label>
              <label>
                公开标题（可选覆盖）
                <input name="title" maxLength={120} placeholder={selectedEligible?.title || "默认使用源作品标题"} />
              </label>
            </div>
            <label>
              公开摘要（可选覆盖）
              <textarea name="summary" rows={3} maxLength={400} placeholder={selectedEligible?.summary || "默认使用源作品摘要"} />
            </label>
            <label className="wc-check">
              <input type="checkbox" name="confirm" value="yes" required disabled={!selectedEligible} />
              <span>我已确认来源、版本、权限和可用性，并同意创建展示 listing 草稿。</span>
            </label>
            <div className="wc-actions">
              <button className="btn" type="submit" disabled={Boolean(busy) || sourceStatus !== "AVAILABLE" || !selectedEligible}>
                {busy === "create" ? "创建中…" : "创建展示草稿"}
              </button>
              <span className="wc-fineprint">
                {sourceStatus !== "AVAILABLE"
                  ? "来源暂不可用，禁止导入。"
                  : eligible.length === 0
                    ? "暂无可导入的已授权源作品；课程作业/实训项目需先在 AICourse 完成授权。"
                    : "仅成年且团队授权完整的已授权成果可导入。"}
              </span>
            </div>
          </form>
          <aside className="wc-import-help">
            <h3>来源接入状态</h3>
            <ul>
              <li>AICourse：{sourceStatus === "AVAILABLE" ? "可回源核验" : "来源不可用"}（当前唯一可导入来源）</li>
              <li>DeepTutor：未接入，不生成替代数据</li>
              <li>Reading Intelligence：未接入</li>
              <li>Content Intelligence：未接入</li>
              <li>外部链接：未接入，不绕过源授权和年龄/团队门禁</li>
            </ul>
            <p className="wc-fineprint">
              作品正文、附件、成绩、私密导师评语和订单不在 Portal 保存。商品、SKU、价格与交易由 Robot / Commerce Hub 负责，作品中心不收款。
            </p>
          </aside>
        </div>
      </section>

      <section className="wc-section" aria-labelledby="works-recent-title">
        <div className="wc-section-head">
          <h2 id="works-recent-title">最近更新</h2>
          <span className="ws-muted">按 Portal listing 更新时间排序</span>
        </div>
        {loading ? (
          <p className="ws-muted">正在读取最近更新…</p>
        ) : recent.length === 0 ? (
          <p className="ws-muted">还没有作品记录。</p>
        ) : (
          <ul className="wc-recent-list">
            {recent.map((item) => (
              <li key={item.listingId}>
                <div>
                  <strong>{item.title}</strong>
                  <span className="ws-muted">
                    {" "}
                    · {workSourceLabel(workSourceFromProduct(item.ownerProduct))} · {formatWorkTime(item.updatedAt)}
                  </span>
                </div>
                <span className={`ws-status ${workStateTone(item.state)}`}>{workStateLabel(item.state)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="wc-section" id="works-list" aria-labelledby="works-list-title">
        <div className="wc-section-head">
          <h2 id="works-list-title">我的作品</h2>
          <span className="ws-muted">唯一的作者管理列表与 API；无第二套作品系统</span>
        </div>
        <div className="wc-filters" role="search" aria-label="作品筛选">
          <label>
            状态
            <select value={stateFilter} onChange={(event) => setStateFilter(event.target.value)}>
              <option value="all">全部状态</option>
              <option value="draft">草稿</option>
              <option value="rejected">待完善（已退回）</option>
              <option value="in_review">审核中</option>
              <option value="approved">待发布</option>
              <option value="published">已发布</option>
              <option value="withdrawn">已撤回</option>
            </select>
          </label>
          <label>
            分类
            <select value={categoryFilter} onChange={(event) => setCategoryFilter(event.target.value)}>
              <option value="all">全部分类</option>
              {Object.entries(WORK_CATEGORY_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label>
            来源
            <select value={sourceFilter} onChange={(event) => setSourceFilter(event.target.value)}>
              {WORK_SOURCE_OPTIONS.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                  {value !== "all" && value !== "aicourse" ? "（未接入）" : ""}
                </option>
              ))}
            </select>
          </label>
          <button className="wc-link" type="button" onClick={clearFilters}>
            清空筛选
          </button>
        </div>
        {sourceFilterNote ? (
          <p className="wc-warn" role="status">
            {sourceFilterNote}
          </p>
        ) : null}
        {loading ? (
          <p className="ws-muted">正在读取作品中心…</p>
        ) : items.length === 0 ? (
          <div className="wc-empty">
            <h3>还没有作品</h3>
            <p>从 AICourse 课程作业或实训项目导入已授权成果，先创建展示草稿，再提交审核与发布。</p>
            <a className="btn" href="#import-work">
              从课程作业 / 实训项目导入
            </a>
          </div>
        ) : filtered.length === 0 ? (
          <div className="wc-empty">
            <p>{sourceFilterNote || "没有符合当前筛选条件的作品。"}</p>
            <button className="btn" type="button" onClick={clearFilters}>
              清空筛选
            </button>
          </div>
        ) : (
          <ul className="wc-work-list">
            {filtered.map((item) => {
              const source = workSourceFromProduct(item.ownerProduct);
              const editable = item.state === "draft" || item.state === "rejected";
              const canSubmit = editable;
              const canWithdraw = item.state !== "withdrawn";
              const busyHere = busy.endsWith(`-${item.listingId}`);
              return (
                <li className="wc-work-item" key={item.listingId} data-state={item.state} data-slug={item.slug}>
                  <div className="wc-card-head">
                    <div>
                      <h3>{item.title}</h3>
                      <p className="wc-meta">
                        {workSourceLabel(source)} · {workCategoryLabel(item.category)} · revision {item.revisionId} · /works/{item.slug}
                      </p>
                    </div>
                    <div className="wc-badges">
                      <span className={`ws-status ${workStateTone(item.state)}`}>{workStateLabel(item.state)}</span>
                      <span className={`ws-status ${workSourceTone(item.sourceStatus)}`}>{workSourceStatusLabel(item.sourceStatus)}</span>
                    </div>
                  </div>
                  <p>{item.summary || "暂无公开摘要。"}</p>
                  <p className="wc-meta">
                    更新 {formatWorkTime(item.updatedAt)} · 版本 v{item.editVersion}
                    {item.reviewNote ? ` · 审阅意见：${item.reviewNote}` : ""}
                  </p>
                  {item.sourceStatus === "DENIED" ? (
                    <p className="wc-warn" role="alert">
                      源授权已撤销或 revision/digest 不匹配：公开入口已隐藏，请撤回或等待来源重新授权。
                    </p>
                  ) : null}
                  {editingId === item.listingId && editable ? (
                    <EditListingForm
                      listing={item}
                      busy={Boolean(busy)}
                      onCancel={() => setEditingId("")}
                      onSave={saveEdit}
                      onError={fail}
                    />
                  ) : (
                    <div className="wc-actions">
                      {editable ? (
                        <button className="btn btn-secondary" type="button" disabled={Boolean(busy)} onClick={() => setEditingId(item.listingId)}>
                          编辑信息
                        </button>
                      ) : null}
                      {canSubmit ? (
                        <button className="btn" type="button" disabled={Boolean(busy)} onClick={() => void act(item, "submit")}>
                          {busyHere && busy.startsWith("submit-") ? "提交中…" : "提交审核"}
                        </button>
                      ) : null}
                      {item.state === "published" && item.sourceStatus === "AVAILABLE" ? (
                        <a className="wc-link" href={`/works/${encodeURIComponent(item.slug)}`}>
                          查看公开页
                        </a>
                      ) : null}
                      {canWithdraw ? (
                        <button className="wc-link danger" type="button" disabled={Boolean(busy)} onClick={() => void act(item, "withdraw")}>
                          撤回
                        </button>
                      ) : (
                        <span className="wc-fineprint">已撤回，旧版本不可恢复；新版本需重新导入并审核。</span>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
