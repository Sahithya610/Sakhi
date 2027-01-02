import { decisionText } from '../../i18n/translate.js'
import { formatDecimal } from '../business/format.js'

const titles = {
  feasible: 'This order looks manageable.',
  conditional: 'This could work if you address these points.',
  infeasible: 'The current plan won’t work.',
  unknown: 'We need more details to check this order.',
}

// Explain the server decision without recomputing eligibility or balances.
export function guidance({ result, accepted, stale, refreshFailed, product, needsRecount, reassessed }, t) {
  const { feasibility_status: status, capacity_assessment: capacity, reason_codes: codes = [] } = result
  if (refreshFailed) return {
    title: t('Check this order again'), why: [], action: 'refresh', options: [], provisional: true,
    step: t('These readings may be out of date. Reassess before continuing.'),
  }
  if (needsRecount || codes.includes('unresolved_stock') || result.inputs.unresolved_stock) return {
    title: t('Check the stock count first.'), action: 'stock', options: [], provisional: true,
    why: [t('The amount to make, material costs and funding may change after the count.')],
    step: t(needsRecount ? 'Stock changed. Please count again.' : 'Review the stock difference here. Your order will stay open.'),
  }
  const title = t(titles[status])
  const gap = result.cash_shortfall
  const needed = result.additional_production_required
  const why = []
  if (needed?.value != null && needed.state !== 'unknown' && !result.inputs.unresolved_stock) {
    why.push(Number(needed.value) > 0
      ? t('You still need to make {count} {unit}.', { count: formatDecimal(needed.value), unit: product.unit })
      : t('You have enough stock for this order.'))
  }
  const short = gap?.value != null && gap.state !== 'unknown' && Number(gap.value) > 0
  if (short) why.push(t('You need {amount} more for materials.', { amount: formatDecimal(gap.value, true) }))
  else if (gap?.value != null && gap.state !== 'unknown' && Number(gap.value) === 0) {
    why.push(t('No extra money is needed for materials.'))
  }
  if (capacity === 'unknown') why.push(t('We don’t know how much you can make each day.'))
  if (capacity === 'insufficient') why.push(t('There isn’t enough time to finish the work.'))
  if (capacity === 'sufficient' && Number(needed?.value) > 0) why.push(t('The work fits your current schedule.'))
  for (const condition of result.conditions) {
    if (short && condition.startsWith('Additional material funding required:')) continue
    if (capacity === 'unknown' && condition === 'Confirm daily production capacity and the delivery schedule.') continue
    if (capacity === 'insufficient' && condition === 'Production cannot fit the recorded schedule.') continue
    why.push(decisionText(t, condition))
  }

  const advance = short && Number(result.suggested_advance) > 0
    ? t('Ask the customer for an advance of {amount}.', { amount: formatDecimal(result.suggested_advance, true) })
    : null
  let action
  let step
  if (stale && !reassessed) {
    action = 'revise'
    step = t('The original decision has changed. Review the details and make a fresh pending order check before accepting.')
  } else if (status === 'infeasible') {
    step = t('Discuss a different delivery plan with the customer.')
    if (!accepted) action = 'revise'
  } else if (codes.includes('other_commitments') || codes.includes('overdue_commitment')) {
    step = t('Check the other orders you have promised first.')
  } else if (codes.includes('unknown_cost') || codes.includes('estimated_cost')) {
    step = t('Check your batch size and material cost.')
    action = 'costs'
  } else if (codes.includes('unknown_cash') && result.available_cash?.value == null) {
    step = t('Available cash is unknown because opening cash hasn’t been confirmed.')
    action = 'cash'
  } else if (advance && status === 'conditional') {
    step = advance
  } else if (short) {
    step = t('Find the extra money for materials before going ahead.')
  } else if (capacity === 'unknown' || codes.includes('estimated_capacity')) {
    step = t('Enter how much you can make each day.')
    action = 'costs'
  } else if (stale) {
    action = 'revise'
    step = t('The original decision has changed. Review the details and make a fresh pending order check before accepting.')
  } else if (status === 'feasible' && !accepted) {
    action = 'accept'
    step = t('Check the order details before you agree.')
  } else {
    step = t('Check this order again if anything changes.')
    action = 'refresh'
  }
  // Only explain options the backend actually offered. Minimum production
  // time alone cannot guarantee that moving a deadline resolves a conflict.
  const options = result.alternatives.map(item => {
    if (item.startsWith('Consider reducing the order to ') && result.maximum_affordable_quantity != null) {
      return t('Ask if the customer can take {count} {unit} instead.', {
        count: formatDecimal(result.maximum_affordable_quantity), unit: product.unit,
      })
    }
    if (item.startsWith('Allow at least ') && result.minimum_production_days != null) {
      return t('Allow at least {days} days to make this and earlier orders.', { days: result.minimum_production_days })
    }
    if (advance && item.startsWith('Consider asking for an advance of ')) return advance
    return decisionText(t, item)
  })
  if (advance && !options.includes(advance)) options.push(advance)
  return { title, why, action, step, options: options.filter(item => item !== step) }
}
