export default function Button({ variant = 'primary', onClick, children }) {
  const colors = variant === 'secondary'
    ? 'border border-ink bg-canvas hover:bg-support'
    : 'bg-action text-white hover:bg-action-hover'

  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex min-h-12 cursor-pointer items-center justify-center gap-2 rounded-full px-5 font-bold transition-colors motion-reduce:transition-none ${colors}`}
    >
      {children}
    </button>
  )
}
