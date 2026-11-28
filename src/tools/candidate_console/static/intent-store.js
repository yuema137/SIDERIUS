/* Page-local provenance only; native operation admission remains authoritative. */
(() => {
  'use strict';
  const session = window.consoleSession;
  const matches = record => !!record?.storeId && record.storeId === session.operationsStoreId;
  const blocked = record => !!record && !matches(record);
  const message = record => `Retained request belongs to operations store ${record.storeId}. Current operations store: ${session.operationsStoreId || 'unknown'}. Reconnect to the producing store to check or retry; its UUID and frozen request are retained.`;
  window.intentStore = Object.freeze({matches, blocked, message});
})();
