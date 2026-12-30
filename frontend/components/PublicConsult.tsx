"use client";

import { FormEvent, useState } from "react";
import { localeHref } from "@/lib/localeHref";

type ConsultCandidate = {
  entityId: string;
  revision: number;
  title: string;
  reason: string;
  sourceRef: string;
  publicPath: string;
};

type ConsultResult = {
  consultOnly: boolean;
  requiresContact: boolean;
  ruleVersion: string;
  uncertain: boolean;
  message: string;
  candidates: ConsultCandidate[];
  degraded?: boolean;
};

export function PublicConsult({ locale = "zh-CN" }: { locale?: string }) {
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<ConsultResult | null>(null);
  const [error, setError] = useState("");

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const data = new FormData(event.currentTarget);
    const body: Record<string, string | number> = {
      goal: String(data.get("goal") || ""),
      audience: String(data.get("audience") || ""),
      prerequisite: String(data.get("prerequisite") || ""),
    };
    const hours = String(data.get("availableHours") || "").trim();
    if (hours) body.availableHours = Number(hours);
    setPending(true);
    setError("");
    try {
      const response = await fetch("/api/public/consult/recommendations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const payload = await response.json();
      if (!response.ok) {
        setResult(null);
        setError(payload.detail || "推荐暂不可用，请直接提交咨询。");
        return;
      }
      setResult(payload as ConsultResult);
    } catch {
      setResult(null);
      setError("推荐暂不可用，请直接提交咨询。");
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="site-wrap" aria-labelledby="public-consult-title">
      <div className="card">
        <h2 id="public-consult-title">先看看适合的方向（仅咨询）</h2>
        <p className="muted">
          无需留下联系方式。仅根据目标、基础和可投入时间，从本站已发布内容中做确定性匹配；不承诺费用、班期、录取、签证或就业。
        </p>
        <form className="consult-form" aria-label="公开咨询匹配表单" onSubmit={onSubmit}>
          <label>
            学习或咨询目标
            <input name="goal" required maxLength={120} placeholder="例如：AI 数据分析" />
          </label>
          <label>
            当前基础（可选）
            <input name="prerequisite" maxLength={80} placeholder="例如：零基础" />
          </label>
          <label>
            适合人群（可选）
            <input name="audience" maxLength={80} placeholder="例如：转岗学习者" />
          </label>
          <label>
            每周可投入时间（可选）
            <input name="availableHours" type="number" min="1" max="200" step="1" inputMode="numeric" />
          </label>
          <button className="btn" type="submit" disabled={pending}>
            {pending ? "匹配中…" : "查看已发布候选"}
          </button>
          <p className="muted" role="status" aria-label="推荐匹配状态">{error}</p>
        </form>
        {result ? (
          <div aria-live="polite">
            <p className="muted">{result.message}</p>
            <p className="muted">规则版本：{result.ruleVersion} · 仅咨询，不构成报名或录取承诺</p>
            {result.candidates.length ? (
              <ul>
                {result.candidates.map((candidate) => (
                  <li key={`${candidate.entityId}-${candidate.revision}`}>
                    <a href={localeHref(candidate.publicPath, locale)}>{candidate.title}</a>
                    <span className="muted">
                      {" "}
                      · 版本 {candidate.revision} · 来源 {candidate.sourceRef} · {candidate.reason}
                    </span>
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}
