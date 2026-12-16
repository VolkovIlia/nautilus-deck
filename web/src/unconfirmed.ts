// Tab-local bookmarks only. The server journal is authoritative, never retry here.
const storageKey = 'deck.unconfirmed'
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i

export function unconfirmedCommands() {
  const ids = new Set<string>()
  try {
    const saved = JSON.parse(sessionStorage.getItem(storageKey) || '[]')
    if (Array.isArray(saved))
      for (const id of saved) if (typeof id === 'string' && uuid.test(id)) ids.add(id)
  } catch {
    // Private mode or invalid tab state. Keep the in-memory list usable.
  }
  function save() {
    try {
      if (ids.size) sessionStorage.setItem(storageKey, JSON.stringify([...ids]))
      else sessionStorage.removeItem(storageKey)
    } catch {
      // Storage failure must never prevent an emergency command.
    }
  }
  return {
    list: () => [...ids].reverse(),
    begin(id: string) {
      if (!uuid.test(id)) throw new TypeError('Invalid command ID')
      ids.add(id)
      save()
    },
    forget(id: string) {
      ids.delete(id)
      save()
    },
  }
}
