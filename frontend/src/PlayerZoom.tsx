import { useEffect, useRef, useState, type RefObject, type MouseEvent } from 'react'
import type { BallActions, BoundingBox } from './services/submissions'
import ActionTimeline from './ActionTimeline'

function formatTime(seconds: number) {
  const value = Number.isFinite(seconds) ? Math.max(0, Math.floor(seconds)) : 0
  const hours = Math.floor(value / 3600), minutes = Math.floor(value / 60) % 60
  const secs = String(value % 60).padStart(2, '0')
  return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${secs}` : `${minutes}:${secs}`
}

function viewport(width: number, height: number, box: BoundingBox | undefined, zoom: number) {
  const coords = box?.caixa
  const valid = !!coords && coords.every(Number.isFinite) && coords[2] > coords[0] && coords[3] > coords[1] && coords[2] > 0 && coords[3] > 0 && coords[0] < width && coords[1] < height
  const factor = valid ? zoom : 1
  const cropWidth = width / factor, cropHeight = height / factor
  const centerX = valid ? (coords[0] + coords[2]) / 2 : width / 2
  const centerY = valid ? (coords[1] + coords[3]) / 2 : height / 2
  return { coords: valid ? coords : undefined, width: cropWidth, height: cropHeight,
    left: Math.max(0, Math.min(width - cropWidth, centerX - cropWidth / 2)),
    top: Math.max(0, Math.min(height - cropHeight, centerY - cropHeight / 2)) }
}

export default function PlayerZoom({ actions, playerId, selectionVersion, onSelect, boxes, box, hasBoxes, color, video, videoUrl, time, duration, onTime, onDuration, onClose }: {
  actions?: BallActions
  playerId: number | null
  selectionVersion: number
  onSelect: (id: number) => void
  boxes: BoundingBox[]
  box?: BoundingBox
  hasBoxes: boolean
  color: string
  video: RefObject<HTMLVideoElement | null>
  videoUrl: string
  time: number
  duration: number
  onTime: (time: number) => void
  onDuration: (duration: number) => void
  onClose: () => void
}) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const [visible, setVisible] = useState(false)
  const [zoomVisible, setZoomVisible] = useState(false)
  const [zoom, setZoom] = useState(2)
  const [playing, setPlaying] = useState(false)
  const [muted, setMuted] = useState(false)
  const [playError, setPlayError] = useState('')

  function showZoom() {
    setZoomVisible(true)
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(() => setZoomVisible(false), 5000)
  }
  useEffect(() => {
    if (playerId !== null) showZoom()
    else setZoomVisible(false)
    return () => { if (timer.current) clearTimeout(timer.current) }
  }, [playerId, selectionVersion])

  useEffect(() => {
    const element = video.current
    const output = canvas.current
    const context = output?.getContext('2d')
    if (!element || !output || !context) return
    const redraw = () => {
      const width = element.videoWidth, height = element.videoHeight
      if (element.readyState < 2 || !width || !height) { setVisible(false); return }
      const canvasWidth = 960, canvasHeight = Math.max(1, Math.round(960 * height / width))
      if (output.width !== canvasWidth || output.height !== canvasHeight) { output.width = canvasWidth; output.height = canvasHeight }
      const view = viewport(width, height, box, zoom)
      const coords = view.coords
      try {
        context.drawImage(element, view.left, view.top, view.width, view.height, 0, 0, output.width, output.height)
        if (coords) {
          const footX = ((coords[0] + coords[2]) / 2 - view.left) * output.width / view.width
          const footY = (Math.min(height, coords[3]) - view.top) * output.height / view.height
          const radiusX = Math.max(7, (coords[2] - coords[0]) * output.width / view.width * 0.65)
          context.save(); context.beginPath(); context.ellipse(footX, footY, radiusX, Math.max(3, radiusX * 0.24), 0, 0, 2 * Math.PI)
          context.fillStyle = color; context.globalAlpha = 0.2; context.fill(); context.globalAlpha = 0.7
          context.strokeStyle = color; context.lineWidth = 3; context.shadowColor = color; context.shadowBlur = 8; context.stroke(); context.restore()
        }
        setVisible(true)
      } catch { setVisible(false) }
    }
    redraw()
    element.addEventListener('seeked', redraw); element.addEventListener('loadeddata', redraw)
    return () => { element.removeEventListener('seeked', redraw); element.removeEventListener('loadeddata', redraw) }
  }, [box, color, time, video, zoom, zoomVisible])

  function selectInVideo(event: MouseEvent<HTMLCanvasElement>) {
    const element = video.current
    if (!element?.videoWidth || !element.videoHeight) return
    const rect = event.currentTarget.getBoundingClientRect()
    const view = viewport(element.videoWidth, element.videoHeight, box, zoom)
    const x = view.left + (event.clientX - rect.left) / rect.width * view.width
    const y = view.top + (event.clientY - rect.top) / rect.height * view.height
    const match = boxes.filter(({caixa: [x1, y1, x2, y2]}) => x >= x1 && x <= x2 && y >= y1 && y <= y2)
      .sort((a, b) => (a.caixa[2] - a.caixa[0]) * (a.caixa[3] - a.caixa[1]) - (b.caixa[2] - b.caixa[0]) * (b.caixa[3] - b.caixa[1]))[0]
    if (match) onSelect(match.id_rastreamento)
  }
  const validDuration = Number.isFinite(duration) && duration > 0
  async function togglePlayback() {
    const element = video.current
    if (!element) return
    if (element.paused) {
      try { setPlayError(''); await element.play() } catch { setPlayError('Não foi possível reproduzir o vídeo.') }
    } else element.pause()
  }
  const width = video.current?.videoWidth || 1, height = video.current?.videoHeight || 1
  const view = viewport(width, height, box, zoom)
  const playerLeft = view.coords ? (view.coords[0] - view.left) / view.width * 100 : 0
  const playerRight = view.coords ? (view.coords[2] - view.left) / view.width * 100 : 0
  const playerTop = view.coords ? (view.coords[1] - view.top) / view.height * 100 : 0
  const canvasRect = canvas.current?.getBoundingClientRect()
  const containerRect = canvas.current?.parentElement?.getBoundingClientRect()
  const canvasOffset = canvasRect && containerRect && containerRect.width ? (canvasRect.left - containerRect.left) / containerRect.width * 100 : 0
  const canvasScale = canvasRect && containerRect && containerRect.width ? canvasRect.width / containerRect.width : 1
  const popupX = canvasOffset + canvasScale * Math.max(2, Math.min(87, playerRight > 87 ? playerLeft - 14 : playerRight + 2))
  const popupY = Math.max(2, Math.min(55, playerTop))

  return <section className="analysis-panel player-follow" aria-label="Acompanhamento de jogador">
    <div className="player-zoom-heading"><h2>{playerId === null ? 'Vídeo' : `Jogador ${playerId}`}</h2>{playerId !== null && <button type="button" className="text-action" onClick={onClose}>Parar acompanhamento ×</button>}</div>
    <video ref={video} src={videoUrl} playsInline preload="auto" hidden onTimeUpdate={event => onTime(event.currentTarget.currentTime)} onDurationChange={event => onDuration(event.currentTarget.duration)} onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} onEnded={() => setPlaying(false)} onVolumeChange={event => setMuted(event.currentTarget.muted)} onError={() => setPlayError('Não foi possível carregar o vídeo.')}/>
    <div className="player-zoom-image"><canvas ref={canvas} width={960} height={540} aria-label="Vídeo da partida; selecione um jogador no campo ou clique nele no vídeo" onClick={selectInVideo} style={{ visibility: visible ? 'visible' : 'hidden' }}/>{!visible && <p role="status">Carregando vídeo…</p>}
      {zoomVisible && box && <div className="player-zoom-popover" style={{left: `${popupX}%`, top: `${popupY}%`}} onPointerEnter={() => { if (timer.current) clearTimeout(timer.current) }} onPointerLeave={showZoom} onFocus={() => { if (timer.current) clearTimeout(timer.current) }} onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) showZoom() }}>
        <div className="player-zoom-popover-controls"><label htmlFor="player-zoom-range">Zoom</label><input id="player-zoom-range" type="range" min="1" max="8" step="0.1" value={zoom} onChange={event => setZoom(Number(event.target.value))} aria-valuetext={`${zoom.toFixed(1)} vezes`}/><output htmlFor="player-zoom-range">{zoom.toFixed(1)}×</output><button type="button" aria-label="Fechar zoom" onClick={() => setZoomVisible(false)}>×</button></div>
      </div>}
    </div>
    <ActionTimeline actions={actions} duration={duration} time={time} onSeek={seconds => { if (video.current && Number.isFinite(seconds) && seconds >= 0) { video.current.currentTime = seconds; onTime(seconds) } }}/>
    <div className="follow-playback"><button type="button" onClick={togglePlayback}>{playing ? 'Pausar' : 'Reproduzir'}</button><span>{formatTime(time)}</span>{!(actions?.status === 'completed' && actions.events.length > 0 && validDuration) && <input type="range" aria-label="Posição do vídeo" min="0" max={validDuration ? duration : 0} step="0.01" value={validDuration ? Math.min(time, duration) : 0} disabled={!validDuration} onChange={event => { if (video.current) { video.current.currentTime = Number(event.target.value); onTime(video.current.currentTime) } }}/>}
<span>{validDuration ? formatTime(duration) : '--:--'}</span><button type="button" onClick={() => { if (video.current) video.current.muted = !video.current.muted }}>{muted ? 'Ativar som' : 'Silenciar'}</button></div>
    {playError && <p className="error" role="alert">{playError}</p>}
    {playerId !== null && !box && <p className="player-zoom-caption" role="status">{hasBoxes ? 'Jogador não disponível neste instante.' : 'Esta análise não possui caixas de detecção. Reprocesse o vídeo para acompanhar jogadores.'}</p>}
  </section>
}
