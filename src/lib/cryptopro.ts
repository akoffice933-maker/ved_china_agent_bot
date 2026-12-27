/**
 * Браузерный адаптер КриптоПро ЭЦП Browser plug-in (УКЭП / КЭП · ГОСТ Р 34.10-2012 · ФЗ № 63-ФЗ).
 * Архитектура основана на open-source GitHub-проекте `vgoma/crypto-pro` (cadesplugin async API).
 *
 * Создаёт откреплённую подпись CAdES-BES (.sig) по Base64-содержимому/хэшу документа
 * для юридически значимого подписания и загрузки в Контур.Диадок / СБИС / 1С-ЭДО.
 */

export interface CryptoProCert {
  thumbprint: string
  subjectName: string
  issuerName: string
  commonName: string
  inn: string
  validFrom: string
  validTo: string
}

interface CadesPluginGlobal {
  CreateObjectAsync: (progId: string) => Promise<any>
  CAPICOM_CURRENT_USER_STORE: number
  CAPICOM_MY_STORE: string
  CAPICOM_STORE_OPEN_MAXIMUM_ALLOWED: number
  CAPICOM_CERTIFICATE_FIND_TIME_VALID: number
  CAPICOM_CERTIFICATE_FIND_SHA1_HASH: number
  CADESCOM_BASE64_TO_BINARY: number
  CADESCOM_CADES_BES: number
  CAPICOM_CERTIFICATE_INCLUDE_WHOLE_CHAIN: number
}

declare global {
  interface Window {
    cadesplugin?: Promise<void> & CadesPluginGlobal
  }
}

function parseTag(dn: string, tag: string): string {
  const m = dn.match(new RegExp(`(?:^|,\\s*)${tag}=("[^"]+"|[^,]+)`))
  return m ? m[1].replace(/^"|"$/g, '').trim() : ''
}

export async function detectCryptoPro(): Promise<{
  available: boolean
  reason?: string
}> {
  if (typeof window === 'undefined' || !window.cadesplugin) {
    return {
      available: false,
      reason: 'Плагин «КриптоПро ЭЦП Browser plug-in» не обнаружен в этом браузере.',
    }
  }
  try {
    await window.cadesplugin
    if (typeof window.cadesplugin.CreateObjectAsync !== 'function') {
      return {
        available: false,
        reason: 'Обновите КриптоПро ЭЦП Browser plug-in (требуется async API).',
      }
    }
    return { available: true }
  } catch (err: unknown) {
    return {
      available: false,
      reason: err instanceof Error ? err.message : 'Ошибка инициализации КриптоПро.',
    }
  }
}

export async function listCryptoProCertificates(): Promise<CryptoProCert[]> {
  const check = await detectCryptoPro()
  if (!check.available || !window.cadesplugin) {
    throw new Error(check.reason || 'КриптоПро недоступен')
  }
  const cp = window.cadesplugin
  const store = await cp.CreateObjectAsync('CAdESCOM.Store')
  await store.Open(
    cp.CAPICOM_CURRENT_USER_STORE,
    cp.CAPICOM_MY_STORE,
    cp.CAPICOM_STORE_OPEN_MAXIMUM_ALLOWED,
  )
  const certs = await store.Certificates
  const validCerts = await certs.Find(cp.CAPICOM_CERTIFICATE_FIND_TIME_VALID)
  const count: number = await validCerts.Count

  const out: CryptoProCert[] = []
  for (let i = 1; i <= count; i++) {
    const cert = await validCerts.Item(i)
    const subjectName: string = await cert.SubjectName
    const issuerName: string = await cert.IssuerName
    const thumbprint: string = await cert.Thumbprint
    const validFrom: string = String(await cert.ValidFromDate)
    const validTo: string = String(await cert.ValidToDate)
    const cn = parseTag(subjectName, 'CN') || subjectName
    const inn =
      parseTag(subjectName, 'ИНН ЮЛ') ||
      parseTag(subjectName, 'ИНН') ||
      parseTag(subjectName, 'INNLE') ||
      parseTag(subjectName, 'INN') ||
      ''
    out.push({
      thumbprint,
      subjectName,
      issuerName,
      commonName: cn,
      inn,
      validFrom,
      validTo,
    })
  }
  await store.Close()
  return out
}

