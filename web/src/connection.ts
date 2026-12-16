import protocol from '../../deck/protocol.json' with { type: 'json' }
export { protocol }
// The server emits a heartbeat on each eight-second bucket, including when idle.
export const streamTimeout = 13000
export const stateTimeout = 8000
export const retryDelay = 3000

// Use both clocks. Some mobile browsers suspend the monotonic timer during sleep.
export function age(wall: number, monotonic: number, now: number, tick: number) {
  return Math.max(0, now - wall, tick - monotonic)
}
export function connectionHealth(
  snapshotOk: boolean,
  elapsed: number,
  active: boolean,
  push: boolean,
  silence: number,
) {
  const snapshot = snapshotOk && elapsed < (active ? stateTimeout : 15000)
  const stream = push && silence < streamTimeout
  return { snapshot, stream, online: snapshot && stream }
}
