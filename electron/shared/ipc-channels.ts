// Every IPC channel between main and preload. Type-only on the preload side (the sandboxed preload
// cannot require local files), so a typo in either process is a compile error, not a silent no-op.
export const IPC_CHANNELS = [
  'backend-status',
  'macro:alert-clicked',
  'macro:backend-status',
  'macro:data-updated',
  'macro:event-reactions',
  'macro:export-event-analysis',
  'macro:feed',
  'macro:freeze-gold-bias',
  'macro:fx-scorecards',
  'macro:generate-forecast',
  'macro:get-accuracy',
  'macro:get-all-settings',
  'macro:get-analytics',
  'macro:get-calendar',
  'macro:get-data',
  'macro:get-event-research',
  'macro:get-forecast',
  'macro:get-setting',
  'macro:gold-market-data',
  'macro:notify',
  'macro:record-actual',
  'macro:refresh-fred',
  'macro:renderer-log',
  'macro:research-event',
  'macro:save-data',
  'macro:save-setting',
  'macro:technical-analysis',
  'macro:workspace',
] as const;

export type IpcChannel = (typeof IPC_CHANNELS)[number];
