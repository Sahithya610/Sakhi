import { CheckCircle, ChevronRight, Clock, Coins, HelpCircle } from 'lucide-react'

const icons = [CheckCircle, Clock, Coins]

export default function ClarificationOptions({ options, onSelect }) {
  return (
    <div role="group" aria-label="Suggested answers" className="mt-1 grid max-w-sm gap-1.5 p-1 text-sm sm:mt-2 sm:ml-10 sm:gap-2 sm:text-base">
      {options.map((answer, index) => {
        const Icon = icons[index] ?? HelpCircle
        return (
          <button
            type="button"
            key={answer}
            onClick={() => onSelect(answer)}
            className="flex min-h-12 cursor-pointer items-center gap-2 rounded-2xl border border-ink/20 bg-white px-3 py-2 text-left font-medium text-ink hover:border-action active:bg-accent"
          >
            <Icon size={18} className="shrink-0" aria-hidden="true" />
            {answer}
            <ChevronRight size={18} className="ml-auto shrink-0 text-action" aria-hidden="true" />
          </button>
        )
      })}
    </div>
  )
}
