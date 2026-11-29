import { useEffect, useState } from 'react'
import { listSubmissions, type SubmissionSummary } from './services/submissions'

const statuses: Record<SubmissionSummary['status'], string> = {
  received: 'Aguardando processamento',
  processing: 'Em processamento',
  completed: 'Análise concluída',
  failed: 'Falha no processamento',
}

function dateLabel(value: string | null): string {
  if (!value) return 'Data não informada'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? 'Data não informada' : date.toLocaleString('pt-BR', { dateStyle: 'medium', timeStyle: 'short' })
}

export default function Matches() {
  const [matches, setMatches] = useState<SubmissionSummary[] | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setError('')
    setMatches(null)
    listSubmissions(controller.signal).then(setMatches).catch(cause => {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : 'Erro de conexão com o servidor.')
    })
    return () => controller.abort()
  }, [attempt])

  return <main className="matches-main">
    <div className="breadcrumb"><a href="#/">INÍCIO</a><span>/</span><span>PARTIDAS</span></div>
    <div className="matches-heading"><div><span className="section-kicker">SUAS ANÁLISES</span><h1>Partidas salvas.</h1><p>Reveja os resultados das partidas analisadas.</p></div><a className="button primary" href="#/enviar">Nova análise <span aria-hidden="true">↗</span></a></div>
    {error ? <section className="analysis-message" role="alert"><p>{error}</p><button className="button outline" onClick={() => setAttempt(value => value + 1)}>Tentar novamente</button></section>
      : matches === null ? <p className="matches-message" role="status">Carregando partidas…</p>
      : matches.length === 0 ? <section className="matches-empty"><span className="section-kicker">NENHUMA PARTIDA AINDA</span><h2>Sua próxima análise começa aqui.</h2><p>Envie um vídeo para acompanhar os resultados por aqui.</p><a className="button outline" href="#/enviar">Enviar vídeo <span aria-hidden="true">↗</span></a></section>
      : <ul className="matches-list">{matches.map(match => {
        const first = match.teams.find(team => team.team === 0)
        const second = match.teams.find(team => team.team === 1)
        const hasNames = !!(first?.name || second?.name)
        const score = first?.score != null || second?.score != null ? `${first?.score ?? '–'} × ${second?.score ?? '–'}` : null
        return <li key={match.id}><a className="match-row" href={`#/analise/${match.id}`}>
          <div className="match-row-main"><span className={`match-status match-status-${match.status}`}>{statuses[match.status]}</span><strong>{hasNames ? `${first?.name || 'Time 1'} × ${second?.name || 'Time 2'}` : match.video_filename || 'Partida sem nome'}</strong><span className="match-meta">{hasNames && match.video_filename ? `${match.video_filename} · ` : ''}{dateLabel(match.created_at)}</span></div>
          <div className="match-row-end">{score && <strong className="match-score" aria-label={`Placar ${score}`}>{score}</strong>}<span className="match-open">Ver análise <span aria-hidden="true">↗</span></span></div>
        </a></li>
      })}</ul>}
  </main>
}
