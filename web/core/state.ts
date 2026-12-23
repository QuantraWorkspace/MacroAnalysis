const groups = ['Growth', 'Inflation', 'Employment', 'Monetary conditions'];

const state = {
  view: 'calendar',
  theme: 'dark',
  group: 'All indicators',
  selected: 'cpi',
  cutoff: (typeof DATA !== 'undefined' && DATA.latest) ? DATA.latest.slice(0, 7) : '2026-08',
  history: 'all',
  years: '5',
  obsSearch: '',
  obsSortCol: 'name',
  obsSortAsc: true,
  scorecardSearch: '',
  scorecardGroup: 'all',
  calPeriod: 'today',
  calCurrency: 'all',
  calImpact: 'med-high',
  calUpcomingOnly: false,
  calReleasedOnly: false,
  calSearch: '',
  simGrowth: 0,
  simInfl: 0,
  simActive: false,
  playbookRegime: 'actual',
  exoSpreadShift: 0
};

const service = {
  connected: false,
  keyConfigured: false,
  csrf: '',
  model: '',
  busy: false,
  forecast: null as any
};

const terminalInsights: { gold: any; technical: any; goldError: string } = { gold: null, technical: null, goldError: '' };

export { groups, service, state, terminalInsights };
