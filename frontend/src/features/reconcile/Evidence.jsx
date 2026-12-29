import { useTranslation } from '../../i18n/language'

export default function Evidence({ draft, original, sale }) {
  const t = useTranslation()
  const entries = Object.entries(original?.provenance ?? draft.provenance ?? {})
  const supplied = Object.entries(sale?.supplied ?? {}).filter(([, value]) => value != null)
  return (
    <details className="text-sm [overflow-wrap:anywhere]">
      <summary className="cursor-pointer font-bold text-action">{t("Original details and evidence")}</summary>
      <ul className="mt-2 space-y-1">
        {draft.extracted_product_name && <li>{t("Product mentioned ·")} {draft.extracted_product_name}</li>}
        {entries.map(([field, source]) => (
          <li key={field}>
            {t(field.replaceAll('_', ' '))} · {t(source.state)}
            {source.evidence && ' · ' + source.evidence}
            {draft.provenance?.[field]?.state === 'confirmed' && t(' · Reviewed')}
          </li>
        ))}
        {supplied.map(([field, value]) => <li key={field}>{t("Original")} {t(field.replaceAll('_', ' '))} · {value}</li>)}
        {sale?.derived_total != null && <li>{t("Original calculated total · ₹")}{sale.derived_total}</li>}
        {draft.ambiguities?.map((note, index) => <li key={index}>{note}</li>)}
      </ul>
    </details>
  )
}
