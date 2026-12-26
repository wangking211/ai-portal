"use client";

import { useEffect, useId, useRef, useState } from "react";
import { localeHref } from "@/lib/localeHref";

type NavItem = { label: string; path: string };

export function SiteMobileNav({
  brand,
  locale,
  navigation,
  mobileNav,
  currentPath,
}: {
  brand: string;
  locale: string;
  navigation: NavItem[];
  mobileNav: NavItem[];
  currentPath: string;
}) {
  const [open, setOpen] = useState(false);
  const drawerId = useId();
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const drawerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const drawer = drawerRef.current;
    const focusable = drawer?.querySelectorAll<HTMLElement>("a, button");
    focusable?.[0]?.focus();
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        buttonRef.current?.focus();
        return;
      }
      if (event.key !== "Tab" || !focusable || focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <>
      <button
        ref={buttonRef}
        className="site-menu-toggle"
        type="button"
        aria-expanded={open}
        aria-controls={drawerId}
        onClick={() => setOpen((value) => !value)}
      >
        {open ? "关闭菜单" : "打开菜单"}
      </button>
      {open ? (
        <div className="site-drawer-backdrop" onClick={() => setOpen(false)}>
          <div
            ref={drawerRef}
            id={drawerId}
            className="site-drawer"
            role="dialog"
            aria-modal="true"
            aria-label={`${brand} 导航`}
            onClick={(event) => event.stopPropagation()}
          >
            <nav aria-label="移动站点导航">
              {navigation.map((item) => (
                <a
                  key={item.path}
                  href={localeHref(item.path, locale)}
                  aria-current={item.path === currentPath ? "page" : undefined}
                  onClick={() => setOpen(false)}
                >
                  {item.label}
                </a>
              ))}
            </nav>
          </div>
        </div>
      ) : null}
      <nav className="site-bottom-nav" aria-label="底部导航">
        {mobileNav.slice(0, 4).map((item) => (
          <a
            key={item.path}
            href={localeHref(item.path, locale)}
            aria-current={item.path === currentPath || (item.path !== "/" && currentPath.startsWith(item.path)) ? "page" : undefined}
          >
            {item.label}
          </a>
        ))}
      </nav>
    </>
  );
}
