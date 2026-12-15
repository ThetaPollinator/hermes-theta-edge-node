import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = fileURLToPath(new URL('.', import.meta.url))
const sourcePath = join(here, '..', 'desktop', 'plugin.js')
const sdkStub = join(here, 'sdk-stub.mjs')
const jsxStub = join(here, 'jsx-stub.mjs')

writeFileSync(sdkStub, `
export const host = { request: async () => ({}), notify: () => {}, navigate: () => {} }
export const ROUTES_AREA = 'routes'
export const SIDEBAR_NAV_AREA = 'sidebar.nav'
export const PALETTE_AREA = 'palette'
export const useQuery = () => ({ data: undefined, isLoading: false, error: null })
export const useMutation = () => ({ mutate: () => {}, isLoading: false, isPending: false, error: null, data: null })
export const useQueryClient = () => ({ invalidateQueries: () => {} })
`)

writeFileSync(jsxStub, `
export const jsx = (type, props) => ({ type, props })
export const jsxs = jsx
export const useState = value => [value, () => {}]
export const useEffect = () => {}
export const useRef = value => ({ current: value })
export default { useState, useEffect, useRef }
`)

let source = readFileSync(sourcePath, 'utf8')
source = source.replace("'@hermes/plugin-sdk'", JSON.stringify(pathToFileURL(sdkStub).href))
source = source.replace("'react/jsx-runtime'", JSON.stringify(pathToFileURL(jsxStub).href))
source = source.replace("'react'", JSON.stringify(pathToFileURL(jsxStub).href))

const temp = join(mkdtempSync(join(tmpdir(), 'theta-plugin-')), 'plugin.mjs')
writeFileSync(temp, source)

const module = await import(pathToFileURL(temp).href)
const plugin = module.default
if (!plugin || plugin.id !== 'theta-edge-node') throw new Error('wrong plugin id')
const contributions = []
plugin.register({
  register: contribution => contributions.push(contribution),
  os: {},
  rest: async () => ({}),
  navigate: () => {}
})
const byId = Object.fromEntries(contributions.map(c => [c.id, c]))
if (!byId['theta-page']) throw new Error('missing routes page')
if (byId['theta-page'].area !== 'routes') throw new Error('page is not in the routes area')
if (byId['theta-page'].data.path !== '/theta-edge-node') throw new Error('page path mismatch')
if (typeof byId['theta-page'].render !== 'function') throw new Error('page missing render')
if (!byId['theta-nav']) throw new Error('missing sidebar nav row')
if (byId['theta-nav'].area !== 'sidebar.nav') throw new Error('nav row is not in sidebar.nav')
if (byId['theta-nav'].data.label !== 'Theta Edge Node') throw new Error('nav label mismatch')
if (byId['theta-nav'].data.path !== '/theta-edge-node') throw new Error('nav path mismatch')
if (!byId['theta-palette'] || byId['theta-palette'].area !== 'palette') throw new Error('missing palette command')
if (!byId['chip'] || byId['chip'].area !== 'statusBar.right') throw new Error('missing statusbar chip')
if (contributions.some(c => c.area === 'panes')) throw new Error('legacy left pane registration is still present')
if (contributions.length !== 4) throw new Error('expected page + nav + palette + chip, got ' + contributions.length)
console.log('desktop plugin loads: page=' + byId['theta-page'].id + ' nav=' + byId['theta-nav'].id + ' chip=' + byId['chip'].id)
