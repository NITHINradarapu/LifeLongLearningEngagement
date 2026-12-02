/**
 * Shared client utilities for CSRF-authenticated API calls and
 * reading server-injected JSON payloads safely.
 */

export function getCsrfToken() {
  return document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
}

export function readPayload(elementId) {
  const el = document.getElementById(elementId);
  if (!el) return null;
  try {
    return JSON.parse(el.textContent || '{}');
  } catch (err) {
    console.error(`Failed to parse JSON payload #${elementId}:`, err);
    return null;
  }
}

export async function apiGet(url) {
  const response = await fetch(url, {
    method: 'GET',
    credentials: 'same-origin',
  });
  let data = {};
  try {
    data = await response.json();
  } catch {
    data = { ok: false, message: 'Unexpected server response.' };
  }
  return { status: response.status, ok: response.ok, data };
}

export async function apiDelete(url) {
  const response = await fetch(url, {
    method: 'DELETE',
    credentials: 'same-origin',
    headers: {
      'X-CSRF-Token': getCsrfToken(),
    },
  });
  let data = {};
  try {
    data = await response.json();
  } catch {
    data = { ok: false, message: 'Unexpected server response.' };
  }
  return { status: response.status, ok: response.ok, data };
}

export async function apiPost(url, body = {}) {
  const response = await fetch(url, {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRF-Token': getCsrfToken(),
    },
    body: JSON.stringify(body),
  });
  let data = {};
  try {
    data = await response.json();
  } catch {
    data = { ok: false, message: 'Unexpected server response.' };
  }
  return { status: response.status, ok: response.ok, data };
}

export function cleanOptionText(text) {
  if (!text) return '';
  const cleaned = String(text)
    .trim()
    .replace(/^(\(?[A-Da-d0-9][.):-]\s*)+/, '')
    .trim();
  return cleaned || String(text).trim();
}
