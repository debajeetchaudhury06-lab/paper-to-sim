// Copy pdf.js font and character-map data into public/pdfjs so the PDF viewer works offline.
// Runs before `npm run dev` and `npm run build`. The copy is git-ignored: it always comes from
// the installed pdfjs-dist, so it can never drift from the version react-pdf uses.
import { cpSync, existsSync } from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'

const require = createRequire(import.meta.url)
const root = path.dirname(require.resolve('pdfjs-dist/package.json'))
for (const dir of ['cmaps', 'standard_fonts']) {
  const from = path.join(root, dir)
  if (existsSync(from)) cpSync(from, path.join('public', 'pdfjs', dir), { recursive: true })
}
console.log('pdf.js assets copied to public/pdfjs')
