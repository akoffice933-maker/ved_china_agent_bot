import WebApp from '@twa-dev/sdk'

export interface TelegramEnv {
  isMiniApp: boolean
  colorScheme: 'light' | 'dark' | null
  initData: string
  user: {
    id?: number
    firstName?: string
    lastName?: string
    username?: string
  } | null
}

export function initTelegramMiniApp(): TelegramEnv {
  try {
    const rawInit = WebApp.initData || ''
    const isMiniApp = Boolean(rawInit && rawInit.length > 0)
    if (isMiniApp) {
      WebApp.ready()
      WebApp.expand()
    }
    const u = WebApp.initDataUnsafe?.user
    return {
      isMiniApp,
      colorScheme: isMiniApp ? (WebApp.colorScheme === 'dark' ? 'dark' : 'light') : null,
      initData: rawInit,
      user: u
        ? {
            id: u.id,
            firstName: u.first_name,
            lastName: u.last_name,
            username: u.username,
          }
        : null,
    }
  } catch {
    return {
      isMiniApp: false,
      colorScheme: null,
      initData: '',
      user: null,
    }
  }
}

export function hapticTap(style: 'light' | 'medium' = 'light'): void {
  try {
    if (WebApp.initData) {
      WebApp.HapticFeedback.impactOccurred(style)
    }
  } catch {
    // ignore outside Telegram
  }
}

export function hapticSuccess(): void {
  try {
    if (WebApp.initData) {
      WebApp.HapticFeedback.notificationOccurred('success')
    }
  } catch {
    // ignore outside Telegram
  }
}

export function syncTelegramHeaderColor(dark: boolean): void {
  try {
    if (WebApp.initData) {
      WebApp.setHeaderColor(dark ? '#090d16' : '#f8fafc')
      WebApp.setBackgroundColor(dark ? '#090d16' : '#f8fafc')
    }
  } catch {
    // ignore outside Telegram
  }
}
