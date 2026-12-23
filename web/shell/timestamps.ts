import { calendarState } from '../features/calendar/state';
import { $ } from '../core/dom';
import { formatTimestamp } from '../core/format';
import { service } from '../core/state';

function updateAllTimestamps() {
  const latestMacroTime = (typeof DATA !== 'undefined' && (DATA.refreshedAt || DATA.built)) || null;
  const formattedMacro = formatTimestamp(latestMacroTime);

  // 1. Masthead
  const elMast = $('masthead-updated-val');
  if (elMast) elMast.textContent = formattedMacro;

  // 2. Cockpit
  const elCockpit = $('cockpit-updated-val');
  if (elCockpit) elCockpit.textContent = formattedMacro;

  // 3. Exogenous FX Matrix
  const foreignTime = latestMacroTime;
  const elExo = $('exo-updated-val');
  if (elExo) elExo.textContent = formatTimestamp(foreignTime);

  // 4. Indicator Monitor
  const elObs = $('obs-updated-val');
  if (elObs) elObs.textContent = formattedMacro;

  // 5. Intelligent Forecast
  const elForecast = $('forecast-updated-val');
  if (elForecast) {
    if (service.forecast && service.forecast.generatedAt) {
      elForecast.textContent = formatTimestamp(service.forecast.generatedAt);
    } else {
      elForecast.textContent = 'Awaiting generation';
    }
  }

  // 6. Calendar Feed
  const elCal = $('cal-updated-val');
  if (elCal) {
    if (calendarState.data && calendarState.data.fetchedAt) {
      elCal.textContent = formatTimestamp(calendarState.data.fetchedAt);
    } else {
      elCal.textContent = 'Not yet refreshed';
    }
  }

  if (typeof lucide !== 'undefined') {
    try { lucide.createIcons({ root: document.querySelector('.view-section.active') || undefined }); } catch(e) {}
  }
}

export { updateAllTimestamps };
