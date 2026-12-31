"use client";

import { FormEvent, useState } from "react";

const WEBSITE_INTERESTS = [
  "企业 AI",
  "教育机构",
  "企业学习与人才",
  "知识与内容",
  "AI 电商/供应链",
  "合作伙伴",
  "其他",
];

function requestId(): string {
  if (typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/**
 * variant="website" is used by the 知习行官网 V1.0 theme (mizhike-blue).
 * It collects the task pack fields (name / organization / interest areas / requirement)
 * and submits them through the existing lead protocol: structured fields are composed
 * into the lead `purpose` text until the lead schema adds dedicated columns.
 * variant="default" keeps the original single-purpose form unchanged.
 */
export function LeadForm({ youthGate = false, variant = "default" }: { youthGate?: boolean; variant?: "default" | "website" }) {
  const website = variant === "website";
  const [result, setResult] = useState("");
  const [receipt, setReceipt] = useState("");
  const [pending, setPending] = useState(false);
  const [idempotencyKey, setIdempotencyKey] = useState(() => requestId());
  const [contactMode, setContactMode] = useState<"email" | "tel">("email");

  function composePurpose(data: FormData): string {
    const rawPurpose = String(data.get("purpose") || "").trim();
    if (!website) return rawPurpose;
    const fullName = String(data.get("fullName") || "").trim();
    const organization = String(data.get("organization") || "").trim();
    const interests = data.getAll("interests").map(String).filter(Boolean);
    return [
      `姓名：${fullName}`,
      organization ? `公司/机构：${organization}` : "",
      interests.length ? `关注方向：${interests.join("、")}` : "",
      `需求说明：${rawPurpose}`,
    ]
      .filter(Boolean)
      .join("\n")
      .slice(0, 500);
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const data = new FormData(event.currentTarget);
    setPending(true);
    try {
      const response = await fetch("/api/public/leads", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": idempotencyKey,
        },
        body: JSON.stringify({
          contact: data.get("contact"),
          purpose: composePurpose(data),
          consent: data.get("consent") === "true",
          guardianConsent: youthGate ? data.get("guardianConsent") === "true" : undefined,
          noticeVersion: "portal-privacy-v1",
        }),
      });
      const payload = await response.json();
      setResult(
        response.ok
          ? `已受理，编号 ${payload.leadId}，转交状态 ${payload.handoffStatus}。撤回凭证仅显示一次，请自行保存。`
          : payload.detail || "提交失败",
      );
      if (response.ok && payload.receiptToken) {
        setReceipt(payload.receiptToken);
        setResult((prev) => `${prev} 撤回凭证：${payload.receiptToken}`);
        setIdempotencyKey(requestId());
      }
    } catch {
      setResult("提交失败");
    } finally {
      setPending(false);
    }
  }

  async function withdraw() {
    if (!receipt) return;
    const response = await fetch("/api/public/leads/withdraw", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ receiptToken: receipt }),
    });
    const payload = await response.json();
    setResult(response.ok ? `已撤回，编号 ${payload.leadId}` : payload.detail || "撤回失败");
  }

  return (
    <form className="lead" aria-label="咨询留资表单" data-variant={variant} method="post" action="/contact" onSubmit={onSubmit}>
      {website ? (
        <>
          <label>
            姓名（必填）
            <input name="fullName" required maxLength={80} autoComplete="name" placeholder="请输入您的姓名" />
          </label>
          <label>
            公司 / 机构（选填）
            <input name="organization" maxLength={80} autoComplete="organization" placeholder="请输入公司或机构名称" />
          </label>
        </>
      ) : null}
      <label>
        {website ? "工作邮箱或电话（必填）" : "联系方式（手机或邮箱）"}
        <input
          name="contact"
          required
          maxLength={200}
          autoComplete="email"
          inputMode={contactMode}
          onChange={(event) => setContactMode(event.currentTarget.value.includes("@") || /[a-zA-Z]/.test(event.currentTarget.value) ? "email" : "tel")}
        />
      </label>
      {website ? (
        <fieldset className="lead-interests">
          <legend>关注方向（可多选）</legend>
          {WEBSITE_INTERESTS.map((item) => (
            <label key={item} className="lead-interest">
              <input type="checkbox" name="interests" value={item} />
              {item}
            </label>
          ))}
        </fieldset>
      ) : null}
      <label>
        {website ? "需求说明（必填）" : "咨询目的"}
        <textarea name="purpose" required maxLength={website ? 240 : 500} />
      </label>
      {youthGate ? (
        <label>
          <input type="checkbox" name="guardianConsent" value="true" required />
          我是家长或学校联系人，不会提交学生身份证件、成绩或健康等敏感信息
        </label>
      ) : null}
      <label>
        <input type="checkbox" name="consent" value="true" required />
        {website
          ? "我已阅读 portal-privacy-v1 告知，并同意为回复本次咨询处理上述姓名、联系方式、公司/机构、关注方向与需求说明"
          : "我已阅读 portal-privacy-v1 告知，并同意按咨询目的处理上述联系方式"}
      </label>
      <button className="btn" type="submit" disabled={pending}>{pending ? "提交中…" : "提交"}</button>
      {receipt ? <button type="button" onClick={withdraw}>撤回本次同意</button> : null}
      <p className="muted" role="status">{result}</p>
    </form>
  );
}
