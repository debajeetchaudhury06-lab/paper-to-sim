import { useCallback, useEffect, useRef, useState } from 'react'
import { Document, Page, pdfjs } from 'react-pdf'
import 'react-pdf/dist/Page/TextLayer.css'
import { citedPage, statusText, type CiteTarget } from '../citations'
import { locateQuote, markItem, type MarkRanges } from '../lib/highlight'

// Must be set in the module that renders <Document> (react-pdf docs). Vite bundles the
// worker from node_modules, so it always matches the installed pdfjs-dist version.
pdfjs.GlobalWorkerOptions.workerSrc = new URL('pdfjs-dist/build/pdf.worker.min.mjs', import.meta.url).toString()

// Fonts and character maps copied into public/pdfjs by scripts/copy-pdfjs-assets.mjs. Without
// them, papers that use the 14 standard PDF fonts or CJK text render with fallback glyphs.
const PDF_OPTIONS = {
  cMapUrl: `${import.meta.env.BASE_URL}pdfjs/cmaps/`,
  cMapPacked: true,
  standardFontDataUrl: `${import.meta.env.BASE_URL}pdfjs/standard_fonts/`,
}

interface Props {
  url: string | null
  fileName: string | null
  target: CiteTarget
  drawerOpen: boolean
  onClose: () => void
  onAttach: () => void
}

type Find = 'searching' | 'found' | 'missing'

/**
 * The paper, opened at a citation's page with the quote highlighted. It sits to the left
 * of the drawer, over the plot, so sliders and the drawer stay usable. One page at a time:
 * jumping is instant and a 40-page paper does not render 40 canvases.
 */
export default function PaperPane({ url, fileName, target, drawerOpen, onClose, onAttach }: Props) {
  const c = target.citation
  const [numPages, setNumPages] = useState(0)
  const [page, setPage] = useState(citedPage(c))
  const [zoom, setZoom] = useState(1)
  const [width, setWidth] = useState(560)
  const [marks, setMarks] = useState<MarkRanges | null>(null)
  const [find, setFind] = useState<Find>('searching')
  const [loadError, setLoadError] = useState<string | null>(null)
  const bodyRef = useRef<HTMLDivElement>(null)

  // A new citation (or a new PDF) jumps to its page. Adjusted during render, not in an
  // effect, so the old page never flashes with the new quote.
  const [shownFor, setShownFor] = useState({ c, url })
  if (shownFor.c !== c || shownFor.url !== url) {
    setShownFor({ c, url })
    setPage(numPages ? Math.min(citedPage(c), numPages) : citedPage(c))
    setMarks(null)
    setFind('searching')
  }

  useEffect(() => {
    const el = bodyRef.current
    if (!el) return
    const ro = new ResizeObserver(() => setWidth(Math.max(240, el.clientWidth - 32)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [url])

  // Esc closes the pane first (the drawer stays open; a second Esc closes it). Capture phase
  // plus stopImmediatePropagation keeps the drawer's own Esc handler from also firing.
  const closeRef = useRef(onClose)
  useEffect(() => {
    closeRef.current = onClose
  })
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      e.stopImmediatePropagation()
      closeRef.current()
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [])

  const onText = useCallback(
    ({ items }: { items: unknown[] }) => {
      // Keep indices aligned with react-pdf's itemIndex (marked-content entries have no str).
      const strs = items.map((it) => (it && typeof it === 'object' && 'str' in it ? String((it as { str: string }).str) : ''))
      const m = locateQuote(strs, c.quote_snippet)
      setMarks(m)
      setFind(m ? 'found' : 'missing')
    },
    [c],
  )

  const renderer = useCallback(
    ({ str, itemIndex }: { str: string; itemIndex: number }) => markItem(str, marks?.get(itemIndex)),
    [marks],
  )

  const scrollToMark = useCallback(() => {
    const el = bodyRef.current?.querySelector('.cite-mark')
    el?.scrollIntoView({ block: 'center', behavior: 'smooth' })
  }, [])

  const status = c.check?.status ?? 'unchecked'

  return (
    <section className={`paper-pane${drawerOpen ? ' beside-drawer' : ''}`} aria-label="Paper">
      <header className="paper-head">
        <div className="paper-title">
          <div className="small muted">{target.title}</div>
          <div className={`paper-status status-${status}`}>
            p.{citedPage(c)}
            {c.location_label ? ` · ${c.location_label}` : ''}: {statusText(c)}
          </div>
        </div>
        <button className="icon-btn" onClick={onClose} title="Close (Esc)">
          ✕
        </button>
      </header>
      <blockquote className="paper-quote">“{c.quote_snippet}”</blockquote>

      {!url ? (
        <div className="paper-empty">
          <p>No PDF is open for this model, so the page cannot be shown.</p>
          <p className="muted small">
            Attach the paper and the app will check every citation against its text and jump to each one.
          </p>
          <button className="primary" onClick={onAttach}>
            Attach the paper PDF
          </button>
        </div>
      ) : (
        <>
          <div className="paper-tools">
            <button className="icon-btn" disabled={page <= 1} onClick={() => setPage((p) => p - 1)} title="Previous page">
              ‹
            </button>
            <span className="small">
              page {page}
              {numPages ? ` of ${numPages}` : ''}
            </span>
            <button
              className="icon-btn"
              disabled={!numPages || page >= numPages}
              onClick={() => setPage((p) => p + 1)}
              title="Next page"
            >
              ›
            </button>
            {page !== citedPage(c) && (
              <button className="link small" onClick={() => setPage(citedPage(c))}>
                back to p.{citedPage(c)}
              </button>
            )}
            <span className="spacer" />
            <button className="icon-btn" onClick={() => setZoom((z) => Math.max(0.6, z / 1.2))} title="Zoom out">
              −
            </button>
            <span className="small mono">{Math.round(zoom * 100)}%</span>
            <button className="icon-btn" onClick={() => setZoom((z) => Math.min(3, z * 1.2))} title="Zoom in">
              +
            </button>
          </div>
          {page === citedPage(c) && find === 'missing' && (
            <div className="paper-note small">
              The quote could not be located in this page's text layer, so nothing is highlighted.
              {status === 'not_found' ? ' The backend did not find it anywhere in the PDF either.' : ''}
            </div>
          )}
          <div className="paper-body" ref={bodyRef}>
            {loadError ? (
              <div className="warning small">Could not open {fileName ?? 'the PDF'}: {loadError}</div>
            ) : (
              <Document
                file={url}
                options={PDF_OPTIONS}
                onLoadSuccess={(pdf) => {
                  setNumPages(pdf.numPages)
                  setPage((p) => Math.min(p, pdf.numPages)) // a cited page past the end
                  setLoadError(null)
                }}
                onLoadError={(e) => setLoadError(e.message)}
                loading={<div className="muted small">Opening PDF…</div>}
              >
                <Page
                  key={`${page}-${c.quote_snippet}`}
                  pageNumber={page}
                  width={width * zoom}
                  renderAnnotationLayer={false}
                  onGetTextSuccess={onText}
                  customTextRenderer={renderer}
                  onRenderTextLayerSuccess={scrollToMark}
                  loading={<div className="muted small">Rendering page {page}…</div>}
                />
              </Document>
            )}
          </div>
        </>
      )}
    </section>
  )
}
