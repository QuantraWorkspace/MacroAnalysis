const calendarState: { data: any; refreshError: string; renderPending: boolean; offline?: string; tape?: any } = {
  data: null,
  refreshError: '',
  renderPending: false
};
const eventResearchCache = new Map<string, any>();
const activeEventResearch = new Set<string>();

export { activeEventResearch, calendarState, eventResearchCache };
