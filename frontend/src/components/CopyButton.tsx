import { useState } from 'react';
import { useT } from '../i18n';

/** Copies text (coordinates) for a dispatcher to paste into a message or a navigation app. */
export function CopyButton({ text }: { text: string }) {
  const t = useT();
  const [done, setDone] = useState(false);
  const copy = () =>
    navigator.clipboard?.writeText(text).then(() => {
      setDone(true);
      setTimeout(() => setDone(false), 1500);
    });
  return (
    <button className="btn" onClick={copy} aria-live="polite">
      {done ? t.device.copied : t.device.copy}
    </button>
  );
}
