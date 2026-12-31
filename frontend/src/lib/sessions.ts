import type { ChatMessage, CitationReport, ModelSpec, SpecSource } from '../types'
import type { PaperFile, Pin, SavedResults, Values } from './bundle.ts'

/**
 * Sessions live in this browser only (IndexedDB): no account, nothing sent to the server. The PDF is kept here
 * too, so quotes can still be opened after a refresh. Clearing the browser's site data deletes everything.
 */
export interface Session {
  id: string
  title: string
  savedAt: number
  spec: ModelSpec
  original: ModelSpec | null
  source: SpecSource
  citeReport: CitationReport | null
  values: Values
  pins: Pin[]
  chat: ChatMessage[]
  results: SavedResults | null
  paper: PaperFile | null
}

export const MAX_SESSIONS = 20
const DB = 'specphys'
const SESSIONS = 'sessions'
const PDFS = 'pdfs'

/** Which to drop above the limit: oldest first, but a paper that was paid for goes after everything else. */
export function toDrop(all: Pick<Session, 'id' | 'savedAt' | 'source'>[], keep: string): string[] {
  const order = all
    .filter((s) => s.id !== keep)
    .sort((a, b) => Number(a.source.kind === 'pdf') - Number(b.source.kind === 'pdf') || a.savedAt - b.savedAt)
  return order.slice(0, Math.max(0, all.length - MAX_SESSIONS)).map((s) => s.id)
}

let opening: Promise<IDBDatabase> | null = null

function open(): Promise<IDBDatabase> {
  opening ??= new Promise<IDBDatabase>((resolve, reject) => {
    const req = indexedDB.open(DB, 1)
    req.onupgradeneeded = () => {
      req.result.createObjectStore(SESSIONS, { keyPath: 'id' })
      req.result.createObjectStore(PDFS)
    }
    req.onsuccess = () => {
      // Another tab with a newer version needs this one to let go.
      req.result.onversionchange = () => {
        req.result.close()
        opening = null
      }
      resolve(req.result)
    }
    req.onerror = () => reject(req.error)
  }).catch((err) => {
    opening = null
    throw err
  })
  return opening
}

const got = <T>(req: IDBRequest<T>) =>
  new Promise<T>((resolve, reject) => {
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })

const done = (tx: IDBTransaction) =>
  new Promise<void>((resolve, reject) => {
    tx.oncomplete = () => resolve()
    tx.onabort = tx.onerror = () => reject(tx.error)
  })

export async function listSessions(): Promise<Session[]> {
  const db = await open()
  const all = await got<Session[]>(db.transaction(SESSIONS).objectStore(SESSIONS).getAll())
  return all.sort((a, b) => b.savedAt - a.savedAt)
}

export async function loadSession(id: string): Promise<{ session: Session; pdf: File | null } | null> {
  const db = await open()
  const tx = db.transaction([SESSIONS, PDFS])
  const session = got<Session | undefined>(tx.objectStore(SESSIONS).get(id))
  const pdf = got<File | undefined>(tx.objectStore(PDFS).get(id))
  const s = await session
  return s ? { session: s, pdf: (await pdf) ?? null } : null
}

export async function deleteSession(id: string): Promise<void> {
  const tx = (await open()).transaction([SESSIONS, PDFS], 'readwrite')
  tx.objectStore(SESSIONS).delete(id)
  tx.objectStore(PDFS).delete(id)
  await done(tx)
}

/** `pdf` only when it changed: it can be many megabytes. */
export async function saveSession(s: Session, pdf: File | null): Promise<void> {
  const db = await open()
  const write = async (withPdf: boolean) => {
    const tx = db.transaction([SESSIONS, PDFS], 'readwrite')
    tx.objectStore(SESSIONS).put(s)
    if (pdf && withPdf) tx.objectStore(PDFS).put(pdf, s.id)
    await done(tx)
  }
  try {
    await write(true)
  } catch (err) {
    if (!pdf) throw err
    await write(false) // no room for the PDF: the model is worth more
  }
  const drop = toDrop(await listSessions(), s.id)
  await Promise.all(drop.map(deleteSession))
}

export async function sha256(file: File): Promise<string | null> {
  try {
    const hash = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())
    return Array.from(new Uint8Array(hash), (b) => b.toString(16).padStart(2, '0')).join('')
  } catch {
    return null // only offered on https and localhost
  }
}
