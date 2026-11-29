/** Same origin by default: the Vite dev server and production proxy forward /api to FastAPI,
 * which keeps the session cookie first-party. Credentials never belong in VITE_ variables. */
export const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL?.trim() || '').replace(/\/+$/, '')
