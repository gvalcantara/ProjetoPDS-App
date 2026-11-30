import { useEffect, useRef, useState, type ChangeEvent, type DragEvent, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles.css'
import Calibration from './Calibration'
import AnalysisResult from './AnalysisResult'
import Matches from './Matches'
import { listPendingUploads, resumeUpload, type PendingUpload } from './services/submissions'

type IconName = 'home' | 'upload' | 'arrow' | 'play' | 'check' | 'film' | 'close' | 'spark' | 'chart'
function Icon({ name, size = 20 }: { name: IconName; size?: number }) {
  const paths: Record<IconName, ReactNode> = {
    home: <><path d="m3 10 9-7 9 7"/><path d="M5 9v11h14V9M9 20v-7h6v7"/></>,
    upload: <><path d="M12 16V4m-4 4 4-4 4 4"/><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/></>,
    arrow: <><path d="M4 12h16M14 6l6 6-6 6"/></>,
    play: <path d="m9 6 10 6-10 6z"/>,
    check: <path d="m5 12 4 4L19 6"/>,
    film: <><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 5v14M17 5v14M3 9h4M3 15h4M17 9h4M17 15h4"/></>,
    close: <path d="M5 5l14 14M19 5 5 19"/>,
    spark: <><path d="m12 3 1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7L12 3Z"/><path d="m19 16 .7 2.3L22 19l-2.3.7L19 22l-.7-2.3L16 19l2.3-.7L19 16Z"/></>,
    chart: <><path d="M4 19h16M6 16v-4M11 16V8M16 16V5"/></>,
  }
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]}</svg>
}

