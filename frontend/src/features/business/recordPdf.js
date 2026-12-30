// One JPEG on one portrait A4 page. All offsets are byte counts, including the image.
export function a4Pdf(jpeg, width, height) {
  const pageWidth = 595.28
  const pageHeight = 841.89
  const scale = Math.min((pageWidth - 70) / width, (pageHeight - 70) / height)
  const w = width * scale
  const h = height * scale
  const draw = `q ${w} 0 0 ${h} ${(pageWidth - w) / 2} ${pageHeight - 35 - h} cm /Record Do Q\n`
  const parts = []
  const offsets = []
  let size = 0
  function append(part) {
    parts.push(part)
    size += typeof part === 'string' ? part.length : part.size
  }
  function object(...body) {
    offsets.push(size)
    append(`${offsets.length} 0 obj\n`)
    body.forEach(append)
    append('\nendobj\n')
  }
  append('%PDF-1.4\n')
  object('<< /Type /Catalog /Pages 2 0 R >>')
  object('<< /Type /Pages /Kids [3 0 R] /Count 1 >>')
  object(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${pageWidth} ${pageHeight}]
    /Resources << /XObject << /Record 4 0 R >> >> /Contents 5 0 R >>`)
  object(`<< /Type /XObject /Subtype /Image /Width ${width} /Height ${height}
    /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${jpeg.size} >>\nstream\n`,
    jpeg, '\nendstream')
  object(`<< /Length ${draw.length} >>\nstream\n${draw}endstream`)
  const start = size
  append('xref\n0 6\n0000000000 65535 f \n')
  for (const offset of offsets) append(String(offset).padStart(10, '0') + ' 00000 n \n')
  append(`trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${start}\n%%EOF\n`)
  return new Blob(parts, { type: 'application/pdf' })
}

// Use the browser's line breaks and draw each whole line together for Indic shaping.
function paintText(ctx, node, style, origin) {
  const range = document.createRange()
  const lines = new Map()
  for (let i = 0; i < node.length; i++) {
    range.setStart(node, i)
    range.setEnd(node, i + 1)
    const rect = range.getBoundingClientRect()
    if (!lines.has(rect.top)) lines.set(rect.top, { rect, text: '' })
    lines.get(rect.top).text += node.data[i]
  }
  ctx.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`
  ctx.fillStyle = style.color
  ctx.textBaseline = 'middle'
  for (const { rect, text } of lines.values()) {
    ctx.fillText(text, rect.left - origin.left, rect.top - origin.top + rect.height / 2)
  }
}

export async function captureRecord(record) {
  const origin = record.getBoundingClientRect()
  const canvas = document.createElement('canvas')
  // Allow for glyphs extending beyond their CSS boxes at the page edges.
  const inset = 6
  const ratio = Math.min(3, 4096 / (origin.height + inset * 2))
  canvas.width = Math.ceil((origin.width + inset * 2) * ratio)
  canvas.height = Math.ceil((origin.height + inset * 2) * ratio)
  const ctx = canvas.getContext('2d')
  ctx.fillStyle = 'white'
  ctx.fillRect(0, 0, canvas.width, canvas.height)
  ctx.scale(ratio, ratio)
  ctx.translate(inset, inset)
  function paint(element) {
    const style = getComputedStyle(element)
    const rect = element.getBoundingClientRect()
    const x = rect.left - origin.left
    const y = rect.top - origin.top
    if (element.tagName === 'IMG') {
      ctx.drawImage(element, x, y, rect.width, rect.height)
      return
    }
    if (element === record || element.tagName === 'SECTION') {
      ctx.beginPath()
      ctx.roundRect(x, y, rect.width, rect.height, parseFloat(style.borderRadius))
      ctx.fillStyle = style.backgroundColor
      ctx.fill()
      if (element !== record) {
        ctx.lineWidth = parseFloat(style.borderTopWidth)
        ctx.strokeStyle = style.borderTopColor
        ctx.stroke()
      }
    }
    if (element.tagName !== 'SECTION' && parseFloat(style.borderTopWidth)) {
      ctx.fillStyle = style.borderTopColor
      ctx.fillRect(x, y, rect.width, parseFloat(style.borderTopWidth))
    }
    for (const child of element.childNodes) {
      if (child.nodeType === Node.ELEMENT_NODE) paint(child)
      else if (child.nodeType === Node.TEXT_NODE && child.data.trim()) paintText(ctx, child, style, origin)
    }
  }
  paint(record)
  const jpeg = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.96))
  if (!jpeg) throw new Error('PDF capture failed')
  return a4Pdf(jpeg, canvas.width, canvas.height)
}

export function downloadRecord(pdf, report) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(pdf)
  const period = [report.start_date, report.end_date || report.generated_at.slice(0, 10)].filter(Boolean)
  link.download = 'SAKHI-business-record-' + period.join('_') + '.pdf'
  document.body.append(link)
  try {
    link.click()
  } finally {
    link.remove()
    setTimeout(() => URL.revokeObjectURL(link.href), 30000)
  }
}
