import { useEffect, useMemo, useRef, useState } from 'react'

function formatTime(value) {
  if (value == null || Number.isNaN(Number(value))) {
    return '—'
  }
  return `${Number(value).toFixed(1)}s`
}

function BoxedImage({ src, alt, findings }) {
  const imageRef = useRef(null)
  const [metrics, setMetrics] = useState({ width: 0, height: 0, naturalWidth: 1, naturalHeight: 1 })

  function measure() {
    const image = imageRef.current
    if (!image) {
      return
    }
    setMetrics({
      width: image.clientWidth,
      height: image.clientHeight,
      naturalWidth: image.naturalWidth || 1,
      naturalHeight: image.naturalHeight || 1,
    })
  }

  useEffect(() => {
    measure()
    window.addEventListener('resize', measure)
    return () => window.removeEventListener('resize', measure)
  }, [src])

  const scaleX = metrics.width / metrics.naturalWidth
  const scaleY = metrics.height / metrics.naturalHeight

  return (
    <div className="evidence-stage">
      <img ref={imageRef} className="media-preview" src={src} alt={alt} onLoad={measure} />
      {findings
        .filter((finding) => finding.box && finding.box.w && finding.box.h)
        .map((finding) => (
          <div
            key={finding.id}
            className={`evidence-box evidence-box-${finding.kind} review-${finding.review_status || 'pending'}`}
            style={{
              left: Number(finding.box.x) * scaleX,
              top: Number(finding.box.y) * scaleY,
              width: Number(finding.box.w) * scaleX,
              height: Number(finding.box.h) * scaleY,
            }}
            title={`${finding.kind}: ${finding.text || ''}`}
          >
            <span>{finding.text || finding.kind}</span>
          </div>
        ))}
    </div>
  )
}

function FindingActions({ finding, canReview, reviewingId, onReview }) {
  if (!canReview) {
    return <p className="meta">Review: {finding.review_status || 'pending'}</p>
  }
  return (
    <div className="evidence-actions">
      <button
        type="button"
        disabled={reviewingId === finding.id}
        onClick={() => onReview(finding.id, 'confirmed')}
      >
        Confirm
      </button>
      <button
        type="button"
        className="ghost-button"
        disabled={reviewingId === finding.id}
        onClick={() => onReview(finding.id, 'rejected')}
      >
        Reject
      </button>
    </div>
  )
}

export default function EvidenceViewer({ asset, canReview, reviewingId, onReview }) {
  const mediaRef = useRef(null)
  const [currentTime, setCurrentTime] = useState(0)
  const findings = asset.findings || []
  const keyframes = asset.keyframes || []
  const transcripts = findings.filter((finding) => finding.kind === 'transcript')
  const visualFindings = findings.filter((finding) => finding.kind !== 'transcript')

  const activeKeyframe = useMemo(() => {
    if (!keyframes.length) {
      return null
    }
    let chosen = keyframes[0]
    for (const frame of keyframes) {
      if (Number(frame.start_sec) <= currentTime + 0.001) {
        chosen = frame
      }
    }
    return chosen
  }, [keyframes, currentTime])

  const activeBoxes = useMemo(() => {
    if (asset.type === 'image') {
      return visualFindings
    }
    if (!activeKeyframe) {
      return []
    }
    const start = Number(activeKeyframe.start_sec)
    return visualFindings.filter((finding) => Number(finding.start_sec) === start)
  }, [asset.type, visualFindings, activeKeyframe])

  function jumpTo(seconds) {
    const player = mediaRef.current
    if (!player || seconds == null) {
      return
    }
    player.currentTime = Number(seconds)
    player.play?.()
    setCurrentTime(Number(seconds))
  }

  return (
    <div className="evidence-viewer">
      <h3>Evidence viewer</h3>
      {asset.type === 'image' && asset.signed_url ? (
        <BoxedImage src={asset.signed_url} alt={`Asset ${asset.id}`} findings={visualFindings} />
      ) : null}

      {asset.type === 'video' && asset.signed_url ? (
        <video
          ref={mediaRef}
          className="media-preview"
          src={asset.signed_url}
          controls
          onTimeUpdate={(event) => setCurrentTime(event.currentTarget.currentTime)}
        />
      ) : null}

      {asset.type === 'audio' && asset.signed_url ? (
        <audio
          ref={mediaRef}
          src={asset.signed_url}
          controls
          onTimeUpdate={(event) => setCurrentTime(event.currentTarget.currentTime)}
        />
      ) : null}

      {asset.type === 'video' ? (
        <div className="evidence-keyframes">
          <h3>Keyframes</h3>
          {activeKeyframe?.signed_url ? (
            <BoxedImage
              src={activeKeyframe.signed_url}
              alt={`Keyframe at ${activeKeyframe.start_sec}s`}
              findings={activeBoxes}
            />
          ) : (
            <p className="meta">No keyframes stored for this video yet.</p>
          )}
          {keyframes.length > 0 ? (
            <div className="evidence-keyframe-strip">
              {keyframes.map((frame) => (
                <button
                  key={frame.id}
                  type="button"
                  className={activeKeyframe?.id === frame.id ? 'active' : ''}
                  onClick={() => jumpTo(frame.start_sec)}
                >
                  {formatTime(frame.start_sec)}
                </button>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}

      <h3>Transcript</h3>
      {transcripts.length === 0 ? <p>No transcript segments.</p> : null}
      {transcripts.length > 0 ? (
        <ul className="mention-list evidence-transcript">
          {transcripts.map((finding) => (
            <li key={finding.id} className={`review-${finding.review_status || 'pending'}`}>
              <button
                type="button"
                className="transcript-jump"
                onClick={() => jumpTo(finding.start_sec)}
                disabled={asset.type === 'image'}
              >
                {formatTime(finding.start_sec)}–{formatTime(finding.end_sec)} · {finding.text || 'No text'}
              </button>
              <p className="meta">
                Confidence: {finding.confidence ?? '—'}
                {finding.provider ? ` · ${finding.provider}` : ''}
                {` · ${finding.review_status || 'pending'}`}
              </p>
              <FindingActions
                finding={finding}
                canReview={canReview}
                reviewingId={reviewingId}
                onReview={onReview}
              />
            </li>
          ))}
        </ul>
      ) : null}

      <h3>Findings</h3>
      {findings.length === 0 ? <p>No findings yet.</p> : null}
      {findings.length > 0 ? (
        <ul className="mention-list">
          {findings.map((finding) => (
            <li key={finding.id} className={`review-${finding.review_status || 'pending'}`}>
              <strong>
                {finding.kind}
                {finding.provider ? ` · ${finding.provider}` : ''}
              </strong>
              <p>{finding.text || 'No text'}</p>
              <p className="meta">
                Confidence: {finding.confidence ?? '—'}
                {finding.start_sec != null ? ` · ${finding.start_sec}s–${finding.end_sec}s` : ''}
                {` · ${finding.review_status || 'pending'}`}
              </p>
              <FindingActions
                finding={finding}
                canReview={canReview}
                reviewingId={reviewingId}
                onReview={onReview}
              />
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}
