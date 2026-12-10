/** DOM id helpers shared by the tab list and its panels (aria-controls / aria-labelledby). */
export const tabId = (id: string): string => `tab-${id}`;
export const panelId = (id: string): string => `panel-${id}`;
