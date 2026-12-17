import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Search, type LucideIcon } from 'lucide-react'
import { clamp } from './state'

export function Splitter({ right, size, max, change }: {
  right?: boolean, size: number, max: number, change: (size: number) => void
}) {
  const start = useRef({ x:0, size:0 })
  const min = right ? 300 : 180
  const direction = right ? -1 : 1
  function resize(n: number) { change(clamp(n, min, max)) }
  return <div className={'splitter ' + (right ? 'right' : 'left')} tabIndex={0} role="separator"
    aria-label={right ? 'Assistant width' : 'Sidebar width'} aria-orientation="vertical"
    aria-valuenow={size} aria-valuemin={min} aria-valuemax={max}
    onPointerDown={e => {
      start.current = { x:e.clientX, size }
      e.currentTarget.setPointerCapture(e.pointerId)
    }}
    onPointerMove={e => {
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        resize(start.current.size + direction * (e.clientX - start.current.x))
      }
    }}
    onDoubleClick={() => resize(right ? 348 : 213)}
    onKeyDown={e => {
      if (e.key === 'Home') resize(min)
      else if (e.key === 'End') resize(max)
      else if (e.key === 'ArrowRight') resize(size + direction * 16)
      else if (e.key === 'ArrowLeft') resize(size - direction * 16)
      else return
      e.preventDefault()
    }} />
}

type Command = { label: string, icon: LucideIcon, run: () => void, hint?: string }

export function Palette({ commands, close }: { commands: Command[], close: () => void }) {
  const modal = useRef<HTMLDialogElement>(null)
  const [query, search] = useState('')
  const [index, setIndex] = useState(0)
  const items = commands.filter(c => c.label.toLowerCase().includes(query.toLowerCase().trim()))
  useLayoutEffect(() => {
    const opener = document.activeElement
    const dialog = modal.current!
    dialog.showModal()
    dialog.querySelector('input')?.focus()
    // Restore keyboard position before React removes the modal on Escape or backdrop click.
    return () => {
      dialog.close()
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus({ preventScroll:true })
    }
  }, [])
  useEffect(() => {
    modal.current?.querySelector('[aria-selected=true]')?.scrollIntoView({block:'nearest'})
  }, [index, query])
  function choose(command: Command) {
    modal.current?.close()
    close()
    command.run()
  }
  return <dialog ref={modal} className="palette" aria-label="Command palette" onCancel={close}
    onClick={e => { if (e.target === e.currentTarget) close() }}>
    <div>
      <label><Search size={17} />
        <input placeholder="Search views, files and actions…" aria-label="Search commands" role="combobox"
          value={query} aria-expanded="true" aria-controls="matches" aria-autocomplete="list"
          aria-activedescendant={items.length ? 'cmd-' + index : undefined}
          onChange={e => { search(e.target.value); setIndex(0) }}
          onKeyDown={e => {
            if (!items.length || e.nativeEvent.isComposing) return
            if (e.key === 'Enter') {
              // A restored opener button must not also receive this Enter.
              e.preventDefault()
              choose(items[index])
            } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
              e.preventDefault()
              setIndex((index + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length)
            }
          }} /><kbd>Esc</kbd>
      </label>
      <div id="matches" role="listbox" aria-label="Commands">
        {items.map(({ label, icon: Icon, hint }, i) =>
          <div key={label} role="option" aria-selected={index === i} id={'cmd-' + i}
            onPointerMove={() => setIndex(i)} onClick={() => choose(items[i])}>
            <Icon size={16} />{label}{hint && <kbd>{hint}</kbd>}
          </div>)}
        {!items.length && <p role="status">No matching commands</p>}
      </div>
    </div>
  </dialog>
}