/**
 * Создаёт откреплённую подпись CAdES-BES (Base64 .sig) для переданного Base64-документа.
 */
export async function signBase64DetachedCades(
  thumbprint: string,
  contentBase64: string,
): Promise<string> {
  const check = await detectCryptoPro()
  if (!check.available || !window.cadesplugin) {
    throw new Error(check.reason || 'КриптоПро недоступен')
  }
  const cp = window.cadesplugin
  const store = await cp.CreateObjectAsync('CAdESCOM.Store')
  await store.Open(
    cp.CAPICOM_CURRENT_USER_STORE,
    cp.CAPICOM_MY_STORE,
    cp.CAPICOM_STORE_OPEN_MAXIMUM_ALLOWED,
  )
  const certs = await store.Certificates
  const found = await certs.Find(cp.CAPICOM_CERTIFICATE_FIND_SHA1_HASH, thumbprint)
  const count: number = await found.Count
  if (count < 1) {
    await store.Close()
    throw new Error(`Сертификат с отпечатком ${thumbprint} не найден`)
  }
  const cert = await found.Item(1)

  const signer = await cp.CreateObjectAsync('CAdESCOM.CPSigner')
  await signer.propset_Certificate(cert)
  await signer.propset_Options(cp.CAPICOM_CERTIFICATE_INCLUDE_WHOLE_CHAIN)

  const signedData = await cp.CreateObjectAsync('CAdESCOM.CadesSignedData')
  await signedData.propset_ContentEncoding(cp.CADESCOM_BASE64_TO_BINARY)
  await signedData.propset_Content(contentBase64)

  const signatureB64: string = await signedData.SignCades(signer, cp.CADESCOM_CADES_BES, true)
  await store.Close()
  return signatureB64
}

/**
 * Создаёт ПРИКРЕПЛЁННУЮ подпись CAdES-BES (attached Base64 без переводов строк) для UTF-8 строки.
 * Используется для авторизации в True API «Честный ЗНАК» (`POST /auth/simpleSignIn`)
 * напрямую с USB-токена УКЭП пользователя — без серверного КриптоПро.
 */
export async function signTextAttachedCades(
  thumbprint: string,
  plainText: string,
): Promise<string> {
  const check = await detectCryptoPro()
  if (!check.available || !window.cadesplugin) {
    throw new Error(check.reason || 'КриптоПро недоступен')
  }
  const utf8Bytes = new TextEncoder().encode(plainText)
  let binary = ''
  for (let i = 0; i < utf8Bytes.length; i++) binary += String.fromCharCode(utf8Bytes[i])
  const contentBase64 = window.btoa(binary)

  const cp = window.cadesplugin
  const store = await cp.CreateObjectAsync('CAdESCOM.Store')
  await store.Open(
    cp.CAPICOM_CURRENT_USER_STORE,
    cp.CAPICOM_MY_STORE,
    cp.CAPICOM_STORE_OPEN_MAXIMUM_ALLOWED,
  )
  const certs = await store.Certificates
  const found = await certs.Find(cp.CAPICOM_CERTIFICATE_FIND_SHA1_HASH, thumbprint)
  const count: number = await found.Count
  if (count < 1) {
    await store.Close()
    throw new Error(`Сертификат с отпечатком ${thumbprint} не найден`)
  }
  const cert = await found.Item(1)

  const signer = await cp.CreateObjectAsync('CAdESCOM.CPSigner')
  await signer.propset_Certificate(cert)
  await signer.propset_Options(cp.CAPICOM_CERTIFICATE_INCLUDE_WHOLE_CHAIN)

  const signedData = await cp.CreateObjectAsync('CAdESCOM.CadesSignedData')
  await signedData.propset_ContentEncoding(cp.CADESCOM_BASE64_TO_BINARY)
  await signedData.propset_Content(contentBase64)

  const signatureB64: string = await signedData.SignCades(signer, cp.CADESCOM_CADES_BES, false)
  await store.Close()
  return signatureB64.replace(/\s+/g, '')
}
