import { useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import {
  BookOpen, Check, ChevronRight, ClipboardCheck, Crosshair, Folder, Image,
  Link2, ListPlus, Network, NotebookPen, Save,
} from 'lucide-react'
import { points, type Link, type Snapshot } from '../model'
import { cite, documents, inspectNote, noteLimit, references } from './notes'
import './files.css'

type FileProps = Link & {
  file: number
  choose: (index: number) => void
  notes: Snapshot['notes']
  edit: (value: string) => void
  dirty: boolean[]
  save: () => Promise<void>
}

const fileIcons = [BookOpen, NotebookPen, ClipboardCheck] as const

function FileLabel({ index, dirty }: { index: number, dirty: boolean }) {
  const Icon = fileIcons[index]
  return <>
    <Icon aria-hidden size={15} />
    {documents[index].name}
    {dirty && <span className="bd-note-dot" aria-hidden />}
  </>
}

export function Tree({ file, choose, dirty, point, select, open }: FileProps) {
  const changed = dirty.filter(Boolean).length
  return <nav className="bd-tree" aria-label="Project files">
    <div className="bd-tree-label">
      Project
      {changed > 0 && <span>{changed} unsaved</span>}
    </div>
    <details open>
      <summary><ChevronRight size={13} aria-hidden /><Folder size={15} aria-hidden />Field 07</summary>
      <div className="bd-tree-branch">
        {documents.map(({ name }, index) => (
          <button type="button" key={name} aria-current={index === file}
            aria-description={dirty[index] ? 'Unsaved changes' : undefined}
            onClick={() => { choose(index); open('files') }}>
            <FileLabel index={index} dirty={dirty[index]} />
          </button>
        ))}
      </div>
    </details>
    <details open>
      <summary><ChevronRight size={13} aria-hidden /><Crosshair size={15} aria-hidden />Field points</summary>
      <div className="bd-tree-branch">
        {points.map(p => (
          <button type="button" key={p.id} aria-pressed={p.id === point}
            aria-label={'View ' + p.label + ' (' + p.id + ')'}
            title={'View ' + p.label + ' at (' + p.x + ', ' + p.y + ')'}
            onClick={() => { select(p.id); open('viewer') }}>
            <span>{p.id}</span>{p.label}
          </button>
        ))}
      </div>
    </details>
  </nav>
}

export function Editor({ file, choose, notes, edit, dirty, save, point, select, open }: FileProps) {
  const uid = useId()
  const textarea = useRef<HTMLTextAreaElement>(null)
  const caret = useRef<number | null>(null)
  const [saving, setSaving] = useState<number | null>(null)
  const [failed, setFailed] = useState<number | null>(null)
  const doc = documents[file]
  const text = notes[file]
  const { bytes, error } = inspectNote(text)
  const links = references(text)
  const activePoint = points.find(p => p.id === point)!

  // Put the caret back only after React has committed the inserted text.
  useLayoutEffect(() => {
    if (caret.current === null) return
    textarea.current?.focus()
    textarea.current?.setSelectionRange(caret.current, caret.current)
    caret.current = null
  }, [text])

  function change(value: string, offset?: number) {
    if (failed === file) setFailed(null)
    caret.current = offset ?? null
    edit(value)
  }

  async function saveFile() {
    if (!dirty[file] || error || saving !== null) return
    setSaving(file)
    setFailed(null)
    try {
      await save()
    } catch {
      setFailed(file)
    } finally {
      setSaving(null)
    }
  }

  function switchTab(event: KeyboardEvent<HTMLButtonElement>) {
    const total = documents.length
    let next: number
    switch (event.key) {
      case 'ArrowLeft': next = (file + total - 1) % total; break
      case 'ArrowRight': next = (file + 1) % total; break
      case 'Home': next = 0; break
      case 'End': next = total - 1; break
      default: return
    }
    event.preventDefault()
    choose(next)
    document.getElementById(uid + '-tab' + next)?.focus()
  }

  const status = saving === file ? 'Saving…' : dirty[file] ? 'Unsaved' : text ? 'Saved' : 'Empty'
  const warning = error || (failed === file && dirty[file] ? 'Save failed. Your draft is still open.' : '')

  return <section className="bd-notes" aria-label="Field 07 editor">
    <div role="tablist" aria-label="Open files">
      {documents.map(({ name }, index) => (
        <button type="button" key={name} role="tab" id={uid + '-tab' + index}
          aria-description={dirty[index] ? 'Unsaved changes' : undefined}
          aria-controls={uid + '-panel' + index} aria-selected={file === index}
          tabIndex={file === index ? 0 : -1} onClick={() => choose(index)} onKeyDown={switchTab}>
          <FileLabel index={index} dirty={dirty[index]} />
        </button>
      ))}
    </div>
    <div className="bd-notes-main">
      <div className="bd-notes-head">
        <div>
          <small>Field 07 / Simulation</small>
          <h2>{doc.title}</h2>
        </div>
        <button type="button" className="bd-notes-save" disabled={!dirty[file] || !!error || saving !== null}
          onClick={saveFile} aria-keyshortcuts="Meta+s Control+s">
          <Save size={15} aria-hidden />Save<kbd aria-hidden>⌘S</kbd>
        </button>
      </div>
      <div className="bd-notes-sheet">
        {/* Keep separate inputs mounted so switching files preserves selections and scroll. */}
        {documents.map((item, index) => (
          <div role="tabpanel" key={item.name} id={uid + '-panel' + index}
            aria-labelledby={uid + '-tab' + index} hidden={file !== index}>
            <textarea ref={file === index ? textarea : undefined}
              aria-label={item.name} aria-invalid={file === index && !!error}
              aria-describedby={file === index && warning ? uid + '-warning' : undefined}
              value={notes[index]} onChange={event => change(event.currentTarget.value)}
              spellCheck={false} autoCorrect="off" autoCapitalize="off" placeholder={item.hint} />
          </div>
        ))}
        {!text && <button type="button" className="bd-notes-outline"
          onClick={() => change(doc.outline, doc.outline.length)}>
          <ListPlus size={15} aria-hidden />Insert outline
        </button>}
        <div className="bd-notes-status">
          <span role="status" data-dirty={dirty[file]}>{status}</span>
          <span>Markdown</span>
          <span data-limit={bytes > noteLimit}>{bytes.toLocaleString('en-US')} / 32,768 B</span>
        </div>
      </div>
      {warning && <div id={uid + '-warning'} className="bd-notes-warning" role="alert">{warning}</div>}
      <div className="bd-notes-points" role="group" aria-label="Evidence to cite">
        {points.map(p => {
          const linked = links.some(link => link.id === p.id)
          return <button key={p.id} type="button" aria-pressed={point === p.id}
            onClick={() => select(p.id)}>
            <span>{p.id}</span>{p.label}
            {linked && <Check size={14} role="img" aria-label="Cited" />}
          </button>
        })}
      </div>
      <div className="bd-notes-tools">
        <span><Crosshair size={14} aria-hidden />{activePoint.x}, {activePoint.y} px</span>
        <button type="button" onClick={() => {
          const result = cite(text, textarea.current?.selectionEnd ?? text.length, point)
          change(result.value, result.caret)
        }}><Link2 size={15} aria-hidden />Cite {point}</button>
        <button type="button" onClick={() => open('viewer')}><Image size={15} aria-hidden />Viewer</button>
        <button type="button" onClick={() => open('graph')}><Network size={15} aria-hidden />Graph</button>
      </div>
    </div>
  </section>
}
