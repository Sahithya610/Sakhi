import { useTranslation } from '../../i18n/language'
import { CheckCircle, ChevronRight, Clock, Coins, HelpCircle } from 'lucide-react'

const icons = [CheckCircle, Clock, Coins]

const colors = ['bg-accent', 'bg-support', 'bg-highlight']

export default function ClarificationOptions({ options, onSelect, selected }) {
  const t = useTranslation()
  return (
    <div role="group" aria-label={t("Suggested answers")} className="grid gap-2 p-1">
      {options.map((answer, index) => {
        const Icon = answer.icon ?? icons[index] ?? HelpCircle
        const value = answer.value ?? answer
        return (
          <button
            type="button"
            key={value}
            aria-pressed={selected === value}
            onClick={() => onSelect(answer)}
            className="flex min-h-12 cursor-pointer items-center gap-3 rounded-2xl border border-ink/20 bg-white px-3 py-2 text-left font-medium text-ink hover:border-action aria-pressed:border-action aria-pressed:bg-accent/60 disabled:cursor-default"
          >
            <span className={`shrink-0 rounded-full p-2 ${colors[index % colors.length]}`}>
              <Icon size={19} aria-hidden="true" />
            </span>
            <span className="min-w-0 font-bold">{answer.raw ? answer.label : t(answer.label ?? answer)}
              {answer.description && <span className="block text-sm font-normal">{answer.raw ? answer.description : t(answer.description)}</span>}
            </span>
            <ChevronRight size={18} className="ml-auto shrink-0 text-action" aria-hidden="true" />
          </button>
        )
      })}
    </div>
  )
}
