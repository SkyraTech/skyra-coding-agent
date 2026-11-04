import { useEffect, useRef, type ReactNode } from "react";

/** Shared native focus trap with restoration after conditional React unmount. */
export default function Modal({
  titleId,
  close,
  children,
  className = "",
}: {
  titleId: string;
  close: () => void;
  children: ReactNode;
  className?: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null),
    opener = useRef(document.activeElement);
  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    node?.querySelector<HTMLElement>("[data-initial-focus]")?.focus();
    return () => {
      node?.close();
      queueMicrotask(() => {
        if (
          document.activeElement === document.body &&
          opener.current instanceof HTMLElement &&
          opener.current.isConnected
        )
          opener.current.focus();
      });
    };
  }, []);
  return (
    <dialog
      ref={dialog}
      className={`settings-dialog ${className}`}
      aria-labelledby={titleId}
      onCancel={close}
    >
      {children}
    </dialog>
  );
}
