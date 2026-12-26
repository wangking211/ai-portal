"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { describeFailure, studio, type Candidate, type CandidateChange, type PreviewPage } from "@/lib/studio";
import { TypedPreview } from "./TypedPreview";

function show(value: unknown): string {
  if (value === undefined || value === null || value === "") return "（空）";
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

function ChangeRow({ change }: { change: CandidateChange }) {
  return (
    <tr>
      <th scope="row">{change.field}</th>
      <td>
        <pre className="studio-diff-value">{show(change.truncated ? change.beforeFull : change.before)}</pre>
      </td>
      <td>
        <pre className="studio-diff-value">{show(change.truncated ? change.afterFull : change.after)}</pre>
      </td>
    </tr>
  );
}

/**
 * Reviewer flow: candidate → private preview → explicit confirmation → publish with the exact digest shown.
 * Cancel never writes. A 409 discards the candidate and requires a fresh review; there is no automatic retry.
 */
export function ReviewPanel({
  csrfToken,
  siteId,
  locale,
  entityId,
  title,
  theme,
  canPublish,
  onPublished,
  onClose,
}: {
  csrfToken: string;
  siteId: string;
  locale: string;
  entityId: string;
  title: string;
  theme: string;
  canPublish: boolean;
  onPublished: (message: string) => void;
  onClose: () => void;
}) {
  const [candidate, setCandidate] = useState<Readonly<Candidate> | null>(null);
  const [handle, setHandle] = useState("");
  const [previewReady, setPreviewReady] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const inFlight = useRef(false);
  const loadSeq = useRef(0);

  const reset = useCallback(() => {
    setCandidate(null);
    setHandle("");
    setPreviewReady(false);
    setConfirmed(false);
  }, []);

  const loadCandidate = useCallback(
    async (signal?: AbortSignal) => {
      const seq = ++loadSeq.current;
      reset();
      const result = await studio.candidate(siteId, entityId, locale, signal);
      if (signal?.aborted || seq !== loadSeq.current) return;
      if (!result.ok) {
        if (!result.aborted) setStatus(describeFailure(result));
        return;
      }
      setCandidate(Object.freeze(result.data));
    },
    [siteId, entityId, locale, reset],
  );

  useEffect(() => {
    const controller = new AbortController();
    setStatus("");
    void loadCandidate(controller.signal);
    return () => controller.abort();
  }, [loadCandidate]);

  const onStale = useCallback(
    (reason: string) => {
      setStatus(`${reason}；已重新读取候选，需要再次确认。`);
      void loadCandidate();
    },
    [loadCandidate],
  );
  const onLoaded = useCallback((page: PreviewPage) => {
    setPreviewReady(Boolean(page.draft));
  }, []);

  async function createPreview() {
    if (!candidate) return;
    setPreviewReady(false);
    setHandle("");
    const result = await studio.createPreview(csrfToken, siteId, entityId, {
      locale,
      revision: candidate.revision,
      bindingVersion: candidate.bindingVersion,
    });
    if (!result.ok) {
      setStatus(result.status === 409 ? "候选已变化，已重新读取，请重新审核" : describeFailure(result));
      if (result.status === 409) void loadCandidate();
      return;
    }
    setHandle(result.data.handle);
  }

  async function publish() {
    if (!candidate || !confirmed || !previewReady || inFlight.current) return;
    const frozen = candidate;
    inFlight.current = true;
    setBusy(true);
    try {
      const result = await studio.publish(csrfToken, siteId, frozen);
      if (result.ok) {
        reset();
        onPublished(`已发布到 ${siteId} · ${locale}，摘要 ${frozen.candidateDigest.slice(0, 19)}…`);
        return;
      }
      if (result.status === 409) {
        setStatus(`候选已变化（${result.detail}），未发布。已重新读取候选，请重新预览并确认。`);
        await loadCandidate();
        return;
      }
      if (result.status === 403 || result.status === 404) reset();
      setStatus(describeFailure(result));
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  const snapshot = candidate?.snapshot;
  const warnings: string[] = [];
  if (candidate && !["approved", "published"].includes(candidate.revisionState)) warnings.push(`修订状态为 ${candidate.revisionState}，服务端将拒绝发布`);
  if (candidate && !candidate.currentRelease) warnings.push("本站该语言尚无已发布版本，这是首次发布");
  if (snapshot && !snapshot.visible) warnings.push("绑定为不可见：发布后不会出现在公开列表");

  return (
    <section className="admin-section studio-review" aria-label="发布审核">
      <div className="studio-review-head">
        <h2>发布审核 · {title}</h2>
        <button type="button" onClick={onClose} disabled={busy}>
          取消，不发布
        </button>
      </div>
      {status ? <p role="status">{status}</p> : null}
      {!candidate ? (
        <p role="status">正在读取发布候选…</p>
      ) : (
        <>
          <dl className="studio-candidate">
            <div><dt>站点 / 语言</dt><dd>{candidate.siteId} · {candidate.locale}</dd></div>
            <div><dt>Slug</dt><dd>{snapshot?.slug}</dd></div>
            <div><dt>修订</dt><dd>r{candidate.revision} · {candidate.revisionState}</dd></div>
            <div><dt>可见 / 排序</dt><dd>{snapshot?.visible ? "可见" : "隐藏"} · {snapshot?.ordering}</dd></div>
            <div><dt>媒体</dt><dd>{snapshot?.mediaRefs.length ? snapshot.mediaRefs.join("、") : "无"}</dd></div>
            <div><dt>站点覆盖</dt><dd>{snapshot && Object.keys(snapshot.override).length ? Object.keys(snapshot.override).join("、") : "无"}</dd></div>
            <div><dt>绑定版本</dt><dd>g{candidate.bindingVersion} · 指针 g{candidate.pointerGeneration}</dd></div>
            <div>
              <dt>当前线上</dt>
              <dd>{candidate.currentRelease ? `${candidate.currentRelease.releaseId} · r${candidate.currentRelease.revision}` : "无"}</dd>
            </div>
            <div><dt>候选摘要</dt><dd><code data-testid="candidate-digest">{candidate.candidateDigest}</code></dd></div>
          </dl>
          {warnings.length ? (
            <ul className="studio-warnings">
              {warnings.map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          ) : null}
          <h3>与当前线上版本的完整差异（{candidate.diff.length} 项）</h3>
          {candidate.diff.length ? (
            <div className="admin-table-wrap">
              <table className="table studio-diff">
                <thead>
                  <tr>
                    <th>字段</th>
                    <th>线上</th>
                    <th>候选</th>
                  </tr>
                </thead>
                <tbody>
                  {candidate.diff.map((change) => (
                    <ChangeRow key={change.field} change={change} />
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p>与线上版本无差异。</p>
          )}
          <div className="studio-review-actions">
            <button type="button" className="site-btn" onClick={() => void createPreview()} disabled={busy}>
              {handle ? "重新生成私有预览" : "生成私有预览"}
            </button>
          </div>
          {handle ? <TypedPreview handle={handle} theme={theme} brand={siteId} onStale={onStale} onLoaded={onLoaded} /> : null}
          {canPublish ? (
            <div className="studio-review-confirm">
              <label>
                <input type="checkbox" checked={confirmed} disabled={!previewReady || busy} onChange={(event) => setConfirmed(event.target.checked)} />
                我已核对上述差异与私有预览，确认发布摘要 {candidate.candidateDigest.slice(0, 19)}…
              </label>
              <button type="button" className="site-btn" onClick={() => void publish()} disabled={!confirmed || !previewReady || busy}>
                {busy ? "发布中…" : "确认发布"}
              </button>
              {!previewReady ? <p className="muted">需先生成并查看私有预览。</p> : null}
            </div>
          ) : (
            <p className="muted">当前账号不能发布；服务端同样会拒绝。可将预览交给审核者。</p>
          )}
        </>
      )}
    </section>
  );
}
