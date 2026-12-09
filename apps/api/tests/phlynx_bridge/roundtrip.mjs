/**
 * The PhLynx half of the CUFLynx -> PhLynx -> CUFLynx round trip.
 *
 * Runs PhLynx's *real* modules out of a checkout, rather than transcribing them:
 * a transcription is only true until PhLynx moves. Point PHLYNX_DIR at the
 * checkout (installed with `yarn install`); everything imported below is theirs,
 * loaded by PhLynx's own Vite.
 *
 * Reads the archive CUFLynx would send on argv[2], writes what PhLynx would send
 * back to argv[3], and prints a JSON report on stdout for the Python test to
 * assert against.
 *
 * DOM: jsdom, deliberately, and NOT happy-dom (which PhLynx's own vitest uses).
 * happy-dom's selector engine does not match tag names containing an underscore,
 * so `querySelectorAll('map_variables')` returns 0 where getElementsByTagName
 * returns the real count -- which silently reduces PhLynx's connection parser to
 * zero nodes for every model, including PhLynx's own. A test that ran under
 * happy-dom would "pass" while measuring nothing.
 */
import { readFile, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { pathToFileURL } from 'node:url'

const PHLYNX_DIR = process.env.PHLYNX_DIR
const WEB_DIR = process.env.CUFLYNX_WEB_DIR
const [, , inPath, outPath] = process.argv

// The two halves live in different installs: vite in PhLynx's, jsdom in
// CUFLynx's web app. ESM ignores NODE_PATH, so each is resolved from its own.
const fromPhlynx = createRequire(`${PHLYNX_DIR}/package.json`)
const fromWeb = createRequire(`${WEB_DIR}/package.json`)

// Load a package by its ESM entry point: `require.resolve` hands back the
// CommonJS entry, which an ESM-only package (vite) does not have.
async function load(req, name) {
  const pkgPath = req.resolve(`${name}/package.json`)
  const pkg = JSON.parse(await readFile(pkgPath, 'utf8'))
  const entry = pkg.exports?.['.']?.import?.default
    ?? pkg.exports?.['.']?.import
    ?? pkg.module
    ?? pkg.main
  const base = pathToFileURL(pkgPath)
  return import(typeof entry === 'string' ? new URL(entry, base).href : pathToFileURL(req.resolve(name)).href)
}

const { JSDOM } = await load(fromWeb, 'jsdom')
const dom = new JSDOM('<!doctype html><html></html>')
globalThis.DOMParser = dom.window.DOMParser
globalThis.Node = dom.window.Node

// PhLynx is a Vite app: extensionless imports, `.json` imports without an import
// attribute, `import.meta.glob`, its aliases and `define`s. So its modules are
// loaded through its own Vite with its own config, as `yarn dev` would load them,
// rather than by plain Node, which handles none of those. Its packages (pinia)
// come through a module of PhLynx's root importing them, so they are the
// instances PhLynx's code gets: a second pinia would leave PhLynx's store with
// "no active Pinia".
const PACKAGES = 'virtual:cuflynx-bridge-packages'
const packagesModule = {
  name: 'cuflynx-bridge-packages',
  resolveId: (id) => (id === PACKAGES ? `\0${PACKAGES}` : undefined),
  load: (id) => (id === `\0${PACKAGES}`
    ? "export { setActivePinia, createPinia } from 'pinia'\n"
    : undefined),
}
const { createServer } = await load(fromPhlynx, 'vite')
const vite = await createServer({
  root: PHLYNX_DIR,
  configFile: `${PHLYNX_DIR}/vite.config.js`,
  plugins: [packagesModule],
  server: { middlewareMode: true, hmr: false, ws: false },
  appType: 'custom',
  logLevel: 'error',
  // Packages are Node's to load: Vite would inline a CommonJS one (jszip) as ESM.
  ssr: { external: true },
})
const phlynx = (path) => vite.ssrLoadModule(path)

// PhLynx's exchange entry point (src/services/exchange/cuflynx.js) opens the archive as PhLynx's import does and exports
// it straight back. PhLynx keeps its path and signature stable and tests it against a CUFLynx send in its own CI, so
// nothing here copies PhLynx's import paths or its rule for which files an export keeps.
const { roundTripOmex } = await phlynx('/src/services/exchange/cuflynx.js')
const { setActivePinia, createPinia } = await phlynx(PACKAGES)

setActivePinia(createPinia())

const buf = await readFile(inPath)
// Copy into this realm's ArrayBuffer: PhLynx's importer does an `instanceof`
// check, and a Buffer's own .buffer is not always the same realm's type.
const ab = new ArrayBuffer(buf.length)
new Uint8Array(ab).set(buf)

const { blob, report } = await roundTripOmex(ab)
await writeFile(outPath, new Uint8Array(await blob.arrayBuffer()))

console.log(JSON.stringify(report))
await vite.close()
