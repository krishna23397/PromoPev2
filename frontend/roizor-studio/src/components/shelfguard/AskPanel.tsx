/*
 * Ask ShelfGuard as a slide-over: the same assistant as its page (Chat.tsx), opened from the top bar over whatever page
 * is on screen, so a question never takes you away from the line you are looking at. Ask and Inspect share their
 * conversations with the full pages for the whole visit.
 *
 * A modal <dialog>: it sits in the top layer, keeps the focus inside, closes on Escape or a press on the dimmed page,
 * and gives the focus back to the button that opened it.
 */
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Icon } from "@/components/studio/Icon";
import { ArrowRightIcon, MessageCircleQuestionIcon, XIcon } from "@/lib/icons";
import { navigate } from "@/lib/router";
import { sectionPath } from "@/lib/shelfguard";
import { ChatView } from "./Chat";

type Mode = "ask" | "inspect";

export function AskPanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [mode, setMode] = useState<Mode>("ask");

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      className="sg-ask"
      aria-labelledby="sg-ask-title"
      onClose={onClose}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      // A press on the dimmed page (the dialog's own box outside the panel) closes it
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
    >
      <div className="sg-ask__panel">
        <header className="sg-ask__head">
          <span className="label-row">
            <span className="sg-ask__tile" aria-hidden>
              <Icon icon={MessageCircleQuestionIcon} size={16} />
            </span>
            <h2 id="sg-ask-title">{mode === "ask" ? "Ask ShelfGuard" : "Inspect ShelfGuard"}</h2>
          </span>
          <span className="label-row">
            <SegmentedControl<Mode>
              size="sm"
              aria-label="What to ask about"
              value={mode}
              onChange={setMode}
              options={[
                { value: "ask", label: "The business" },
                { value: "inspect", label: "How it works" },
              ]}
            />
            <IconButton variant="ghost" size="sm" icon={XIcon} label="Close" onClick={onClose} />
          </span>
        </header>
        {open && <ChatView key={mode} mode={mode} />}
        <footer className="sg-ask__foot">
          <Button
            variant="ghost"
            size="sm"
            icon={<Icon icon={ArrowRightIcon} />}
            onClick={() => {
              onClose();
              navigate(sectionPath(mode));
            }}
          >
            Open as a full page
          </Button>
        </footer>
      </div>
    </dialog>
  );
}
