import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import vm from 'node:vm'
import { transformWithOxc } from 'vite'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'

const directory = fileURLToPath(new URL('../../src/', import.meta.url))

/** Synthetic signed-in session for page tests. Tests written before authentication describe the
 * administrator experience, so this is the default; pass { 'src:auth/AuthContext.tsx': null } to
 * load the real provider, or signedInAuth('user') for a member. */
export function signedInAuth(role = 'admin', overrides = {}) {
  const user = { id: '00000000-0000-4000-8000-0000000000a1', email: 'synthetic@example.com', display_name: 'Synthetic User',
    role, status: 'active', created_at: '2026-01-01T00:00:00Z' }
  const value = { state: { status: 'authenticated', user }, user, isAdmin: role === 'admin',
    login: async () => {}, logout: async () => {}, refresh() {}, setUser() {}, ...overrides }
  const pass = ({ children }) => children
  return { useAuth: () => value, AuthProvider: pass, RequireAuth: pass, RequireAdmin: pass, PublicOnly: pass }
}

// Actual source modules, mocked networking and existing Vite transformer; no new dependencies.
export async function loadFrontend(filename, fetch = () => assert.fail('Unexpected network request'), hooks = null, overrides = {}, globals = {}) {
  overrides = { 'src:auth/AuthContext.tsx': signedInAuth(), ...overrides }
  const sourceOverrides = Object.fromEntries(Object.entries(overrides).filter(([key, value]) => key.startsWith('src:') && value)
    .map(([key, value]) => [path.join(directory, key.slice(4)), value]))
  const context = vm.createContext({ fetch, AbortSignal, AbortController, URLSearchParams, URL, console, window: { setTimeout, clearTimeout }, ...globals })
  const cache = new Map()
  function moduleFor(file) {
    if (cache.has(file)) return cache.get(file)
    const pending = (async () => {
      if (!file.startsWith('/')) {
        const exports = { ...await import(file), ...overrides[file], ...(file === 'react' && hooks ? hooks : {}) }
        return new vm.SyntheticModule(Object.keys(exports), function () {
          for (const key of Object.keys(exports)) this.setExport(key, exports[key])
        }, { context, identifier: file })
      }
      if (sourceOverrides[file]) {
        const exports = sourceOverrides[file]
        return new vm.SyntheticModule(Object.keys(exports), function () {
          for (const key of Object.keys(exports)) this.setExport(key, exports[key])
        }, { context, identifier: file })
      }
      if (file.endsWith('/api/config.ts')) return new vm.SyntheticModule(['apiBaseUrl'], function () {
        this.setExport('apiBaseUrl', 'http://127.0.0.1:8000')
      }, { context, identifier: file })
      const { code } = await transformWithOxc(await readFile(file, 'utf8'), file, { jsx: { runtime: 'automatic' } })
      return new vm.SourceTextModule(code, { context, identifier: file })
    })()
    cache.set(file, pending)
    return pending
  }
  const module = await moduleFor(path.join(directory, filename))
  await module.link(async (specifier, parent) => {
    if (!specifier.startsWith('.')) return moduleFor(specifier)
    const base = path.resolve(path.dirname(parent.identifier), specifier)
    let resolved = `${base}.ts`
    try { await readFile(resolved) } catch { resolved = `${base}.tsx` }
    return moduleFor(resolved)
  })
  await module.evaluate()
  return module.namespace
}

export const renderFrontend = (Component, props, route = '/') => renderToStaticMarkup(
  React.createElement(MemoryRouter, { initialEntries: [route] }, React.createElement(Component, props)))

export function hookHarness() {
  const values = []; const effects = new Set(); let cursor = 0
  const same = (a, b) => Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((value, i) => Object.is(value, b[i]))
  return {
    reset: () => { cursor = 0 },
    unmount: () => { for (const entry of effects) entry.cleanup?.() },
    hooks: {
      useState(initial) { const i = cursor++; if (!(i in values)) values[i] = typeof initial === 'function' ? initial() : initial; return [values[i], value => { values[i] = typeof value === 'function' ? value(values[i]) : value }] },
      useRef(initial) { const i = cursor++; if (!(i in values)) values[i] = { current: initial }; return values[i] },
      useCallback(callback, deps) { const i = cursor++; if (!values[i] || !same(values[i].deps, deps)) values[i] = { callback, deps }; return values[i].callback },
      useEffect(effect, deps) {
        const i = cursor++, previous = values[i]
        if (!previous || !same(previous.deps, deps)) {
          previous?.cleanup?.(); effects.delete(previous)
          const entry = { deps, cleanup: null }; values[i] = entry; effects.add(entry)
          entry.cleanup = effect()
        }
      },
    },
  }
}
export function element(root, predicate) {
  if (!root || typeof root !== 'object') return null
  if (predicate(root)) return root
  for (const child of React.Children.toArray(root.props?.children)) {
    const found = element(child, predicate); if (found) return found
  }
  return null
}
