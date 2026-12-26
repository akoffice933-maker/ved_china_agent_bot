import { Moon, Send, Sun, TrendingUp, ShieldCheck } from 'lucide-react'
import type { RatesData } from '../types'
import type { TelegramEnv } from '../lib/telegram'
import { hapticTap } from '../lib/telegram'

interface HeaderProps {
  rates: RatesData
  dark: boolean
  onToggleTheme: () => void
  onOpenLead: () => void
  tgEnv: TelegramEnv
  botUrl: string
}

export function Header({ rates, dark, onToggleTheme, onOpenLead, tgEnv, botUrl }: HeaderProps) {
  return (
    <header className="sticky top-0 z-40 border-b border-slate-200/80 bg-white/85 backdrop-blur-md dark:border-slate-800/80 dark:bg-[#090d16]/85">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 py-3">
        {/* Brand */}
        <a href="#top" className="flex items-center gap-2.5 group">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-emerald-600 to-blue-600 text-white font-bold shadow-sm shadow-emerald-600/20">
            V
          </div>
          <div className="leading-tight">
            <div className="flex items-center gap-1.5 text-sm font-bold tracking-tight text-slate-900 dark:text-white">
              VedBoten
              <span className="rounded-md bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300">
                2026
              </span>
            </div>
            <div className="text-[11px] text-slate-500 dark:text-slate-400">ВЭД-Агент КНР · ООО РФ</div>
          </div>
        </a>

        {/* Live CBR Ticker (desktop) */}
        <div className="hidden lg:flex items-center gap-3 rounded-full border border-slate-200 bg-slate-50/90 px-3.5 py-1.5 text-xs dark:border-slate-800 dark:bg-slate-900/90">
          <span className="flex items-center gap-1 font-medium text-emerald-700 dark:text-emerald-400">
            <TrendingUp className="h-3.5 w-3.5" /> ЦБ {rates.date}:
          </span>
          <span className="tabular-nums text-slate-700 dark:text-slate-200">
            CNY <b>{rates.cny.toFixed(4)} ₽</b>
          </span>
          <span className="text-slate-300 dark:text-slate-700">·</span>
          <span className="tabular-nums text-slate-700 dark:text-slate-200">
            USD <b>{rates.usd.toFixed(4)} ₽</b>
          </span>
          <span className="text-slate-300 dark:text-slate-700">·</span>
          <span className="tabular-nums text-slate-700 dark:text-slate-200">
            КС <b>{rates.key_rate.toFixed(1)}%</b>
          </span>
        </div>

        {/* Actions */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => {
              hapticTap('light')
              onToggleTheme()
            }}
            aria-label="Переключить тему"
            className="flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800 transition-colors cursor-pointer"
          >
            {dark ? <Sun className="h-4 w-4 text-amber-400" /> : <Moon className="h-4 w-4" />}
          </button>

          {tgEnv.isMiniApp ? (
            <button
              type="button"
              onClick={() => {
                hapticTap('medium')
                onOpenLead()
              }}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700 transition-colors cursor-pointer"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              {tgEnv.user?.username ? `@${tgEnv.user.username}` : 'Заявка'}
            </button>
          ) : (
            <>
              <button
                type="button"
                onClick={onOpenLead}
                className="hidden sm:inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 dark:hover:bg-slate-800 transition-colors cursor-pointer"
              >
                Зафиксировать курс
              </button>
              <a
                href={botUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-emerald-600 to-blue-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm shadow-emerald-600/20 hover:opacity-95 transition-opacity"
              >
                <Send className="h-3.5 w-3.5" />
                <span>@Vedboten_bot</span>
              </a>
            </>
          )}
        </div>
      </div>

      {/* Compact mobile CBR bar */}
      <div className="flex lg:hidden items-center justify-center gap-3 border-t border-slate-100 bg-slate-50/70 px-3 py-1.5 text-[11px] dark:border-slate-800/70 dark:bg-slate-900/60 tabular-nums">
        <span className="font-medium text-emerald-700 dark:text-emerald-400">ЦБ {rates.date}</span>
        <span>
          CNY <b>{rates.cny.toFixed(2)}</b>
        </span>
        <span>
          USD <b>{rates.usd.toFixed(2)}</b>
        </span>
        <span>
          EUR <b>{rates.eur.toFixed(2)}</b>
        </span>
        <span>
          КС <b>{rates.key_rate.toFixed(0)}%</b>
        </span>
      </div>
    </header>
  )
}