function Logo() { return <a className="brand" href="#/" aria-label="Hattrick, início"><span className="brand-mark"><span/><span/><span/></span><span>hattrick<span className="brand-dot">.</span></span></a> }
function Field() {
  return <div className="field-card" aria-label="Ilustração de posições de jogadores em um campo de futebol">
    <div className="field-top"><span><span className="live-dot"/> VISÃO TÁTICA</span><span>CAMPO 01 / 01</span></div>
    <div className="pitch"><div className="pitch-mid"/><div className="pitch-circle"/><div className="box box-left"/><div className="box box-right"/><div className="goal goal-left"/><div className="goal goal-right"/>
      <span className="player yellow p1">01</span><span className="player yellow p2">04</span><span className="player yellow p3">08</span><span className="player yellow p4">10</span><span className="player yellow p5">11</span>
      <span className="player white p6">01</span><span className="player white p7">03</span><span className="player white p8">06</span><span className="player white p9">09</span><span className="player white p10">11</span>
      <span className="ball"/><span className="trajectory"/>
    </div><div className="field-bottom"><span><i className="legend yellow-legend"/> EQUIPE A <i className="legend white-legend"/> EQUIPE B</span><span>VISUALIZAÇÃO ILUSTRATIVA</span></div>
  </div>
}
function Home() { return <><section className="hero"><div className="hero-copy"><div className="eyebrow"><span className="eyebrow-dot"/> INTELIGÊNCIA EM CAMPO <span className="eyebrow-line"/> FUTEBOL + TECNOLOGIA</div><h1>Veja o jogo<br/><em>por inteiro.</em></h1><p>Transforme vídeos de futebol em uma nova forma de enxergar a partida. Acompanhe o movimento, visualize trajetórias e descubra o que acontece em campo.</p><div className="hero-actions"><a className="button primary" href="#/enviar">Começar análise <Icon name="arrow" size={19}/></a><a className="action-caption" href="#/partidas">Ver partidas salvas ↗</a></div><div className="hero-foot"><span>FEITO PARA QUEM VIVE O FUTEBOL</span><span>01 — 03</span></div></div><div className="hero-visual"><div className="visual-label"><span>UMA NOVA PERSPECTIVA</span><span>✳</span></div><Field/><div className="visual-caption"><span>DO VÍDEO PARA O CAMPO.</span><span>↗</span></div></div></section><section className="how"><div className="section-heading"><div><span className="section-kicker">SIMPLES ASSIM</span><h2>Da partida à perspectiva.</h2></div><p>Uma maneira mais clara de acompanhar cada movimento.</p></div><div className="steps"><Step number="01" icon="upload" title="Envie seu vídeo" text="Escolha uma gravação da partida que deseja analisar."/><Step number="02" icon="spark" title="Prepare a análise" text="Configure a referência do campo para o processamento."/><Step number="03" icon="chart" title="Explore o jogo" text="Visualize as posições e trajetórias estimadas em campo."/></div></section></> }
function Step({number,icon,title,text}:{number:string;icon:IconName;title:string;text:string}) {return <article className="step"><div className="step-head"><span className="step-icon"><Icon name={icon}/></span><span>{number} / 03</span></div><h3>{title}</h3><p>{text}</p></article>}
function Upload() {
  const [calibrating,setCalibrating]=useState(false); const [file,setFile]=useState<File|null>(null); const [error,setError]=useState(''); const [dragging,setDragging]=useState(false); const input=useRef<HTMLInputElement>(null); const [url,setUrl]=useState('')
  useEffect(()=>{if(!file){setUrl('');return} const objectUrl=URL.createObjectURL(file);setUrl(objectUrl);return()=>URL.revokeObjectURL(objectUrl)},[file])
  const [pendingUploads,setPendingUploads]=useState<PendingUpload[]>([]); const [resuming,setResuming]=useState(false); const [resumeMessage,setResumeMessage]=useState('')
  useEffect(()=>{const controller=new AbortController();listPendingUploads(controller.signal).then(setPendingUploads).catch(()=>{});return()=>controller.abort()},[])
  const matchingUpload = file ? pendingUploads.find(upload => upload.filename === file.name && upload.size === file.size) : undefined
  async function resumePending() {
    if (!file || !matchingUpload || resuming) return
    setResuming(true); setError(''); setResumeMessage('Conferindo o arquivo selecionado…')
    try {
      const id = await resumeUpload(file, matchingUpload, progress => setResumeMessage(`Enviando vídeo: ${Math.floor(progress * 100)}%`), progress => setResumeMessage(`Conferindo o arquivo: ${Math.floor(progress * 100)}%`))
      window.location.hash = `/analise/${id}`
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Não foi possível retomar o envio.'); setResuming(false); setResumeMessage('') }
  }

  function choose(next:File|undefined){if(resuming || !next)return; if(!next.type.startsWith('video/') && !/\.(mp4|mov|webm|m4v)$/i.test(next.name)){setError('Selecione um arquivo de vídeo válido.');return}setError('');setFile(next)}
  function drop(event:DragEvent<HTMLDivElement>){event.preventDefault();setDragging(false);choose(event.dataTransfer.files[0])}
  function onChange(event:ChangeEvent<HTMLInputElement>){choose(event.target.files?.[0]);event.target.value=''}
  if (calibrating && file && url) return <Calibration videoFile={file} videoUrl={url} onBack={() => setCalibrating(false)}/>
  return <main className="upload-main"><div className="breadcrumb"><a href="#/">INÍCIO</a><span>/</span><span>NOVA ANÁLISE</span></div><div className="upload-heading"><div><div className="eyebrow"><span className="eyebrow-dot"/> NOVA ANÁLISE</div><h1>Todo grande jogo<br/><em>começa aqui.</em></h1><p>Selecione o vídeo da partida para dar o primeiro passo.</p></div><div className="step-counter"><span>PRIMEIRO PASSO</span><strong>01 <small>/ 03</small></strong></div></div>{pendingUploads.length > 0 && <div className="pending-uploads" role="status"><strong>Há {pendingUploads.length === 1 ? 'um envio interrompido' : `${pendingUploads.length} envios interrompidos`}.</strong><span> Selecione o mesmo arquivo para continuar de onde parou.</span></div>}<div className="upload-grid"><section className="upload-panel"><div className="panel-heading"><div><span className="section-kicker">ARQUIVO DA PARTIDA</span><h2>Seu vídeo</h2></div><span className="panel-number">01</span></div><input ref={input} type="file" accept="video/*,.mp4,.mov,.webm,.m4v" onChange={onChange} hidden/>{!file ? <div className={`dropzone ${dragging?'dragging':''}`} onDragOver={e=>{e.preventDefault();setDragging(true)}} onDragLeave={()=>setDragging(false)} onDrop={drop}><div className="upload-icon"><Icon name="upload" size={27}/></div><h3>Arraste seu vídeo até aqui</h3><p>ou escolha um arquivo no seu dispositivo</p><button className="button outline" onClick={()=>input.current?.click()}>Selecionar vídeo <Icon name="arrow" size={17}/></button><span className="formats">VÍDEOS MP4, MOV OU WEBM</span></div> : <div className="selected"><div className="selected-title"><div className="file-icon"><Icon name="film" size={22}/></div><div className="file-meta"><strong>{file.name}</strong><span>{(file.size / 1024 / 1024).toFixed(1)} MB · Vídeo selecionado</span></div><button className="remove" disabled={resuming} aria-label="Remover vídeo" onClick={()=>{setFile(null);setError('')}}><Icon name="close"/></button></div>{url && <video className="preview" controls src={url}>Seu navegador não suporta a reprodução deste vídeo.</video>}<button className="change-file" disabled={resuming} onClick={()=>input.current?.click()}>Escolher outro vídeo <Icon name="arrow" size={16}/></button></div>}{error && <p className="error" role="alert">{error}</p>}{matchingUpload && <div className="resume-upload"><strong>Envio anterior encontrado: {Math.floor(matchingUpload.offset / matchingUpload.size * 100)}%</strong><p>O arquivo será conferido antes de continuar. A calibração e as opções anteriores serão mantidas.</p><button type="button" className="button outline" disabled={resuming} onClick={resumePending}>{resuming ? 'Retomando…' : 'Retomar envio'}</button>{resumeMessage && <p role="status">{resumeMessage}</p>}</div>}<div className="panel-footer"><span><Icon name="check" size={16}/> Seleção local no navegador</span><button className="button primary" disabled={!file || !url || resuming} onClick={() => setCalibrating(true)}>Continuar <Icon name="arrow" size={17}/></button></div><p className="pending">Na próxima etapa, prepare a calibração do campo.</p></section><aside className="tips"><div className="tips-top"><span className="tip-icon">✳</span><span>ANTES DE COMEÇAR</span></div><h2>Um bom vídeo faz<br/>toda a diferença.</h2><p>Para preparar sua análise, escolha uma gravação que facilite a visualização da partida.</p><div className="tip"><span>01</span><div><strong>Câmera fixa</strong><p>Prefira gravações sem movimentação da câmera.</p></div></div><div className="tip"><span>02</span><div><strong>Campo visível</strong><p>As marcações do campo ajudam na calibração.</p></div></div><div className="tip"><span>03</span><div><strong>Boa visualização</strong><p>Escolha um vídeo em que os jogadores estejam visíveis.</p></div></div><div className="tips-bottom">PREPARE O VÍDEO. <span>O JOGO É SEU.</span></div></aside></div></main>
}
function App(){const [path,setPath]=useState(window.location.hash);useEffect(()=>{const handler=()=>{setPath(window.location.hash);window.scrollTo(0,0)};window.addEventListener('hashchange',handler);return()=>window.removeEventListener('hashchange',handler)},[]);const upload=path.startsWith('#/enviar');const matches=path.startsWith('#/partidas');const analysis=path.match(/^#\/analise\/([a-f0-9]{32})$/);return <div className="app"><header className="header"><Logo/><nav aria-label="Navegação principal"><a className={!upload && !matches && !analysis?'active':''} href="#/">Início</a><a className={matches || analysis?'active':''} href="#/partidas">Partidas</a><a className={upload?'active':''} href="#/enviar">Nova análise</a></nav><a className="header-cta" href="#/enviar">Enviar vídeo <Icon name="arrow" size={16}/></a></header>{analysis?<AnalysisResult backLabel="Voltar às partidas" id={analysis[1]} videoUrl={`/api/submissions/${analysis[1]}/video`} onBack={() => { window.location.hash = "/partidas" }}/>:matches?<Matches/>:upload?<Upload/>:<main><Home/></main>}<footer><Logo/><span>UMA NOVA FORMA DE VER O JOGO.</span><span>HATTRICK © 2026</span></footer></div>}

createRoot(document.getElementById('root')!).render(<App />)
