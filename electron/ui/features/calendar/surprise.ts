import { number } from '../../core/format';

function calendarSurprise(actual: any, consensus: any) {
  function parse(value: any) {
    const m=String(value || '').trim().match(/^(\$)?([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*([KMBT%]?)$/i);
    if (!m || m[1] && m[3]==='%') return null;
    const suffix=m[3].toUpperCase(),scale={K:1e3,M:1e6,B:1e9,T:1e12}[suffix] || 1;
    const numericValue=Number(m[2].replace(/,/g,''))*scale;
    return Number.isFinite(numericValue) ? {value:numericValue,scale,suffix,unit:m[1] ? 'USD' : suffix==='%' ? '%' : scale!==1 ? 'scaled' : 'number'} : null;
  }
  const a=parse(actual),c=parse(consensus);
  if (!a || !c || a.unit!==c.unit) return '—';
  const delta=(a.value-c.value)/a.scale;
  return `${delta>0 ? '+' : ''}${number(delta,2)}${a.unit==='%' ? ' pp' : a.unit==='USD' ? ` ${a.suffix} USD` : a.suffix ? ` ${a.suffix}` : ''}`;
}

export { calendarSurprise };
