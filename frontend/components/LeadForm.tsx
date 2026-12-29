"use client";

import { FormEvent, useState } from "react";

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

export function LeadForm({ youthGate = false }: { youthGate?: boolean }) {
  const [result, setResult] = useState("");
  const [receipt, setReceipt] = useState("");
  const [pending, setPending] = useState(false);
  const [idempotencyKey, setIdempotencyKey] = useState(() => requestId());
  const [contactMode, setContactMode] = useState<"email" | "tel">("email");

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
          purpose: data.get("purpose"),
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
    <form className="lead" aria-label="咨询留资表单" method="post" action="/contact" onSubmit={onSubmit}>
      <label>
        联系方式（手机或邮箱）
        <input
          name="contact"
          required
          maxLength={200}
          autoComplete="email"
          inputMode={contactMode}
          onChange={(event) => setContactMode(event.currentTarget.value.includes("@") || /[a-zA-Z]/.test(event.currentTarget.value) ? "email" : "tel")}
        />
      </label>
      <label>
        咨询目的
        <textarea name="purpose" required maxLength={500} />
      </label>
      {youthGate ? (
        <label>
          <input type="checkbox" name="guardianConsent" value="true" required />
          我是家长或学校联系人，不会提交学生身份证件、成绩或健康等敏感信息
        </label>
      ) : null}
      <label>
        <input type="checkbox" name="consent" value="true" required />
        我已阅读 portal-privacy-v1 告知，并同意按咨询目的处理上述联系方式
      </label>
      <button className="btn" type="submit" disabled={pending}>{pending ? "提交中…" : "提交"}</button>
      {receipt ? <button type="button" onClick={withdraw}>撤回本次同意</button> : null}
      <p className="muted" role="status">{result}</p>
    </form>
  );
}
