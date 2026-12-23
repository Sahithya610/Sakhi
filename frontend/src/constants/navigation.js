import { House, MessagesSquare, ArrowLeftRight, Signpost, Store } from 'lucide-react'

export const features = [
  { name: 'Understand', icon: MessagesSquare, color: 'bg-accent', description: 'Turn everyday words into clarity.' },
  { name: 'Reconcile', icon: ArrowLeftRight, color: 'bg-support', description: 'Find and fix differences in your business records.' },
  { name: 'Decide', icon: Signpost, color: 'bg-highlight', description: 'Take your next step confidently.' },
]

export const navigation = [
  { name: 'Home', icon: House },
  ...features,
  { name: 'My Business', icon: Store, color: 'bg-support', description: 'Your confirmed transactions will appear here.' },
]
