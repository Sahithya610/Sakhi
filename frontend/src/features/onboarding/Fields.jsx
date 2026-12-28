import { useTranslation } from '../../i18n/language'
import { useState } from 'react'
import { Box, Check, CircleEllipsis, Droplet, PackageOpen, ShoppingBag, Weight } from 'lucide-react'
import { cashAmount, units, validName } from './answers'

const icons = [PackageOpen, Box, ShoppingBag, Weight, Droplet, CircleEllipsis]

export function Field({ name, label, placeholder, value, change, helper }) {
  const t = useTranslation()
  const [touched, setTouched] = useState(false)
  const money = name === 'cash'
  const invalid = money ? value !== '' && cashAmount(value) === null : !validName(value)
  const showError = invalid && (touched || value.length > 0)
  const error = money
    ? 'Enter a non-negative amount with up to 16 whole digits and 2 decimal places.'
    : 'Enter a name of 1 to 120 characters, including at least one non-space character.'

  return (
    <div className="text-left">
      <label htmlFor={name} className="font-bold">{t(label)}</label>
      <div className={`mt-2 flex items-center rounded-2xl border bg-white px-4 focus-within:border-action focus-within:ring-4 focus-within:ring-primary/20 ${showError ? 'border-action' : 'border-ink/35'}`}>
        {money && <span aria-hidden="true" className="mr-3 border-r border-ink/20 pr-3 text-xl">₹</span>}
        <input id={name} value={value} autoComplete="off" required={!money}
          inputMode={money ? 'decimal' : 'text'} placeholder={t(placeholder)}
          className="min-h-14 min-w-0 flex-1 outline-none placeholder:text-ink/65"
          aria-invalid={showError} aria-describedby={name + '-hint'}
          onBlur={() => setTouched(true)} onChange={event => change(name, event.target.value)} />
      </div>
      <p id={name + '-hint'} aria-live="polite"
        className={`mt-2 text-sm leading-relaxed empty:hidden ${showError ? 'text-action' : 'text-ink/80'}`}>
        {t(showError ? error : helper)}
      </p>
    </div>
  )
}

export function ProductFields({ answers, change }) {
  const t = useTranslation()
  return (
    <>
      <Field name="product" label={t("Product name")} placeholder={t("For example, mango pickle")}
        value={answers.product} change={change} />
      <fieldset className="mt-5 text-left">
        <legend className="font-bold">{t("How do you usually count it?")}</legend>
        <div className="setup-units">
          {units.map((unit, index) => {
            const Icon = icons[index]
            return (
              <label key={unit} className="relative cursor-pointer">
                <input type="radio" name="unit" value={unit} checked={answers.unit === unit}
                  onChange={() => change('unit', unit)} className="peer sr-only" />
                <span className="flex flex-col items-center justify-center gap-1 rounded-2xl border border-ink/25 bg-white text-sm font-bold">
                  <Icon size={20} aria-hidden="true" />{t(unit)}
                </span>
                {answers.unit === unit && <Check size={15} aria-hidden="true" className="absolute top-2 right-2 text-action" />}
              </label>
            )
          })}
        </div>
      </fieldset>
      {answers.unit === 'Other' && <div className="mt-4">
        <Field name="customUnit" label={t("Your unit")} placeholder={t("For example, boxes")}
          value={answers.customUnit} change={change} />
      </div>}
      <p className="mt-3 text-left text-sm">{t("We'll start with one product for now.")}</p>
    </>
  )
}
