import { createContext, useContext, useMemo } from 'react'
import { translate } from './translate.js'

export const Language = createContext('en-IN')

export function useTranslation() {
  const locale = useContext(Language)
  return useMemo(() => Object.assign(translate.bind(null, locale), { locale }), [locale])
}
