import { useState } from 'react'
import { BookOpen, ChevronDown, Search } from 'lucide-react'
import type { FaqItem } from '../types'

interface FaqSectionProps {
  items: FaqItem[]
  knowledgeDate: string
}

/** Превращает ограниченный HTML базы знаний (<b>, <i>, <code>, \n) в безопасный текст с выделением без dangerouslySetInnerHTML. */
function renderSafeFaqLines(rawHtml: string) {
  return rawHtml.split('\n').map((line, lineIdx) => {
    const tokens = line.split(/(<b>.*?<\/b>|<i>.*?<\/i>|<code>.*?<\/code>)/g)
    return (
      <p key={lineIdx} className={line.trim() === '' ? 'h-2' : 'leading-relaxed'}>
        {tokens.map((tok, i) => {
          if (tok.startsWith('<b>') && tok.endsWith('</b>')) {
            return (
              <strong key={i} className="font-semibold text-slate-900 dark:text-white">
                {tok.slice(3, -4)}
              </strong>
            )
          }
          if (tok.startsWith('<i>') && tok.endsWith('</i>')) {
            return (
              <em key={i} className="italic">
                {tok.slice(3, -4)}
              </em>
            )
          }
          if (tok.startsWith('<code>') && tok.endsWith('</code>')) {
            return (
              <code
                key={i}
                className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-emerald-700 dark:bg-slate-800 dark:text-emerald-300"
              >
                {tok.slice(6, -7)}
              </code>
            )
          }
          return <span key={i}>{tok}</span>
        })}
      </p>
    )
  })
}

export function FaqSection({ items, knowledgeDate }: FaqSectionProps) {
  const [search, setSearch] = useState('')
  const [openId, setOpenId] = useState<string>(items[0]?.id || 'china_individual')

  const q = search.trim().toLowerCase()
  const filtered = q
    ? items.filter(
        (it) =>
          it.title.toLowerCase().includes(q) ||
          it.keywords.toLowerCase().includes(q) ||
          it.answer_html.toLowerCase().includes(q),
      )
    : items

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-900 dark:text-white">
            <BookOpen className="h-4.5 w-4.5 text-emerald-600 dark:text-emerald-400" />
            База знаний ВЭД РФ → Китай ({knowledgeDate})
          </h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Проверенные ответы по A7A5, оплате физлицам/Alipay в КНР, ФЗ № 282-ФЗ, УСН 20 млн, УНК и ст. 40 ТК ЕАЭС
          </p>
        </div>

        <div className="relative w-full sm:w-72">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Поиск по базе (напр. физлицо, A7A5)..."
            className="input-field pl-9 text-xs"
          />
        </div>
      </div>

      <div className="space-y-2.5">
        {filtered.map((item) => {
          const isOpen = openId === item.id || Boolean(q)
          return (
            <div key={item.id} className="card-surface overflow-hidden rounded-2xl">
              <button
                type="button"
                onClick={() => setOpenId(isOpen && !q ? '' : item.id)}
                className="flex w-full items-center justify-between gap-3 px-5 py-4 text-left hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition-colors cursor-pointer"
              >
                <span className="text-sm font-semibold text-slate-900 dark:text-white">{item.title}</span>
                <ChevronDown
                  className={`h-4 w-4 shrink-0 text-slate-400 transition-transform ${isOpen ? 'rotate-180' : ''}`}
                />
              </button>
              {isOpen && (
                <div className="border-t border-slate-100 px-5 py-4 text-xs text-slate-700 dark:border-slate-800 dark:text-slate-300 space-y-1">
                  {renderSafeFaqLines(item.answer_html)}
                </div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}
