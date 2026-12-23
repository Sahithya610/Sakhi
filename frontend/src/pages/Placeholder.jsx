import { ArrowLeft } from 'lucide-react'
import Button from '../components/ui/Button'

export default function Placeholder({ item, navigate }) {
  const Icon = item.icon
  return (
    <section className={`rounded-panel p-7 sm:p-14 ${item.color}`}>
      <Icon size={42} aria-hidden="true" />
      <h1 className="mt-5 text-3xl sm:text-5xl">{item.name}</h1>
      <p className="mt-3 text-lg">{item.description}</p>
      <p className="my-6">This feature is still in development.
        {item.name === 'Understand' && ' Voice and text input are not available yet.'}
      </p>
      <Button variant="secondary" onClick={() => navigate('Home')}>
        <ArrowLeft aria-hidden="true" size={18} /> Back home
      </Button>
    </section>
  )
}
