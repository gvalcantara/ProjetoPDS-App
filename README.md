# Hattrick

Aplicação experimental de análise de partidas de futebol, com frontend React/TypeScript e backend Python/FastAPI.

## Executar localmente

Requisitos: Python 3.10 ou superior e Node.js 20, 22 ou superior (o Vite 6 também aceita Node.js 18).

### Backend

Na raiz do repositório, execute os comandos abaixo para criar o ambiente virtual, instalar as dependências e iniciar a API:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

A API estará disponível em `http://127.0.0.1:8000`. Para conferir se está ativa, acesse `http://127.0.0.1:8000/api/health`; a documentação interativa fica em `http://127.0.0.1:8000/docs`. Mantenha esse terminal aberto.

Nas próximas execuções, basta entrar em `backend`, ativar o ambiente com `source .venv/bin/activate` e executar novamente o comando `uvicorn` acima. Para encerrar a API, pressione `Ctrl+C`.

### Frontend

Em outro terminal, a partir da raiz do repositório, inicie a interface:

```bash
cd frontend
npm install
npm run dev
```

Abra o endereço informado pelo Vite. Para acessar de outro dispositivo na rede, execute `npm run dev -- --host 0.0.0.0` e abra o endereço de rede indicado. O Vite encaminha `/api` para a API local na porta 8000.

## Envio e calibração

Selecione um vídeo e avance para a calibração. Pause no quadro desejado, capture-o e marque as quatro linhas externas com pelo menos dois pontos cada. A linha e o ponto centrais são opcionais; o ponto central requer a linha central. Use os controles de zoom e as barras de rolagem para inspecionar o quadro. As coordenadas são registradas em pixels da resolução original e acompanham o instante do quadro.

Na calibração, escolha o início e o fim do trecho e a taxa de análise de 15, 30 ou 60 FPS. Ao selecionar apenas parte do vídeo, o navegador grava o trecho em tempo real antes do envio, usando WebM e MediaRecorder; mantenha a página aberta durante esse preparo. Se a taxa escolhida ultrapassar a taxa original, todos os quadros disponíveis serão processados. A compatibilidade de recorte depende do navegador.

Também é possível selecionar um YAML de parâmetros de câmera previamente gerado. O botão de envio armazena o vídeo e os dados selecionados em `storage/<id>/`; configure `HATTRICK_STORAGE` para escolher outro diretório. Após receber os arquivos, o backend processa o vídeo em segundo plano. Para marcações, estima os parâmetros com o modelo radial e exige que a resolução corresponda à do vídeo. As marcações pressupõem câmera fixa.

A API oferece `POST /api/submissions` com `multipart/form-data`: `video`, `calibration_type` (`field` ou `camera`), `processing_fps` (15, 30 ou 60; padrão 30) e, respectivamente, `field_data` (JSON com `width`, `height`, `frame_time_seconds` e `marks`) ou `camera` (arquivo YAML). O campo `video` já deve conter o trecho desejado. A documentação interativa está em `http://127.0.0.1:8000/docs`.

Consulte `GET /api/submissions/<id>` para obter o estado (`received`, `processing`, `completed` ou `failed`). Quando concluído, a resposta inclui `trajetorias`, com IDs e posições em coordenadas normalizadas e tempo em segundos; em caso de falha, inclui `error`. O resultado também é salvo em `storage/<id>/trajectories.json`. O processamento em segundo plano depende do processo da API: se ele for interrompido, trabalhos pendentes não são retomados automaticamente.

A inferência seleciona automaticamente CUDA quando disponível e CPU caso contrário. Para forçar CPU, configure `HATTRICK_DEVICE=cpu` antes de iniciar a API; para escolher uma GPU, use, por exemplo, `HATTRICK_DEVICE=0`. A escolha do dispositivo exige reiniciar a API. Na NVIDIA GeForce MX130, o ambiente foi validado com PyTorch 2.7.1 e torchvision 0.22.1 para CUDA 11.8; instale-os no ambiente virtual antes das demais dependências:

```bash
pip install torch==2.7.1 torchvision==0.22.1 --index-url https://download.pytorch.org/whl/cu118
```

