export function fmtRub(value: number, fractionDigits = 0): string {
  if (!Number.isFinite(value)) return '0 ₽'
  return (
    new Intl.NumberFormat('ru-RU', {
      minimumFractionDigits: fractionDigits,
      maximumFractionDigits: fractionDigits,
    }).format(value) + ' ₽'
  )
}

export function fmtNum(value: number, fractionDigits = 0): string {
  if (!Number.isFinite(value)) return '0'
  return new Intl.NumberFormat('ru-RU', {
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
  }).format(value)
}

export function fmtPct(value: number, digits = 2): string {
  if (!Number.isFinite(value)) return '0%'
  return `${value.toFixed(digits).replace('.', ',')}%`
}

export function fmtMln(value: number): string {
  if (!Number.isFinite(value)) return '0'
  return `${(value / 1_000_000).toFixed(2).replace('.', ',')} млн`
}
