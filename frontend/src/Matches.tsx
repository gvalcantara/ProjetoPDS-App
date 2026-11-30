import { useEffect, useState } from 'react'
import { listSubmissions, reprocessSubmission, deleteSubmission, type SubmissionSummary } from './services/submissions'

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
  const [pending, setPending] = useState<string[]>([])
  const [rowErrors, setRowErrors] = useState<Record<string, string>>({})
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<string | null>(null)
  const [deleteNotice, setDeleteNotice] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    setError('')
    setMatches(null)
    listSubmissions(controller.signal).then(setMatches).catch(cause => {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : 'Erro de conexão com o servidor.')
    })
    return () => controller.abort()
  }, [attempt])

  useEffect(() => {
    if (!matches?.some(match => match.status === 'received' || match.status === 'processing')) return
    const controller = new AbortController()
    const timer = setInterval(() => {
      listSubmissions(controller.signal).then(setMatches).catch(() => { /* keep current list; retry on next interval */ })
    }, 3000)
    return () => { controller.abort(); clearInterval(timer) }
  }, [matches])

  async function reprocess(id: string) {
    setPending(current => [...current, id])
    setRowErrors(current => ({...current, [id]: ''}))
    try {
      await reprocessSubmission(id)
      setMatches(current => current?.map(match => match.id === id ? {...match, status: 'received', reprocessing_error: null} : match) ?? current)
    } catch (cause) {
      setRowErrors(current => ({...current, [id]: cause instanceof Error ? cause.message : 'Erro de conexão com o servidor.'}))
    } finally {
      setPending(current => current.filter(value => value !== id))
    }
  }

  async function removeMatch(id: string) {
    setDeleting(id)
    setRowErrors(current => ({...current, [id]: ''}))
    setDeleteNotice('')
    try {
      const result = await deleteSubmission(id)
      setMatches(current => current?.filter(match => match.id !== id) ?? current)
      setConfirmDelete(null)
      setDeleteNotice(result.files_removed ? 'Partida e arquivos excluídos.' : 'Partida excluída do banco, mas não foi possível remover os arquivos do servidor.')
    } catch (cause) {
      setRowErrors(current => ({...current, [id]: cause instanceof Error ? cause.message : 'Erro de conexão com o servidor.'}))
      setConfirmDelete(null)
    } finally { setDeleting(null) }
  }

  return <main className="matches-main">
    <div className="breadcrumb"><a href="#/">INÍCIO</a><span>/</span><span>PARTIDAS</span></div>
    <div className="matches-heading"><div><span className="section-kicker">SUAS ANÁLISES</span><h1>Partidas salvas.</h1><p>Reveja os resultados das partidas analisadas.</p></div><a className="button primary" href="#/enviar">Nova análise <span aria-hidden="true">↗</span></a></div>
    {deleteNotice && <p className="match-delete-notice" role="status">{deleteNotice}</p>}
    {error ? <section className="analysis-message" role="alert"><p>{error}</p><button className="button outline" onClick={() => setAttempt(value => value + 1)}>Tentar novamente</button></section>
      : matches === null ? <p className="matches-message" role="status">Carregando partidas…</p>
      : matches.length === 0 ? <section className="matches-empty"><span className="section-kicker">NENHUMA PARTIDA AINDA</span><h2>Sua próxima análise começa aqui.</h2><p>Envie um vídeo para acompanhar os resultados por aqui.</p><a className="button outline" href="#/enviar">Enviar vídeo <span aria-hidden="true">↗</span></a></section>
      : <ul className="matches-list">{matches.map(match => {
        const first = match.teams.find(team => team.team === 0)
        const second = match.teams.find(team => team.team === 1)
        const hasNames = !!(first?.name || second?.name)
        const score = first?.score != null || second?.score != null ? `${first?.score ?? '–'} × ${second?.score ?? '–'}` : null
        return <li key={match.id}><div className="match-row-container"><a className="match-row" href={`#/analise/${match.id}`}>
          <div className="match-row-main"><span className={`match-status match-status-${match.status}`}>{statuses[match.status]}</span><strong>{hasNames ? `${first?.name || 'Time 1'} × ${second?.name || 'Time 2'}` : match.video_filename || 'Partida sem nome'}</strong><span className="match-meta">{hasNames && match.video_filename ? `${match.video_filename} · ` : ''}{dateLabel(match.created_at)}</span></div>
          <div className="match-row-end">{score && <strong className="match-score" aria-label={`Placar ${score}`}>{score}</strong>}<span className="match-open">Ver análise <span aria-hidden="true">↗</span></span></div>
        </a><button type="button" className="button outline match-reprocess" disabled={pending.includes(match.id) || match.status === 'received' || match.status === 'processing'} onClick={() => reprocess(match.id)} aria-label={`Reprocessar ${hasNames ? `${first?.name || 'Time 1'} contra ${second?.name || 'Time 2'}` : match.video_filename || 'partida'}`}>{pending.includes(match.id) || match.status === 'received' || match.status === 'processing' ? 'Processando…' : 'Reprocessar'}</button><button type="button" className="button outline match-delete" disabled={pending.includes(match.id) || deleting === match.id || match.status === 'received' || match.status === 'processing'} onClick={() => setConfirmDelete(match.id)} aria-label={`Excluir ${hasNames ? `${first?.name || 'Time 1'} contra ${second?.name || 'Time 2'}` : match.video_filename || 'partida'}`}>Excluir</button></div>{confirmDelete === match.id && <div className="match-delete-confirm" role="group" aria-label="Confirmar exclusão"><p>Excluir esta partida, seus resultados e o vídeo armazenado? Esta ação não pode ser desfeita.</p><div><button type="button" className="button match-delete-confirm-button" disabled={deleting === match.id} onClick={() => removeMatch(match.id)}>{deleting === match.id ? 'Excluindo…' : 'Sim, excluir'}</button><button type="button" className="button outline" disabled={deleting === match.id} onClick={() => setConfirmDelete(null)}>Cancelar</button></div></div>}{(rowErrors[match.id] || match.reprocessing_error) && <p className="match-reprocess-error" role="alert">{rowErrors[match.id] || match.reprocessing_error}</p>}</li>
      })}</ul>}
  </main>
}
