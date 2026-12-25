/** What the engine refuses or fails at. The browser module has the same class. */
export class QueryError extends Error {
  constructor({ message, sqlstate, line, column }, options) {
    super(message, options)
    this.name = 'QueryError'
    Object.assign(this, { sqlstate, line, column })
  }
}

export const CLOSED = '08003'
export const LOST = '08006'
export const CANCELLED = '57014'
