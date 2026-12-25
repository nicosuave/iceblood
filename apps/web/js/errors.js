// What fails, in the page and in the worker. They share nothing else, or bundlers would put the engine's JavaScript into both.

/** SQLSTATE of statements on a closed session, and of one that took the engine down with it, after which nothing else runs. */
export const CLOSED = '08003'
export const LOST = '08006'

/** What the engine refuses or fails at. */
export class QueryError extends Error {
  constructor({ message, sqlstate, line, column }, options) {
    super(message, options)
    this.name = 'QueryError'
    Object.assign(this, { sqlstate, line, column })
  }
}
