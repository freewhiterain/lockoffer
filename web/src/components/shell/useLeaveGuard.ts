"use client";

import { useEffect } from "react";

const beforeLeave = "lockoffer:before-leave";

export function canLeavePage() {
  return window.dispatchEvent(new Event(beforeLeave, { cancelable: true }));
}

function historyIndex() {
  return (window as Window & { navigation?: { currentEntry?: { index: number } } })
    .navigation?.currentEntry?.index;
}

export function useLeaveGuard(when: boolean, message: string) {
  useEffect(() => {
    if (!when) return;
    const from = new URL(location.href);
    const state = history.state;
    const index = historyIndex();
    const samePage = (url: Location | HTMLAnchorElement) =>
      url.pathname === from.pathname && url.search === from.search;
    const confirm = (event: Event) => {
      if (!window.confirm(message)) event.preventDefault();
    };
    const unload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    const click = (event: MouseEvent) => {
      if (
        event.defaultPrevented ||
        event.button !== 0 ||
        event.metaKey || event.ctrlKey || event.shiftKey || event.altKey ||
        !(event.target instanceof Element)
      ) return;
      const link = event.target.closest<HTMLAnchorElement>("a[href]");
      if (
        !link ||
        link.hasAttribute("download") ||
        (link.target && link.target !== "_self") ||
        link.origin !== location.origin ||
        samePage(link)
      ) return;
      if (!canLeavePage()) {
        event.preventDefault();
        event.stopPropagation();
      }
    };
    const traverse = (event: Event) => {
      if (samePage(location) || canLeavePage()) return;
      // popstate fires after the URL changes. Keep the editor mounted before Next handles it.
      event.preventDefault();
      const current = historyIndex();
      if (index !== undefined && current !== undefined && index !== current) {
        history.go(index - current);
      } else {
        history.pushState(state, "", from.href);
      }
    };
    window.addEventListener(beforeLeave, confirm);
    window.addEventListener("beforeunload", unload);
    window.addEventListener("lockoffer:before-traverse", traverse);
    document.addEventListener("click", click, true);
    return () => {
      window.removeEventListener(beforeLeave, confirm);
      window.removeEventListener("beforeunload", unload);
      window.removeEventListener("lockoffer:before-traverse", traverse);
      document.removeEventListener("click", click, true);
    };
  }, [when, message]);
}
