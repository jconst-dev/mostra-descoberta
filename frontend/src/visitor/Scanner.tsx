/** Camera QR reader (jsQR, bundled locally) with a manual code fallback. */
import jsQR from 'jsqr'
import { useEffect, useRef, useState } from 'react'
import { Button, Message, TextInput } from '../ui'

export function standFromText(text: string): string | null {
  const t = text.trim()
  const m = t.match(/[#&]t=([A-Za-z0-9]+)/)
  if (m) return m[1].toUpperCase()
  if (/^[A-Za-z0-9]{5,8}$/.test(t)) return t.toUpperCase()
  return null
}

export function Scanner({ onCode, onCancel }: { onCode: (stand: string) => void; onCancel: () => void }) {
  const video = useRef<HTMLVideoElement>(null)
  const [camError, setCamError] = useState<string | null>(window.isSecureContext ? null : 'A câmera só funciona em endereço seguro (https ou localhost). Digite o código do cartaz.')
  const [manual, setManual] = useState('')
  const [hint, setHint] = useState('')

  useEffect(() => {
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) return
    let stream: MediaStream | null = null
    let raf = 0
    let stopped = false
    const canvas = document.createElement('canvas')
    const ctx = canvas.getContext('2d', { willReadFrequently: true })
    const tick = () => {
      const v = video.current
      if (stopped || !v || !ctx) return
      if (v.readyState === v.HAVE_ENOUGH_DATA) {
        canvas.width = v.videoWidth; canvas.height = v.videoHeight
        ctx.drawImage(v, 0, 0)
        const code = jsQR(ctx.getImageData(0, 0, canvas.width, canvas.height).data, canvas.width, canvas.height)
        if (code?.data) {
          const stand = standFromText(code.data)
          if (stand) { onCode(stand); return }
          setHint('Este QR não é de um estande. Aponte para o QR do cartaz do projeto.')
        }
      }
      raf = requestAnimationFrame(tick)
    }
    navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' }, audio: false })
      .then(s => {
        stream = s
        if (video.current) { video.current.srcObject = s; void video.current.play(); raf = requestAnimationFrame(tick) }
      })
      .catch(() => setCamError('Não foi possível usar a câmera (permissão negada ou indisponível). Digite o código do cartaz.'))
    return () => { stopped = true; cancelAnimationFrame(raf); stream?.getTracks().forEach(t => t.stop()) }
  }, [onCode])

  return (
    <div className="flex flex-col gap-3">
      {!camError && <video ref={video} className="aspect-square w-full rounded-lg bg-black object-cover" muted playsInline aria-label="Imagem da câmera para ler o QR do estande" />}
      <Message tone="warn">{camError}</Message>
      <Message tone="info">{hint}</Message>
      <form className="flex flex-col gap-2" onSubmit={e => { e.preventDefault(); const s = standFromText(manual); if (s) onCode(s); else setHint('Código inválido: use as letras e números do cartaz.') }}>
        <TextInput label="Ou digite o código do cartaz" value={manual} onChange={e => setManual(e.target.value)} autoCapitalize="characters" autoComplete="off" maxLength={16} />
        <div className="flex gap-2"><Button type="submit">Abrir projeto</Button><Button type="button" variant="ghost" onClick={onCancel}>Voltar</Button></div>
      </form>
    </div>
  )
}
