"use client";

import { FormEvent, useState } from "react";

export function LeadForm() {
  const [result, setResult] = useState("");

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const response = await fetch("/api/public/leads", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": crypto.randomUUID(),
      },
      body: JSON.stringify({
        contact: data.get("contact"),
        purpose: data.get("purpose"),
        consent: data.get("consent") === "true",
      }),
    });
    const payload = await response.json();
    setResult(response.ok ? `已受理，编号 ${payload.leadId}，转交状态 ${payload.handoffStatus}` : payload.detail || "提交失败");
  }

  return (
    <form className="lead" method="post" action="/contact" onSubmit={onSubmit}>
      <label>
        联系方式（手机或邮箱）
        <input name="contact" required maxLength={200} autoComplete="email" />
      </label>
      <label>
        咨询目的
        <textarea name="purpose" required maxLength={500} />
      </label>
      <label>
        <input type="checkbox" name="consent" value="true" required />
        我同意按咨询目的处理上述联系方式
      </label>
      <button className="btn" type="submit">提交</button>
      <p className="muted" role="status">{result}</p>
    </form>
  );
}
