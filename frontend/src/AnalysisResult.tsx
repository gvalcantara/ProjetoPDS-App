import { useEffect, useRef, useState } from 'react'
import { getSubmission, type Position, type Submission, type Trajectory } from './services/submissions'

function eventTime(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds))
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

function remainingTime(seconds: number): string {
  const minutes = Math.max(1, Math.ceil(seconds / 60))
  if (minutes < 60) return `${minutes} min`
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`
}

function positionAt(trajectory: Trajectory, time: number): Position | undefined {
  const positions = trajectory.posicoes
  let low = 0, high = positions.length
  while (low < high) {
    const middle = Math.floor((low + high) / 2)
    if (positions[middle].instante < time) low = middle + 1
    else high = middle
  }
  const previous = positions[low - 1], next = positions[low]
  const closest = !previous ? next : !next ? previous : time - previous.instante <= next.instante - time ? previous : next
  return closest && Math.abs(closest.instante - time) <= 0.15 ? closest : undefined
}

export default function AnalysisResult({ id, videoUrl, onBack }: { id: string; videoUrl: string; onBack: () => void }) {
  const [submission, setSubmission] = useState<Submission | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [time, setTime] = useState(0)
  const [teamColors, setTeamColors] = useState<Partial<Record<0 | 1, string>>>({})
  const video = useRef<HTMLVideoElement>(null)

  useEffect(() => {
    setTeamColors({})
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    async function poll() {
      try {
        const result = await getSubmission(id, controller.signal)
        if (controller.signal.aborted) return
        setSubmission(result)
        if (result.status === 'received' || result.status === 'processing') timer = setTimeout(poll, 2000)
      } catch (cause) {
        if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : 'Erro de conexão com o servidor.')
      }
    }
    setError(''); poll()
    return () => { controller.abort(); if (timer) clearTimeout(timer) }
  }, [id, attempt])

  useEffect(() => {
    if (submission?.status !== 'completed') return
    let animation: number
    const update = () => { if (video.current) setTime(video.current.currentTime); animation = requestAnimationFrame(update) }
    animation = requestAnimationFrame(update)
    return () => cancelAnimationFrame(animation)
  }, [submission?.status])

  const positions = (submission?.trajetorias ?? []).flatMap(trajectory => {
    const position = positionAt(trajectory, time)
    return position && Math.abs(position.x) <= 1 && Math.abs(position.y) <= 1 ? [{ id: trajectory.id_rastreamento, team: trajectory.time, ...position }] : []
  })

  function teamColor(team: 0 | 1): string {
    if (teamColors[team]) return teamColors[team]!
    const rgb = submission?.cores_times_rgb?.[String(team)]
    if (!rgb || rgb.length !== 3 || rgb.some(value => !Number.isInteger(value) || value < 0 || value > 255)) return team === 0 ? '#eabf37' : '#f4f4f4'
    return `#${rgb.map(value => value.toString(16).padStart(2, '0')).join('')}`
  }

  function playerStyle(team: 0 | 1 | null | undefined) {
    if (team == null) return {}
    const color = teamColor(team)
    const [r, g, b] = [1, 3, 5].map(start => parseInt(color.slice(start, start + 2), 16))
    const luminance = (0.299 * r + 0.587 * g + 0.114 * b)
    return { backgroundColor: color, color: luminance >= 150 ? '#111' : '#fff' }
  }

  return <main className="analysis-main">
    <div className="breadcrumb"><a href="#/">INÍCIO</a><span>/</span><span>ANÁLISE</span></div>
    <div className="analysis-heading"><span className="section-kicker">ANÁLISE DA PARTIDA</span><h1>{submission?.status === 'completed' ? 'O jogo, de outro ângulo.' : 'Preparando sua análise.'}</h1><p>Identificador: {id}</p></div>
    {error ? <section className="analysis-message" role="alert"><p>{error}</p><button className="button outline" onClick={() => setAttempt(value => value + 1)}>Tentar novamente</button></section>
      : submission?.status === 'failed' ? <section className="analysis-message" role="alert"><h2>Não foi possível processar o vídeo.</h2><p>{submission.error}</p><button className="button outline" onClick={onBack}>Voltar à calibração</button></section>
      : submission?.status !== 'completed' ? <section className="analysis-message" role="status"><span className="analysis-spinner" aria-hidden="true"/><h2>{submission?.phase === 'ball_actions' ? 'Detectando ações da bola' : submission?.status === 'processing' ? 'Processando o vídeo' : 'Aguardando processamento'}</h2>{submission?.phase === 'ball_actions' ? <><progress className="analysis-progress" aria-label="Detectando ações da bola"/><p>Trajetórias prontas. A detecção de ações pode demorar; mantenha esta página aberta.</p></> : submission?.progress ? <><p>{submission.progress.frames_processed.toLocaleString('pt-BR')} {submission.progress.total_frames ? `de ${submission.progress.total_frames.toLocaleString('pt-BR')} quadros` : 'quadros processados'}{submission.progress.fps != null && ` · ${submission.progress.fps.toFixed(1)} quadros/s`}</p>{submission.progress.total_frames != null ? <><div className="analysis-progress-label"><span>PROGRESSO</span><strong>{Math.min(100, Math.floor(submission.progress.frames_processed / submission.progress.total_frames * 100))}%</strong></div><progress className="analysis-progress" max={submission.progress.total_frames} value={Math.min(submission.progress.frames_processed, submission.progress.total_frames)} aria-label="Progresso do processamento"/></> : <progress className="analysis-progress" aria-label="Processamento em andamento"/>}<p>{submission.progress.estimated_seconds_remaining != null && submission.progress.frames_processed > 1 ? `Tempo restante estimado: ${remainingTime(submission.progress.estimated_seconds_remaining)}. A estimativa pode variar.` : submission.progress.total_frames == null ? 'Estimativa indisponível: total de quadros desconhecido.' : 'Calculando a estimativa de tempo…'}</p></> : <><progress className="analysis-progress" aria-label="Preparando análise"/><p>Preparando a análise. Mantenha esta página aberta.</p></>}</section>
      : <><div className="analysis-grid"><section className="analysis-panel"><div className="analysis-panel-heading"><span>VÍDEO DA PARTIDA</span><span>{time.toFixed(1)} S</span></div><video ref={video} className="analysis-video" src={videoUrl} controls playsInline preload="metadata" onTimeUpdate={event => setTime(event.currentTarget.currentTime)}>Seu navegador não suporta a reprodução deste vídeo.</video></section>
        {submission.positions_requested !== false && <section className="analysis-panel field-result"><div className="analysis-panel-heading"><span>POSIÇÕES NO CAMPO</span><span>{positions.length} EM CAMPO</span></div><div className="pitch result-pitch" aria-label={`Campo com ${positions.length} jogadores no instante ${time.toFixed(1)} segundos`}><div className="pitch-mid"/><div className="pitch-circle"/><div className="box box-left"/><div className="box box-right"/><div className="goal goal-left"/><div className="goal goal-right"/>{positions.map(position => <span className="player yellow result-player" key={position.id} style={{left: `${(position.x + 1) * 50}%`, top: `${(position.y + 1) * 50}%`, ...playerStyle(position.team)}} title={`Jogador ${position.id}${position.team == null ? " · time indefinido" : ` · time ${position.team + 1}`}`}>{position.id}</span>)}</div><div className="team-colors" role="group" aria-label="Cores dos times no campo">{([0, 1] as const).map(team => <label key={team} className="team-color"><input type="color" value={teamColor(team)} onChange={event => setTeamColors(previous => ({...previous, [team]: event.target.value}))} aria-label={`Cor do time ${team + 1}`}/><span>Time {team + 1}</span></label>)}</div><p className="analysis-caption">Escolha as cores dos times para visualizá-los no campo. Jogadores sem time definido aparecem em amarelo.</p></section>}</div><section className="analysis-panel bas-results"><div className="analysis-panel-heading"><span>AÇÕES DA BOLA</span></div>{submission.ball_actions?.status === 'completed' ? submission.ball_actions.events.length ? <><p className="analysis-caption">Selecione uma ação para ver o momento no vídeo. As ações são estimativas do modelo.</p><ol className="bas-list">{submission.ball_actions.events.map((action, index) => <li key={`${action.instante}-${action.rotulo}-${index}`}><button type="button" onClick={() => { if (video.current) { video.current.currentTime = action.instante; video.current.focus() } }}><span>{eventTime(action.instante)}</span><strong>{action.rotulo}</strong><span>{Math.round(action.confianca * 100)}% confiança</span></button></li>)}</ol></> : <p>Nenhuma ação detectada neste trecho.</p> : submission.ball_actions?.status === 'failed' ? <p role="alert">{submission.ball_actions.error}</p> : <p>A detecção de ações não foi solicitada para esta análise.</p>}</section><button className="text-action analysis-back" onClick={onBack}>← Voltar à calibração</button></>}
  </main>
}
