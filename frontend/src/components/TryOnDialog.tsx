import { useEffect, useState } from 'react'
import { ApiError, api, message, track, type Offer, type Profile, type Tryon } from '../api'
import { when } from '../format'
import { useApp } from '../state'
import { Dialog } from './Dialog'
import { VisitButton } from './ProductCard'

const STEPS = ['Consent', 'Photo', 'Generate', 'Result']
const KEEP: Record<number, string> = { 1: '1 hour', 24: '24 hours', 168: '7 days' }
const FAIL: Record<string, string> = {
  quota_exceeded: 'You have used all try-ons for today. The limit resets tomorrow.',
  tryon_failed: 'The try-on service could not make a picture from this photo. Try a clear, front-facing photo. This attempt does not count.',
}

export function TryOnDialog({ offer, onClose }: { offer: Offer; onClose: () => void }) {
  const { options, toast } = useApp()
  const [ok, setOk] = useState(false)
  const [step, setStep] = useState(0)
  const [photo, setPhoto] = useState<{ file: File; url: string } | null>(null)
  const [job, setJob] = useState<Tryon>()
  const [err, setErr] = useState('')
  const [keep, setKeep] = useState(24)
  const mock = options?.tryon_provider !== 'google'

  useEffect(() => {
    track('tryon_opened', offer.offer_id)
    api<Profile>('/profile').then((p) => setKeep(p.preferences.photo_retention_hours ?? 24), () => undefined)
  }, [offer.offer_id])
  useEffect(() => () => { if (photo) URL.revokeObjectURL(photo.url) }, [photo])

  const jobId = job?.job_id, pending = job?.status === 'queued' || job?.status === 'running'
  useEffect(() => {
    if (!jobId || !pending) return
    const h = setInterval(async () => {
      try {
        const j = await api<Tryon>(`/try-on/${jobId}`)
        setJob(j)
        if (j.status === 'completed') setStep(3)
        if (j.status === 'failed') { setErr(FAIL[j.error_code ?? ''] ?? FAIL.tryon_failed); setStep(1) }
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) { setErr(e.message); setStep(1); setJob(undefined) }
      }
    }, 1000)
    return () => clearInterval(h)
  }, [jobId, pending])

  const pick = (f: File | undefined) => {
    setErr('')
    setPhoto(null)
    if (!f) return
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(f.type)) return setErr('Please choose a JPG, PNG or WebP photo.')
    if (f.size > 10 * 1024 * 1024) return setErr('That photo is larger than 10 MB.')
    setPhoto({ file: f, url: URL.createObjectURL(f) })
  }
  const run = async () => {
    if (!photo) return
    setErr('')
    setStep(2)
    const b = new FormData()
    b.set('offer_id', offer.offer_id)
    b.set('consent', 'true')
    b.set('photo', photo.file)
    try { setJob(await api<Tryon>('/try-on', { body: b })) } catch (e) { setErr(message(e)); setStep(1) }
  }
  const del = async () => {
    try { await api('/profile/photo', { method: 'DELETE' }); toast('Your photos and try-on pictures were deleted'); onClose() } catch (e) { setErr(message(e)) }
  }

  return (
    <Dialog title="Virtual try-on" onClose={onClose}>
      <div className="steps">{STEPS.map((s, i) => <span key={s} className={i === step ? 'on' : ''} aria-current={i === step ? 'step' : undefined}>{s}</span>)}</div>
      {step === 0 && <>
        <p>We make a picture of <b>{offer.title}</b> on a photo of you. Before you choose a photo:</p>
        <ul>
          <li><b>Purpose:</b> your photo is used only for this picture.</li>
          <li><b>Who gets it:</b> {mock ? 'nobody else. This is a demo, so the picture is made on our own server.' : 'your photo and the product image are sent to Google Cloud Virtual Try-On, which has its own retention terms.'}</li>
          <li><b>Storage:</b> private, and deleted after <b>{KEEP[keep]}</b>. You can change this in your profile.</li>
          <li><b>Your control:</b> you can delete it at any time.</li>
        </ul>
        <label className="okc"><input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} /> I agree to use my photo for this try-on. It is a photo of me, or I have permission to use it.</label>
        <div className="ract" style={{ marginTop: 16 }}><button className="btn pri" type="button" disabled={!ok} onClick={() => setStep(1)}>Continue</button><button className="btn" type="button" onClick={onClose}>Cancel</button></div>
      </>}
      {step === 1 && <>
        <p>Choose a clear, front-facing photo that shows your body. JPG, PNG or WebP, up to 10 MB.</p>
        <div className="fld" style={{ marginTop: 12 }}><label htmlFor="photo">Your photo</label><input id="photo" type="file" accept="image/jpeg,image/png,image/webp" onChange={(e) => pick(e.target.files?.[0])} /></div>
        {err && <p className="err" role="alert" style={{ marginTop: 8 }}>{err}</p>}
        {photo && <img src={photo.url} alt="Preview of your chosen file" style={{ maxWidth: 200, borderRadius: 10, marginTop: 12 }} />}
        <p className="mut sm" style={{ marginTop: 12 }}>You can make {options?.tryon_daily_limit ?? 3} try-ons a day.</p>
        <div className="ract" style={{ marginTop: 14 }}><button className="btn pri" type="button" disabled={!photo} onClick={run}>Make picture</button><button className="btn" type="button" onClick={onClose}>Cancel</button></div>
      </>}
      {step === 2 && <p role="status">{job?.status === 'running' ? 'Making your picture…' : 'Uploading and waiting for a free slot…'} This can take up to a minute.</p>}
      {step === 3 && job?.output_url && <>
        <div className="vtog">
          <div><p className="lbl">Your photo</p><div className="vbox">{job.input_url && <img src={job.input_url} alt="The one you uploaded" />}</div></div>
          <div><p className="lbl">Try-on picture</p><div className="vbox"><img src={job.output_url} alt={`Try-on with ${offer.title}`} />{!job.is_mock && <span className="vlab">AI picture. Real fit, size and color can differ.</span>}</div></div>
        </div>
        <p className="sm" style={{ marginTop: 12 }}>Both pictures are deleted by <b>{when(job.expires_at)}</b>. Try-ons left today: {job.remaining_today}.</p>
        {err && <p className="err" role="alert">{err}</p>}
        <div className="ract" style={{ marginTop: 14 }}><button className="btn" type="button" onClick={del}>Delete my photos now</button><VisitButton offer={offer} primary /></div>
      </>}
    </Dialog>
  )
}
