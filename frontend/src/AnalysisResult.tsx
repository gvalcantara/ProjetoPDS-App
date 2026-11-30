import { useEffect, useMemo, useRef, useState } from 'react'
import PlayerZoom from './PlayerZoom'
import { getSubmission, saveTeams, type BoundingBox, type Team, type Position, type Submission, type Trajectory } from './services/submissions'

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

export default function AnalysisResult({ id, videoUrl, onBack, backLabel = 'Voltar à calibração' }: { id: string; videoUrl: string; onBack: () => void; backLabel?: string }) {
  const [submission, setSubmission] = useState<Submission | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [time, setTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [teamColors, setTeamColors] = useState<Partial<Record<0 | 1, string>>>({})
  const [teams, setTeams] = useState<Team[]>([{team: 0, name: null, color: null, score: null}, {team: 1, name: null, color: null, score: null}])
  const [selectedPlayer, setSelectedPlayer] = useState<number | null>(null)
  const [selectionVersion, setSelectionVersion] = useState(0)
  const [trajectoryStart, setTrajectoryStart] = useState(0)
  function selectPlayer(player: number) {
    if (player !== selectedPlayer) setTrajectoryStart(video.current?.currentTime ?? time)
    setSelectedPlayer(player)
    setSelectionVersion(value => value + 1)
  }
  const [saveStatus, setSaveStatus] = useState('')
  const video = useRef<HTMLVideoElement>(null)

  useEffect(() => {
    setSelectedPlayer(null)
    setTeamColors({})
    setDuration(0)
    setTime(0)
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    async function poll() {
      try {
        const result = await getSubmission(id, controller.signal)
        if (controller.signal.aborted) return
        setSubmission(result)
        if (result.teams) { setTeams(result.teams); setTeamColors(Object.fromEntries(result.teams.filter(t => t.color).map(t => [t.team, t.color!]))) }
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

  const boxesByPlayer = useMemo(() => {
    const grouped = new Map<number, BoundingBox[]>()
    for (const box of submission?.bounding_boxes ?? []) {
      const boxes = grouped.get(box.id_rastreamento) ?? []
      boxes.push(box)
      grouped.set(box.id_rastreamento, boxes)
    }
    for (const boxes of grouped.values()) boxes.sort((a, b) => a.instante - b.instante)
    return grouped
  }, [submission?.bounding_boxes])

  function boxAt(player: number, instant: number): BoundingBox | undefined {
    const boxes = boxesByPlayer.get(player) ?? []
    let low = 0, high = boxes.length
    while (low < high) {
      const middle = Math.floor((low + high) / 2)
      if (boxes[middle].instante < instant) low = middle + 1
      else high = middle
    }
    const previous = boxes[low - 1], next = boxes[low]
    const closest = !previous ? next : !next ? previous : instant - previous.instante <= next.instante - instant ? previous : next
    return closest && Math.abs(closest.instante - instant) <= 0.15 ? closest : undefined
  }

  const positions = (submission?.trajetorias ?? []).flatMap(trajectory => {
    const position = positionAt(trajectory, time)
    return position && Math.abs(position.x) <= 1 && Math.abs(position.y) <= 1 ? [{ id: trajectory.id_rastreamento, team: trajectory.time, ...position }] : []
  })

  const selectedTrajectory = submission?.trajetorias?.find(trajectory => trajectory.id_rastreamento === selectedPlayer)
  const trajectoryPath = (() => {
    if (!selectedTrajectory || time < trajectoryStart) return ''
    let last: Position | undefined
    const commands: string[] = []
    for (const point of selectedTrajectory.posicoes) {
      if (point.instante < trajectoryStart) continue
      if (point.instante > time) break
      if (!Number.isFinite(point.x) || !Number.isFinite(point.y)) { last = undefined; continue }
      const command = !last || point.instante - last.instante > 0.3 ? 'M' : 'L'
      commands.push(`${command} ${(point.x + 1) * 50} ${(point.y + 1) * 50}`)
      last = point
    }
    return commands.join(' ')
  })()

  function teamName(team: 0 | 1): string {
    return teams.find(item => item.team === team)?.name?.trim() || `Time ${team + 1}`
  }

  function teamColor(team: 0 | 1): string {
    if (teamColors[team]) return teamColors[team]!
    const rgb = submission?.cores_times_rgb?.[String(team)]
    if (!rgb || rgb.length !== 3 || rgb.some(value => !Number.isInteger(value) || value < 0 || value > 255)) return team === 0 ? '#eabf37' : '#f4f4f4'
    return `#${rgb.map(value => value.toString(16).padStart(2, '0')).join('')}`
  }

  async function persistTeams(event: React.FormEvent) {
    event.preventDefault()
    setSaveStatus('Salvando…')
    try {
      const updated = await saveTeams(id, teams.map(team => ({...team, color: teamColors[team.team] ?? team.color})))
      setSubmission(updated)
      if (updated.teams) setTeams(updated.teams)
      setSaveStatus('Dados salvos.')
    } catch (cause) { setSaveStatus(cause instanceof Error ? cause.message : 'Erro ao salvar.') }
  }

  function updateTeam(index: 0 | 1, values: Partial<Team>) {
    setTeams(previous => previous.map(team => team.team === index ? {...team, ...values} : team))
    setSaveStatus('')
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
    <div className="analysis-heading"><h1>{submission?.status === 'completed' ? 'Análise da partida' : 'Preparando sua análise'}</h1></div>
    {error ? <section className="analysis-message" role="alert"><p>{error}</p><button className="button outline" onClick={() => setAttempt(value => value + 1)}>Tentar novamente</button></section>
      : submission?.status === 'failed' ? <section className="analysis-message" role="alert"><h2>Não foi possível processar o vídeo.</h2><p>{submission.error}</p><button className="button outline" onClick={onBack}>{backLabel}</button></section>
      : submission?.status !== 'completed' ? <section className="analysis-message" role="status"><span className="analysis-spinner" aria-hidden="true"/><h2>{submission?.phase === 'ball_actions' ? 'Detectando ações da bola' : submission?.status === 'processing' ? 'Processando o vídeo' : 'Aguardando processamento'}</h2>{submission?.phase === 'ball_actions' ? <><progress className="analysis-progress" aria-label="Detectando ações da bola"/><p>Trajetórias prontas. A detecção de ações pode demorar; mantenha esta página aberta.</p></> : submission?.progress ? <><p>{submission.progress.frames_processed.toLocaleString('pt-BR')} {submission.progress.total_frames ? `de ${submission.progress.total_frames.toLocaleString('pt-BR')} quadros` : 'quadros processados'}{submission.progress.fps != null && ` · ${submission.progress.fps.toFixed(1)} quadros/s`}</p>{submission.progress.total_frames != null ? <><div className="analysis-progress-label"><span>PROGRESSO</span><strong>{Math.min(100, Math.floor(submission.progress.frames_processed / submission.progress.total_frames * 100))}%</strong></div><progress className="analysis-progress" max={submission.progress.total_frames} value={Math.min(submission.progress.frames_processed, submission.progress.total_frames)} aria-label="Progresso do processamento"/></> : <progress className="analysis-progress" aria-label="Processamento em andamento"/>}<p>{submission.progress.estimated_seconds_remaining != null && submission.progress.frames_processed > 1 ? `Tempo restante estimado: ${remainingTime(submission.progress.estimated_seconds_remaining)}. A estimativa pode variar.` : submission.progress.total_frames == null ? 'Estimativa indisponível: total de quadros desconhecido.' : 'Calculando a estimativa de tempo…'}</p></> : <><progress className="analysis-progress" aria-label="Preparando análise"/><p>Preparando a análise. Mantenha esta página aberta.</p></>}</section>
       : <><form className="analysis-panel match-details" onSubmit={persistTeams} aria-label="Times e placar"><div className="match-teams">{teams.map(team => <fieldset key={team.team}><legend className="sr-only">{teamName(team.team)}</legend><input type="color" value={teamColor(team.team)} onChange={event => { setTeamColors(previous => ({...previous, [team.team]: event.target.value})); updateTeam(team.team, {color: event.target.value}) }} aria-label={`Cor de ${teamName(team.team)}`}/><input className="match-team-name" maxLength={100} placeholder={`Time ${team.team + 1}`} aria-label={`Nome do time ${team.team + 1}`} value={team.name ?? ''} onChange={event => updateTeam(team.team, {name: event.target.value || null})}/><input className="match-team-score" type="number" min="0" max="999" step="1" placeholder="–" aria-label={`Gols de ${teamName(team.team)}`} value={team.score ?? ''} onChange={event => updateTeam(team.team, {score: event.target.value === '' ? null : event.target.valueAsNumber})}/></fieldset>)}</div><button className="button primary" type="submit">Salvar</button><span className="match-save-status" role="status">{saveStatus}</span></form><div className="analysis-grid"><PlayerZoom actions={submission.ball_actions} playerId={selectedPlayer} selectionVersion={selectionVersion} onSelect={selectPlayer} boxes={Array.from(boxesByPlayer.keys(), player => boxAt(player, time)).filter((box): box is BoundingBox => !!box)} box={selectedPlayer === null ? undefined : boxAt(selectedPlayer, time)} color={(() => { const team = submission.trajetorias?.find(trajectory => trajectory.id_rastreamento === selectedPlayer)?.time; return team == null ? "#eabf37" : teamColor(team) })()} hasBoxes={(submission.bounding_boxes?.length ?? 0) > 0} video={video} videoUrl={videoUrl} time={time} duration={Number.isFinite(duration) && duration > 0 ? duration : submission.video_metadata && submission.video_metadata.fps > 0 ? submission.video_metadata.total_frames / submission.video_metadata.fps : 0} onTime={setTime} onDuration={setDuration} onClose={() => setSelectedPlayer(null)}/>
        {submission.positions_requested !== false && <section className="analysis-panel field-result"><div className="analysis-panel-heading"><span>POSIÇÕES NO CAMPO</span><span>{positions.length} EM CAMPO</span></div><div className="pitch result-pitch" aria-label={`Campo com ${positions.length} jogadores no instante ${time.toFixed(1)} segundos`}><div className="pitch-mid"/><div className="pitch-circle"/><div className="box box-left"/><div className="box box-right"/><div className="goal goal-left"/><div className="goal goal-right"/>{trajectoryPath && <svg className="selected-trajectory" viewBox="0 0 100 100" preserveAspectRatio="none" aria-label={`Trajetória percorrida pelo jogador ${selectedPlayer}`}><path d={trajectoryPath} vectorEffect="non-scaling-stroke"/></svg>}{positions.map(position => <button type="button" className={`player yellow result-player ${selectedPlayer === position.id ? "selected-player" : ""}`} key={position.id} style={{left: `${(position.x + 1) * 50}%`, top: `${(position.y + 1) * 50}%`, ...playerStyle(position.team)}} title={`Acompanhar jogador ${position.id}`} aria-label={`Acompanhar jogador ${position.id}${position.team == null ? ", time indefinido" : `, ${teamName(position.team)}`}`} aria-pressed={selectedPlayer === position.id} onClick={() => selectPlayer(position.id)}>{position.id}</button>)}</div><div className="team-colors" role="group" aria-label="Cores dos times no campo">{([0, 1] as const).map(team => <label key={team} className="team-color"><input type="color" value={teamColor(team)} onChange={event => { setTeamColors(previous => ({...previous, [team]: event.target.value})); updateTeam(team, {color: event.target.value}) }} aria-label={`Cor de ${teamName(team)}`}/><span>{teamName(team)}</span></label>)}</div></section>}</div><button className="text-action analysis-back" onClick={onBack}>← {backLabel}</button></>}
  </main>
}
