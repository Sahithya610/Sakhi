import { useTranslation } from '../../i18n/language'
import Logo from './Logo'
import SpeakerControl from './SpeakerControl'

export default function MessageBubble({ id, role, text, speech, children, answer = false }) {
  const t = useTranslation()
  const assistant = role === 'assistant'
  const style = assistant
    ? 'rounded-bl-md border border-ink/15 bg-white'
    : 'rounded-br-md bg-accent'

  return (
    <div className={`flex items-end gap-2 ${assistant ? 'justify-start' : 'justify-end'}`}>
      {assistant && <span aria-hidden="true" className="flex shrink-0 [&_img]:size-8"><Logo iconOnly /></span>}
      <div className={`max-w-[82%] rounded-2xl px-4 py-3 text-ink [overflow-wrap:anywhere] ${style}`}>
        <p className={answer
          ? 'whitespace-pre-wrap rounded-xl bg-accent/40 p-3 font-semibold leading-8 tabular-nums'
          : 'whitespace-pre-wrap'}>
          <span className="sr-only">{t(assistant ? 'Sakhi' : 'You')}: </span>
          {text}
        </p>
        {children}
        {assistant && speech && <SpeakerControl id={id} text={text} speech={speech} />}
      </div>
    </div>
  )
}
