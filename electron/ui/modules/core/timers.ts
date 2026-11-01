// Central interval registry so every poller is cleared on unload.
const handles: ReturnType<typeof setInterval>[] = [];

export function every(fn: () => unknown, ms: number) {
  const handle = setInterval(fn, ms);
  handles.push(handle);
  return handle;
}

export function clearAllTimers() {
  while (handles.length) clearInterval(handles.pop());
}

if (typeof window !== 'undefined') window.addEventListener('beforeunload', clearAllTimers);
