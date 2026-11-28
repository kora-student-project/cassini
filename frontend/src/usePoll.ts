import { useEffect, useState } from 'react';

export interface Polled<T> {
  data: T | null;
  error: Error | null;
  updatedAt: Date | null;
}

// Last good result per key, kept for the whole session so switching pages never blanks the data.
const cache = new Map<string, Polled<unknown>>();
const empty = { data: null, error: null, updatedAt: null };

/** Calls `fn` now and every `ms`; keeps the last good data when a request fails. */
export function usePoll<T>(fn: () => Promise<T>, ms: number, key: string): Polled<T> {
  const [state, setState] = useState<Polled<T>>(() => (cache.get(key) as Polled<T>) ?? empty);

  useEffect(() => {
    let alive = true;
    setState((cache.get(key) as Polled<T>) ?? empty);
    const update = (next: (s: Polled<T>) => Polled<T>) => {
      if (!alive) return;
      const value = next((cache.get(key) as Polled<T>) ?? empty);
      cache.set(key, value);
      setState(value);
    };
    const run = () => {
      if (document.hidden) return; // no polling from a background tab; it refreshes when shown again
      fn().then(
        (data) => update(() => ({ data, error: null, updatedAt: new Date() })),
        (error: Error) => update((s) => ({ ...s, error })),
      );
    };
    run();
    const t = setInterval(run, ms);
    document.addEventListener('visibilitychange', run);
    return () => {
      alive = false;
      clearInterval(t);
      document.removeEventListener('visibilitychange', run);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, ms]);

  return state;
}
