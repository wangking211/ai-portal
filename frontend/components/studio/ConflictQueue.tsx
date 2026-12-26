"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { describeFailure, studio, type ConflictItem } from "@/lib/studio";

type Resolution = "acknowledge" | "unbind" | "clone_to_site_owner" | "archive_entity";

const KIND_LABEL: Record<string, string> = {
  mixed_scope: "跨租户/组织绑定",
  id_collision: "实体 ID 冲突",
  orphan_binding: "孤立绑定",
  orphan_revision: "孤立修订",
  unapproved_pointer: "未审核的旧发布指针",
};

const ACTIONS: { id: Resolution; label: string; impact: string }[] = [
  { id: "acknowledge", label: "仅确认", impact: "只记录已知悉，内容仍保持隐藏，不恢复公开。" },
  { id: "unbind", label: "解除站点绑定", impact: "撤销该站点的发布快照并删除绑定；公开页立即不可见。" },
  { id: "clone_to_site_owner", label: "复制到站点所有者", impact: "在站点所有者范围内创建草稿副本并重新绑定为草稿；不会自动发布，授权字段需重新审核。" },
  { id: "archive_entity", label: "归档实体", impact: "归档源实体，所有站点均不再公开。" },
];

const SUGGESTION: Record<string, Resolution> = {
  mixed_scope: "clone_to_site_owner",
  orphan_binding: "unbind",
  unapproved_pointer: "unbind",
  id_collision: "acknowledge",
  orphan_revision: "acknowledge",
};

/** Platform-admin worklist. The server enforces platform scope; this view only renders what it returns. */
export function ConflictQueue({ csrfToken }: { csrfToken: string }) {
  const [items, setItems] = useState<ConflictItem[]>([]);
  const [includeResolved, setIncludeResolved] = useState(false);
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState<{ item: ConflictItem; action: (typeof ACTIONS)[number] } | null>(null);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);

  const load = useCallback(async (signal?: AbortSignal) => {
    const result = await studio.conflicts(includeResolved, signal);
    if (signal?.aborted) return;
    if (!result.ok) {
      if (!result.aborted) {
        setItems([]);
        setMessage(result.status === 403 ? "仅平台管理员可处理冲突队列" : describeFailure(result));
      }
      return;
    }
    setMessage("");
    setItems(result.data.items);
  }, [includeResolved]);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  async function resolve() {
    if (!pending || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    try {
      const result = await studio.resolveConflict(csrfToken, pending.item.conflictId, pending.action.id);
      setMessage(result.ok ? `已处理：${pending.action.label}（已写审计）` : result.status === 409 ? "该冲突已被处理或状态已变化" : describeFailure(result));
      setPending(null);
      await load();
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  return (
    <section className="admin-section" aria-label="内容冲突队列">
      <h2>内容冲突队列</h2>
      <p className="muted">迁移隔离出的冲突在处理前不会公开。确认不解禁；复制只生成草稿，必须重新审核发布。</p>
      <label>
        <input type="checkbox" checked={includeResolved} onChange={(event) => setIncludeResolved(event.target.checked)} />
        显示已处理
      </label>
      {message ? <p role="status">{message}</p> : null}
      <div className="admin-table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>类型</th>
              <th>站点</th>
              <th>实体</th>
              <th>状态</th>
              <th>建议</th>
              <th>处置</th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 ? (
              <tr>
                <td colSpan={6}>没有待处理冲突</td>
              </tr>
            ) : null}
            {items.map((item) => (
              <tr key={item.conflictId}>
                <td>
                  {KIND_LABEL[item.kind] || item.kind}
                  <br />
                  <small className="muted">{item.detail}</small>
                </td>
                <td>{item.siteId || "全部站点"}</td>
                <td>
                  <code>{item.entityId}</code>
                </td>
                <td>
                  {item.state}
                  {item.resolution ? ` · ${item.resolution}` : ""}
                  {item.resolvedAt ? ` · ${item.resolvedAt}` : ""}
                </td>
                <td>{ACTIONS.find((action) => action.id === SUGGESTION[item.kind])?.label || "人工判断"}</td>
                <td className="admin-content-actions">
                  {item.state === "resolved"
                    ? "已关闭"
                    : ACTIONS.map((action) => (
                        <button key={action.id} type="button" disabled={busy || (action.id === "acknowledge" && item.state === "acknowledged")} onClick={() => setPending({ item, action })}>
                          {action.label}
                        </button>
                      ))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pending ? (
        <div className="studio-confirm" role="alertdialog" aria-label="确认冲突处置">
          <p>
            <strong>{pending.action.label}</strong> · {pending.item.entityId} @ {pending.item.siteId || "全部站点"}
          </p>
          <p>{pending.action.impact}</p>
          <button type="button" className="site-btn" disabled={busy} onClick={() => void resolve()}>
            确认处置
          </button>
          <button type="button" disabled={busy} onClick={() => setPending(null)}>
            取消
          </button>
        </div>
      ) : null}
    </section>
  );
}
