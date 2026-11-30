import { useState } from 'react'
import type { BallActions, BallAction } from './services/submissions'

const ACTIONS: Record<string, { label: string; color: string }> = {
  'Pass': { label: 'Passe', color: '#2875ba' },
  'Drive': { label: 'Condução', color: '#6b55bd' },
  'Header': { label: 'Cabeceio', color: '#a14d94' },
  'High Pass': { label: 'Passe alto', color: '#148390' },
  'Out': { label: 'Saída de bola', color: '#777b82' },
  'Cross': { label: 'Cruzamento', color: '#b46021' },
  'Throw In': { label: 'Arremesso lateral', color: '#a67817' },
  'Shot': { label: 'Chute', color: '#ce4b35' },
  'Ball Player Block': { label: 'Bloqueio de bola', color: '#a14f5b' },
  'Player Successful Tackle': { label: 'Desarme bem-sucedido', color: '#087d70' },
  'Free Kick': { label: 'Cobrança de falta', color: '#5365a1' },
  'Goal': { label: 'Gol', color: '#43842d' },
}

function actionInfo(label: string) {
  return ACTIONS[label] ?? { label, color: '#5c6871' }
}

function formatTime(seconds: number) {
  const total = Math.max(0, Math.floor(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor(total / 60) % 60
  const secs = String(total % 60).padStart(2, '0')
  return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${secs}` : `${minutes}:${secs}`
}

export default function ActionTimeline({ actions, duration, time, onSeek }: {
  actions?: BallActions
  duration: number
  time: number
  onSeek: (seconds: number) => void
}) {
  const [selectedType, setSelectedType] = useState<string | null>(null)
  if (actions?.status === 'failed') return <section className="analysis-panel action-timeline"><div className="analysis-panel-heading"><span>AÇÕES DA BOLA</span></div><p role="alert">{actions.error}</p></section>
  if (!actions || actions.status === 'not_requested') return <section className="analysis-panel action-timeline"><div className="analysis-panel-heading"><span>AÇÕES DA BOLA</span></div><p>A detecção de ações não foi solicitada para esta análise.</p></section>
  const events = actions.events.map((action, index) => ({ ...action, index })).sort((a, b) => a.instante - b.instante || a.index - b.index)
  const validDuration = Number.isFinite(duration) && duration > 0
  const types = [...new Set(events.map(event => event.rotulo))]
  const activeType = selectedType && types.includes(selectedType) ? selectedType : null
  const visibleEvents = activeType ? events.filter(event => event.rotulo === activeType) : events
  const percent = (instant: number) => `${Math.min(100, Math.max(0, instant / duration * 100))}%`
  function description(event: BallAction) {
    return `${actionInfo(event.rotulo).label}, ${formatTime(event.instante)}, ${Math.round(event.confianca * 100)}% de confiança`
  }

  return <section className="analysis-panel action-timeline" aria-labelledby="actions-heading">
    <h2 id="actions-heading" className="sr-only">Ações da bola</h2>
    {events.length === 0 ? <p>Nenhuma ação detectada neste trecho.</p> : <>
      {validDuration ? <div className="timeline-single" aria-label="Linha do tempo das ações">
        <div className="timeline-track">
          <input className="timeline-seek" type="range" aria-label="Posição do vídeo" min="0" max={duration} step="0.01" value={Math.max(0, Math.min(time, duration))} onChange={event => onSeek(Number(event.currentTarget.value))}/>
          <span className="timeline-playhead" style={{left: percent(time)}} aria-hidden="true"/>
          {visibleEvents.filter(event => event.instante >= 0 && event.instante <= duration).map(event => <button key={event.index} type="button" className="timeline-marker" style={{left: percent(event.instante), backgroundColor: actionInfo(event.rotulo).color}} title={description(event)} aria-label={description(event)} onClick={() => onSeek(event.instante)}/>)}
        </div>
        <div className="timeline-time-labels"><span>0:00</span><span>{formatTime(duration)}</span></div>
      </div> : <p className="action-timeline-hint">A duração do vídeo não está disponível para posicionar os eventos na linha do tempo.</p>}
      <details className="timeline-filter-details"><summary>Filtrar ações</summary>      <div className="timeline-filters" role="group" aria-label="Filtrar ações por tipo">
        <button type="button" className={`timeline-filter ${activeType === null ? 'is-active' : ''}`} aria-pressed={activeType === null} onClick={() => setSelectedType(null)}>Todas</button>
        {types.map(type => {
          const info = actionInfo(type)
          return <button key={type} type="button" className={`timeline-filter ${activeType === type ? 'is-active' : ''}`} aria-pressed={activeType === type} onClick={() => setSelectedType(type)}><span className="timeline-swatch" style={{backgroundColor: info.color}}/>{info.label}</button>
        })}
      </div>
</details>
    </>}
  </section>
}
