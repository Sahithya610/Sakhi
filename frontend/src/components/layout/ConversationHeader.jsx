import { useTranslation } from '../../i18n/language'
import { useRef } from 'react'
import { MessageSquarePlus } from 'lucide-react'
import Logo from '../ui/Logo'
import Button from '../ui/Button'

export default function ConversationHeader({ onReset, voiceMode, disabled = false }) {
  const t = useTranslation()
  const dialog = useRef(null)

  return (
    <header className="flex items-center justify-between gap-2 border-b border-ink/15 pb-3">
      <div className="flex items-center gap-2">
        <span aria-hidden="true" className="flex shrink-0 [&_img]:size-10"><Logo iconOnly /></span>
        <div>
          <h1 className="text-xl">{t("Sakhi")}</h1>
          {voiceMode ? (
            <p className="flex items-center gap-2 text-sm font-medium">
              <span aria-hidden="true" className="size-2.5 rounded-full bg-support ring-1 ring-ink/30" />
              {t("Voice mode")}
            </p>
          ) : <p className="text-sm">{t("I'm here to listen.")}</p>}
        </div>
      </div>
      <button
        type="button"
        onClick={() => dialog.current.showModal()}
        aria-label={t("New conversation")}
        disabled={disabled}
        title={t("New conversation")}
        className="flex min-h-12 min-w-12 shrink-0 cursor-pointer items-center justify-center gap-2 rounded-full bg-white text-action ring-1 ring-ink/15 hover:bg-accent sm:px-4"
      >
        <MessageSquarePlus aria-hidden="true" size={20} />
        <span className="hidden font-bold sm:inline">{t("New conversation")}</span>
      </button>

      <dialog
        ref={dialog}
        aria-labelledby="reset-title"
        aria-describedby="reset-description"
        className="m-auto w-[calc(100%-2rem)] max-w-sm rounded-panel bg-canvas p-6 text-ink backdrop:bg-ink/40"
      >
        <h2 id="reset-title" className="text-xl">{t("Start a new conversation?")}</h2>
        <p id="reset-description" className="my-4">{t("This will clear your messages and any unfinished draft.")}</p>
        <div className="flex flex-wrap gap-3">
          <Button variant="secondary" onClick={() => dialog.current.close()}>{t("Cancel")}</Button>
          <Button onClick={onReset}>{t("Start new")}</Button>
        </div>
      </dialog>
    </header>
  )
}
