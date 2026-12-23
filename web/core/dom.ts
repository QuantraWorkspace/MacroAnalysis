// Existing view renderers use different element types through this helper.
const $ = (id: string): any => document.getElementById(id);

// Replace an element's HTML if it exists (panels may be absent in some layouts).
const setHtml = (id: string, html: string): void => {
  const el = $(id);
  if (el) el.innerHTML = html;
};

export { $, setHtml };
