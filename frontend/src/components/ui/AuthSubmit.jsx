import { ArrowRight, LoaderCircle } from 'lucide-react'

export default function AuthSubmit({ disabled, pending = false, children }) {
  return (
    <button type="submit" disabled={disabled || pending} aria-busy={pending}
      className="flex min-h-14 w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-action font-bold text-white enabled:hover:bg-action-hover disabled:cursor-not-allowed disabled:bg-accent disabled:text-ink motion-safe:transition motion-safe:enabled:active:scale-[.98]">
      {children}
      {pending ? <LoaderCircle className="motion-safe:animate-spin" aria-hidden="true" />
        : <ArrowRight size={19} aria-hidden="true" />}
    </button>
  )
}
