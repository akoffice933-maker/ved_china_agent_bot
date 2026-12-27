import { useEffect, useState } from 'react'
import { CheckCircle2, Loader2, Send, X } from 'lucide-react'
import { submitLead } from '../lib/api'
import { hapticSuccess } from '../lib/telegram'
import type { TelegramEnv } from '../lib/telegram'
import type { LeadContext } from '../types'

interface LeadModalProps {
  open: boolean
  onClose: () => void
  context: LeadContext | null
  tgEnv: TelegramEnv
  contactHandle: string
}

export function LeadModal({ open, onClose, context, tgEnv, contactHandle }: LeadModalProps) {
  const defaultContact = tgEnv.user?.username ? `@${tgEnv.user.username}` : ''
  const defaultName = [tgEnv.user?.firstName, tgEnv.user?.lastName].filter(Boolean).join(' ')

  const [companyName, setCompanyName] = useState(defaultName)
  const [clientInn, setClientInn] = useState('')
  const [contact, setContact] = useState(defaultContact)
  const [comment, setComment] = useState(context?.summary || '')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [leadId, setLeadId] = useState<number | null>(null)

  useEffect(() => {
    if (!open) return
    setComment(context?.summary || '')
    setError('')
    setLeadId(null)
    if (!companyName && defaultName) setCompanyName(defaultName)
    if (!contact && defaultContact) setContact(defaultContact)
  }, [open, context, defaultName, defaultContact])

  if (!open) return null

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (contact.trim().length < 3) {
      setError('Укажите телефон, Telegram @username или email.')
      return
    }
    setSubmitting(true)
    setError('')
    try {
      const res = await submitLead({
        company_name: companyName.trim(),
        client_inn: clientInn.replace(/\D/g, '').slice(0, 12),
        contact: contact.trim(),
        comment: comment.trim() || context?.summary || '',
        amount: context?.amount,
        currency: context?.currency || 'CNY',
        tax_mode: context?.tax_mode || 'osno22',
        partner_name: context?.partner_name || '',
        deal_amount_rub: context?.deal_amount_rub || 0,
        commission_rub: context?.commission_rub || 0,
        telegram_init_data: tgEnv.initData || undefined,
      })
      hapticSuccess()
      setLeadId(res.lead_id)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось отправить заявку')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm">
      <div className="card-surface relative w-full max-w-md rounded-2xl p-6 shadow-2xl">
        <button
          type="button"
          onClick={onClose}
          aria-label="Закрыть"
          className="absolute right-4 top-4 rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200 cursor-pointer"
        >
          <X className="h-4 w-4" />
        </button>

        {leadId ? (
          <div className="py-4 text-center space-y-3">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-emerald-100 text-emerald-600 dark:bg-emerald-500/20 dark:text-emerald-400">
              <CheckCircle2 className="h-6 w-6" />
            </div>
            <h3 className="text-lg font-bold text-slate-900 dark:text-white">Заявка #{leadId} принята!</h3>
            <p className="text-xs text-slate-600 dark:text-slate-400">
              Данные сохранены в CRM Supabase и отправлены менеджеру ({contactHandle}). Мы свяжемся с вами в ближайшее время.
            </p>
            <button
              type="button"
              onClick={() => {
                setLeadId(null)
                onClose()
              }}
              className="mt-2 w-full rounded-xl bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-emerald-700 cursor-pointer"
            >
              Вернуться к расчётам
            </button>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <h3 className="text-base font-bold text-slate-900 dark:text-white">
                Зафиксировать курс и получить КП
              </h3>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Заявка сразу попадёт в CRM бота @Vedboten_bot и к менеджеру {contactHandle}.
              </p>
            </div>

            {context?.summary && (
              <div className="rounded-xl bg-emerald-50/80 px-3 py-2 text-[11px] text-emerald-900 dark:bg-emerald-500/15 dark:text-emerald-200">
                <b>Прикреплённый расчёт:</b> {context.summary}
              </div>
            )}

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                  Компания (ООО / ИП) и имя
                </label>
                <input
                  type="text"
                  value={companyName}
                  onChange={(e) => setCompanyName(e.target.value)}
                  placeholder="ООО «Импорт-Трейд», Алексей"
                  className="input-field text-sm"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                  ИНН (опц., для фиксации условий)
                </label>
                <input
                  type="text"
                  inputMode="numeric"
                  maxLength={12}
                  value={clientInn}
                  onChange={(e) => setClientInn(e.target.value.replace(/\D/g, '').slice(0, 12))}
                  placeholder="7701234567"
                  className="input-field text-sm tabular-nums"
                />
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Контакт для связи *
              </label>
              <input
                type="text"
                required
                value={contact}
                onChange={(e) => setContact(e.target.value)}
                placeholder="+7 (999) 000-00-00 или @username"
                className="input-field text-sm"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Комментарий / ссылка на товар / банк КНР
              </label>
              <textarea
                rows={3}
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                placeholder="Например: 500 000 CNY, банк поставщика ICBC, нужна белая доставка в Москву"
                className="input-field text-sm resize-none"
              />
            </div>

            {error && <div className="text-xs text-rose-600 dark:text-rose-400">{error}</div>}

            <button
              type="submit"
              disabled={submitting}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-emerald-600 to-blue-600 px-4 py-3 text-sm font-semibold text-white hover:opacity-95 disabled:opacity-60 cursor-pointer"
            >
              {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
              <span>Отправить заявку</span>
            </button>
          </form>
        )}
      </div>
    </div>
  )
}
