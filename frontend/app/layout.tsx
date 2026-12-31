import type { Metadata } from "next";
import "./globals.css";
import "./lead-form.css";
import "./site-brand.css";

export const metadata: Metadata = {
  title: "知习行",
  description: "知习行公开站点与工作台入口",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
