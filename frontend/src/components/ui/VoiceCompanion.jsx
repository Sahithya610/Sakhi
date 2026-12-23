import { motion, useReducedMotion } from 'motion/react'

const patterns = {
  idle: { duration: 4, scales: [1, 0.91, 1] },
  listening: { duration: 0.8, scales: [1, 0.4, 1.2, 1] },
  processing: { duration: 1.5, scales: [1, 0.25, 1] },
  responding: { duration: 1, scales: [1, 0.65, 1.3, 0.5, 1] },
}

export default function VoiceCompanion({ state = 'idle', children }) {
  const reduced = useReducedMotion()
  const { duration, scales } = patterns[state]

  return (
    <motion.span
      aria-hidden="true"
      className="grid aspect-square w-full place-items-center rounded-full bg-primary ring-8 ring-canvas/70 shadow-panel"
      animate={{ scale: reduced ? 1 : [1, 1.035, 1] }}
      transition={reduced ? { duration: 0 } : { duration: 4, repeat: Infinity }}
    >
      {children ?? <span className="flex h-full items-center justify-center gap-[6%] w-full">
        {[12, 25, 39, 25, 12].map((height, i) => (
          <motion.span
            key={i}
            className="w-[5%] rounded-full bg-canvas"
            style={{ height: height * 1.35 + '%' }}
            animate={{ scaleY: reduced ? 1 : scales }}
            transition={reduced ? { duration: 0 } : { duration, delay: i * 0.1, repeat: Infinity }}
          />
        ))}
      </span>}
    </motion.span>
  )
}
