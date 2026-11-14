// QR code for the mobile join link: qrcode-generator (MIT, no dependencies) computes the modules; we draw them as one
// SVG path in React (no innerHTML). Error correction M: readable from a projector or a laptop screen at a distance.

import qrcode from 'qrcode-generator'

export function qrMatrix(text: string): boolean[][] {
  const qr = qrcode(0, 'M')
  qr.addData(text, 'Byte')
  qr.make()
  const n = qr.getModuleCount()
  return Array.from({ length: n }, (_, r) => Array.from({ length: n }, (_, c) => qr.isDark(r, c)))
}

/** One path of unit squares, offset by the quiet zone `margin` (4 modules by the standard). */
export function qrPath(m: boolean[][], margin = 4): { d: string; size: number } {
  const parts: string[] = []
  m.forEach((row, r) => row.forEach((dark, c) => { if (dark) parts.push(`M${c + margin} ${r + margin}h1v1h-1z`) }))
  return { d: parts.join(''), size: m.length + margin * 2 }
}
