export default function Button({ variant = 'primary', type = 'button', onClick, children, disabled = false, className = '' }) {
  const colors = variant === 'secondary'
    ? 'border border-ink bg-canvas hover:bg-support'
    : 'bg-action text-white hover:bg-action-hover'

  return (
    <button
      type={type}
      disabled={disabled}
      onClick={onClick}
      className={`sakhi-action inline-flex min-h-12 cursor-pointer items-center justify-center gap-2 rounded-full px-5 font-bold transition-colors motion-reduce:transition-none ${colors} ${className}`}
    >
      {children}
    </button>
  )
}
