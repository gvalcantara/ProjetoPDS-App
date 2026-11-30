async function responseError(response: Response, fallback: string): Promise<Error> {
  try { const body = await response.json(); if (typeof body.detail === 'string') return new Error(body.detail) } catch { /* keep fallback */ }
  return new Error(fallback)
}

export type PendingUpload = { id: string; filename: string; size: number; offset: number }
const CHUNK_SIZE = 4 * 1024 * 1024

export async function listPendingUploads(signal: AbortSignal): Promise<PendingUpload[]> {
  const response = await fetch('/api/uploads', { signal })
  if (!response.ok) throw await responseError(response, 'Não foi possível consultar os envios pendentes.')
  return response.json() as Promise<PendingUpload[]>
}

async function sendChunk(id: string, offset: number, chunk: Blob, verifying = false): Promise<number> {
  let response: Response | undefined
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      response = await fetch(`/api/uploads/${encodeURIComponent(id)}?offset=${offset}`, { method: 'PUT', body: chunk })
      break
    } catch (error) {
      if (attempt === 2) throw error
      await new Promise(resolve => setTimeout(resolve, 1000 * (attempt + 1)))
    }
  }
  if (verifying && response?.status === 409) throw new Error('O arquivo selecionado não corresponde ao vídeo do envio anterior.')
  if (!response || !response.ok) throw response ? await responseError(response, 'Não foi possível enviar uma parte do vídeo.') : new Error('Falha de conexão durante o envio.')
  const result: { offset: number } = await response.json()
  return result.offset
}

async function transferUpload(video: File, id: string, offset: number, chunkSize: number, onProgress?: (progress: number) => void): Promise<string> {
  onProgress?.(offset / video.size)
  while (offset < video.size) {
    const chunk = video.slice(offset, Math.min(video.size, offset + chunkSize))
    const next = await sendChunk(id, offset, chunk)
    if (next <= offset || next > video.size) throw new Error('Resposta inválida durante o envio.')
    offset = next
    onProgress?.(offset / video.size)
  }
  const finish = await fetch(`/api/uploads/${encodeURIComponent(id)}/complete`, { method: 'POST' })
  if (!finish.ok) throw await responseError(finish, 'Não foi possível concluir o envio.')
  const result: { id: string } = await finish.json()
  return result.id
}

export async function resumeUpload(video: File, session: PendingUpload, onProgress?: (progress: number) => void, onVerify?: (progress: number) => void): Promise<string> {
  if (video.name !== session.filename || video.size !== session.size) throw new Error('Selecione exatamente o mesmo arquivo usado no envio anterior.')
  // Compare all previously received bytes before appending, so same-name files cannot be mixed.
  for (let offset = 0; offset < session.offset;) {
    const end = Math.min(session.offset, offset + CHUNK_SIZE)
    const current = await sendChunk(session.id, offset, video.slice(offset, end), true)
    if (current < session.offset) throw new Error('O envio pendente mudou; atualize a página e tente novamente.')
    offset = end
    onVerify?.(offset / session.offset)
  }
  return transferUpload(video, session.id, session.offset, CHUNK_SIZE, onProgress)
}

export async function sendSubmission(video: File, calibration: { type: 'field'; data: object } | { type: 'camera'; file: File } | null, processingFps: number, detectBallActions: boolean, generatePositions: boolean, onProgress?: (progress: number) => void): Promise<string> {
  const form = new FormData()
  form.append('filename', video.name)
  form.append('size', String(video.size))
  if (calibration) form.append('calibration_type', calibration.type)
  form.append('generate_positions', String(generatePositions))
  form.append('processing_fps', String(processingFps))
  form.append('detect_ball_actions', String(detectBallActions))
  if (calibration?.type === 'field') form.append('field_data', JSON.stringify(calibration.data))
  else if (calibration?.type === 'camera') form.append('camera', calibration.file)
  const init = await fetch('/api/uploads', { method: 'POST', body: form })
  if (!init.ok) throw await responseError(init, 'Não foi possível iniciar o envio.')
  const session: { id: string; chunk_size: number } = await init.json()
  // Preserve the server-side session if a transfer fails or the page reloads.
  return transferUpload(video, session.id, 0, session.chunk_size, onProgress)
}

export type Position = { instante: number; x: number; y: number }
export type Trajectory = { id_rastreamento: number; posicoes: Position[]; time?: 0 | 1 | null }
export type BoundingBox = { id_rastreamento: number; instante: number; caixa: [number, number, number, number] }
export type BallAction = { instante: number; rotulo: string; confianca: number }
export type BallActions = { status: 'completed'; events: BallAction[] } | { status: 'failed'; error: string } | { status: 'not_requested' }
export type Team = { team: 0 | 1; name: string | null; color: string | null; score: number | null }
export type Submission = { bounding_boxes?: BoundingBox[]; video_metadata?: { fps: number; total_frames: number }; teams?: Team[]; id: string; status: 'received' | 'processing' | 'completed' | 'failed'; trajetorias?: Trajectory[]; cores_times_rgb?: Record<string, [number, number, number]>; positions_requested?: boolean; ball_actions?: BallActions; phase?: 'ball_actions'; error?: string; progress?: { frames_processed: number; total_frames: number | null; fps: number | null; estimated_seconds_remaining: number | null } }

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
  reprocessing_error?: string | null
  teams: Team[]
}

export async function listSubmissions(signal: AbortSignal): Promise<SubmissionSummary[]> {
  const response = await fetch('/api/submissions', { signal })
  if (!response.ok) throw new Error('Não foi possível carregar as partidas.')
  return response.json() as Promise<SubmissionSummary[]>
}

export async function reprocessSubmission(id: string): Promise<void> {
  const response = await fetch(`/api/submissions/${encodeURIComponent(id)}/reprocess`, { method: 'POST' })
  if (!response.ok) {
    let message = 'Não foi possível iniciar o reprocessamento.'
    try { const body = await response.json(); if (typeof body.detail === 'string') message = body.detail } catch { /* keep fallback */ }
    throw new Error(message)
  }
}

export async function deleteSubmission(id: string): Promise<{ files_removed: boolean }> {
  const response = await fetch(`/api/submissions/${encodeURIComponent(id)}`, { method: 'DELETE' })
  if (!response.ok) {
    let message = 'Não foi possível excluir a partida.'
    try { const body = await response.json(); if (typeof body.detail === 'string') message = body.detail } catch { /* keep fallback */ }
    throw new Error(message)
  }
  return response.json() as Promise<{ files_removed: boolean }>
}
