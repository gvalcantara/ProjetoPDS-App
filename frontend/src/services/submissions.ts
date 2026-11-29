export async function sendSubmission(video: File, calibration: { type: 'field'; data: object } | { type: 'camera'; file: File } | null, processingFps: number, detectBallActions: boolean, generatePositions: boolean): Promise<string> {
  const form = new FormData()
  form.append('video', video)
  if (calibration) form.append('calibration_type', calibration.type)
  form.append('generate_positions', String(generatePositions))
  form.append('processing_fps', String(processingFps))
  form.append('detect_ball_actions', String(detectBallActions))
  if (calibration?.type === 'field') form.append('field_data', JSON.stringify(calibration.data))
  else if (calibration?.type === 'camera') form.append('camera', calibration.file)
  const response = await fetch('/api/submissions', { method: 'POST', body: form })
  if (!response.ok) {
    let message = 'Não foi possível enviar os dados. Tente novamente.'
    try { const body = await response.json(); if (typeof body.detail === 'string') message = body.detail } catch { /* keep fallback */ }
    throw new Error(message)
  }
  const result: { id: string } = await response.json()
  return result.id
}

export type Position = { instante: number; x: number; y: number }
export type Trajectory = { id_rastreamento: number; posicoes: Position[]; time?: 0 | 1 | null }
export type BallAction = { instante: number; rotulo: string; confianca: number }
export type BallActions = { status: 'completed'; events: BallAction[] } | { status: 'failed'; error: string } | { status: 'not_requested' }
export type Team = { team: 0 | 1; name: string | null; color: string | null; score: number | null }
export type Submission = { video_metadata?: { fps: number; total_frames: number }; teams?: Team[]; id: string; status: 'received' | 'processing' | 'completed' | 'failed'; trajetorias?: Trajectory[]; cores_times_rgb?: Record<string, [number, number, number]>; positions_requested?: boolean; ball_actions?: BallActions; phase?: 'ball_actions'; error?: string; progress?: { frames_processed: number; total_frames: number | null; fps: number | null; estimated_seconds_remaining: number | null } }

export async function getSubmission(id: string, signal: AbortSignal): Promise<Submission> {
  const response = await fetch(`/api/submissions/${encodeURIComponent(id)}`, { signal })
  if (!response.ok) throw new Error('Não foi possível consultar o processamento. Tente novamente.')
  return response.json() as Promise<Submission>
}

export async function saveTeams(id: string, teams: Team[]): Promise<Submission> {
  const response = await fetch(`/api/submissions/${encodeURIComponent(id)}/teams`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ teams }) })
  if (!response.ok) throw new Error('Não foi possível salvar os dados dos times.')
  return response.json() as Promise<Submission>
}

export type SubmissionSummary = {
  id: string
  status: Submission['status']
  created_at: string | null
  video_filename: string | null
  teams: Team[]
}

export async function listSubmissions(signal: AbortSignal): Promise<SubmissionSummary[]> {
  const response = await fetch('/api/submissions', { signal })
  if (!response.ok) throw new Error('Não foi possível carregar as partidas.')
  return response.json() as Promise<SubmissionSummary[]>
}