## Testes

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest
cd ../frontend
npm run build
```

### Detecção de ações da bola

Na calibração, selecione **Detectar ações da bola** para processar o vídeo com o
checkpoint BAS incluído no wheel `hattrick-ai` 0.1.8. A análise de ações ocorre
após as trajetórias e pode demorar bastante. Na primeira execução, o torchvision
precisa baixar os pesos MViT pré-treinados; GPU CUDA é recomendada. Configure
`HATTRICK_DEVICE=cpu` para processar em CPU. Os instantes são relativos ao trecho
enviado e os eventos são estimativas; a confiança não identifica o jogador.

A API aceita o campo de formulário opcional `detect_ball_actions` (padrão
`false`). O resultado inclui `ball_actions` com estado `completed` e eventos,
`failed` e mensagem, ou `not_requested`. Uma falha do BAS preserva as trajetórias.
Submissões antigas podem não incluir esse campo. O processamento atual é offline.

### Análise somente de ações

Desmarque **Gerar posições dos jogadores** para executar somente o BAS, sem
calibração de campo. A API aceita `generate_positions=false`, dispensa
`calibration_type` e ativa a detecção BAS automaticamente. Quando as posições são
solicitadas (padrão para clientes antigos), a calibração continua obrigatória.
Os instantes dos eventos são relativos ao trecho enviado.

### Banco de dados e recuperação

As análises são registradas em `storage/hattrick.sqlite3` (ou no diretório indicado por `HATTRICK_STORAGE`). O banco guarda configurações e calibração da câmera, resultados de trajetórias e ações, cores estimadas e dados dos times. Os arquivos de vídeo continuam na pasta da submissão: faça backup do banco e das pastas juntos. Dados antigos em JSON são importados ao acessar a submissão.

Acesse **Partidas** no menu para listar as análises salvas e abrir seus resultados. Na tela de resultado, informe nomes, cores e gols e clique em **Salvar times e placar**. Campos de nome e gols vazios representam dados desconhecidos. O link **Abrir esta análise novamente** permite salvar o endereço da análise para recuperar resultados e vídeo depois de reiniciar o aplicativo. Os instantes correspondem ao vídeo ou trecho enviado. A API também expõe `PUT /api/submissions/<id>/teams` e `GET /api/submissions/<id>/video`.

As análises de posições também armazenam as caixas delimitadoras detectadas na imagem em `bounding_boxes`, por ID de rastreamento e instante em segundos. Cada `caixa` contém `[x1, y1, x2, y2]` em pixels do vídeo processado, sem normalização; a resolução pode ser consultada em `video_metadata`. Caixas não estão disponíveis para análises anteriores que não as registraram; para obtê-las, reprocesse o vídeo. As gravações são feitas em lotes e caixas parciais são descartadas se o processamento falhar.

Em **Partidas**, use **Reprocessar** ao lado de uma análise para executar novamente as opções originais com o vídeo e a calibração armazenados. Os novos resultados substituem os anteriores ao concluir; nomes, cores e placar dos times são preservados. Se o reprocessamento falhar, os resultados anteriores continuam disponíveis e a lista exibe a falha. O vídeo precisa continuar no armazenamento, e trabalhos interrompidos pelo encerramento da API não são retomados automaticamente.

Para excluir uma partida, abra **Partidas**, selecione **Excluir** e confirme. O aplicativo remove os dados da análise e os arquivos associados, incluindo o vídeo. Análises em processamento não podem ser excluídas até terminarem.

O envio pela interface é dividido em partes de até 4 MiB, com progresso e tentativas automáticas após falhas breves de conexão. O vídeo é gravado diretamente no armazenamento, evitando uma segunda cópia temporária completa no servidor. Se a página recarregar, abra Nova análise, selecione novamente o mesmo arquivo e escolha Retomar envio. O aplicativo confere os bytes já recebidos antes de continuar e preserva a calibração e as opções anteriores. O recorte no navegador continua sendo feito em tempo real; para trechos longos, prefira um arquivo já recortado.
