const LOCK = 'cuflynx-page'

/**
 * Whether this is the only CUFLynx page open on this server in the browser, asked as the page
 * loads. One page at a time holds a lock for as long as it is open; when it closes, a page
 * still open takes the lock over. True where the browser has no locks.
 */
export function onlyPage(locks = globalThis.navigator?.locks) {
  if (!locks) return Promise.resolve(true)
  const hold = () => new Promise(() => {})
  return new Promise((resolve) => {
    locks.request(LOCK, { ifAvailable: true }, (lock) => {
      resolve(!!lock)
      if (lock) return hold()
      locks.request(LOCK, hold).catch(() => {})
      return undefined
    }).catch(() => resolve(true))
  })
}
