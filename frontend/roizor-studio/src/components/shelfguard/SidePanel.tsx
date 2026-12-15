/*
 * A side panel: one line's detail, opened from the right over a full-width list.
 *
 * Not modal: the list behind stays live, so a press on another row swaps the panel's content in place (no close and
 * reopen, no slide again). It slides in once when it opens, scrolls on its own, goes back to the top for each new item,
 * steps to the previous or next line with its arrows, and closes on Escape or its close button. It is drawn on
 * document.body, so no scrolling or masked ancestor can clip or repaint it.
 */
import { useEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { IconButton } from "@/components/ui/icon-button";
import { ChevronDownIcon, ChevronUpIcon, XIcon } from "@/lib/icons";

export function SidePanel({
  open,
  onClose,
  title,
  itemKey,
  onPrev,
  onNext,
  position,
  children,
}: {
  open: boolean;
  onClose: () => void;
  /** What the panel holds, for screen readers and its header: "Deduction D010" */
  title: string;
  /** Changes when another item opens: the body goes back to its top */
  itemKey?: string | null;
  onPrev?: () => void;
  onNext?: () => void;
  /** "3 of 40", next to the arrows */
  position?: string;
  children: ReactNode;
}) {
  const body = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLElement>(null);

  useEffect(() => {
    body.current?.scrollTo({ top: 0 });
  }, [itemKey]);

  useEffect(() => {
    if (!open) return;
    const keys = (e: KeyboardEvent) => {
      // Escape closes, unless a popover or a dialog inside the page is handling it
      if (e.key === "Escape" && !e.defaultPrevented && !document.querySelector("dialog[open]")) onClose();
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, [open, onClose]);

  // The focus moves into the panel when it opens (not on every swap, so the list keeps its place for the keyboard)
  useEffect(() => {
    if (open) panel.current?.focus({ preventScroll: true });
  }, [open]);

  if (!open) return null;
  return createPortal(
    <aside ref={panel} className="sg-side" role="dialog" aria-modal="false" aria-label={title} tabIndex={-1}>
      <header className="sg-side__head">
        <span className="sg-side__title">{title}</span>
        <span className="label-row">
          {position && <span className="small muted sg-side__pos">{position}</span>}
          {(onPrev || onNext) && (
            <>
              <IconButton variant="ghost" size="sm" icon={ChevronUpIcon} label="Previous line" disabled={!onPrev} onClick={onPrev} />
              <IconButton variant="ghost" size="sm" icon={ChevronDownIcon} label="Next line" disabled={!onNext} onClick={onNext} />
            </>
          )}
          <IconButton variant="ghost" size="sm" icon={XIcon} label="Close" onClick={onClose} />
        </span>
      </header>
      <div ref={body} className="sg-side__body">
        {children}
      </div>
    </aside>,
    document.body,
  );
}

/** Previous and next in a list, for the panel's arrows */
export function neighbours<R>(rows: R[], key: (r: R) => string, current: string | null) {
  const i = current == null ? -1 : rows.findIndex((r) => key(r) === current);
  return {
    index: i,
    prev: i > 0 ? rows[i - 1] : undefined,
    next: i >= 0 && i < rows.length - 1 ? rows[i + 1] : undefined,
  };
}
