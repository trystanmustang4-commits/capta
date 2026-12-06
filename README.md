# Capta

Baixa vídeos e áudio (MP3, M4A, FLAC…) de mais de 1.700 sites: YouTube, Instagram, TikTok, X/Twitter, Facebook, Twitch, Vimeo, SoundCloud, Reddit e outros.

O motor é o [yt-dlp](https://github.com/yt-dlp/yt-dlp), com `ffmpeg` para juntar áudio e vídeo e converter formatos. A interface roda num servidor local (`127.0.0.1:47821`) e abre numa janela de app do Edge.

## Instalar

Baixe a versão mais nova na página **Releases** deste repositório.

**Windows 10/11 (64 bits):** `CaptaSetup-<versão>.exe`
- Já vem com tudo: Python, yt-dlp, ffmpeg e Deno. Não precisa instalar mais nada.
- Instala só para o seu usuário, sem pedir administrador.
- O instalador não tem assinatura digital, então o Windows pode mostrar "O Windows protegeu o computador". Clique em **Mais informações → Executar assim mesmo**.
- **Legendas por IA é um pacote opcional**, escolhido na tela "Componentes" do instalador:
  - ocupa cerca de 300 MB a mais;
  - o modelo de IA (150 MB a 1,5 GB) é baixado no primeiro uso;
  - recomendado: 8 GB de RAM e processador de 64 bits com AVX2;
  - não precisa de placa de vídeo;
  - dá para adicionar depois em Ajustes → Dependências.

**Android 8 ou mais novo:** `Capta-<versão>-arm64-v8a.apk`
- É o APK da maioria dos celulares. Se não instalar, use o `universal`.
- Permita "instalar apps desconhecidos" quando o Android pedir.
- Os arquivos vão para `Download/Capta`.
- Para baixar de qualquer app, toque em **Compartilhar → Capta**.
- No Android não há legendas por IA, biblioteca com player nem login em sites. Essas funções são só do Windows.

**Atualizações:** ao abrir, os dois apps verificam se saiu versão nova e perguntam se você quer atualizar. Dá para desligar isso em Ajustes.

### Rodar a partir do código (Windows)

Rode `instalar.bat`. Ele cria o `.venv`, instala as dependências e o `ffmpeg` (pelo winget) e cria um atalho. Depois abra pelo `Capta.vbs`.

O app fecha sozinho cerca de 45 segundos depois que a janela é fechada, mas só se nenhum download estiver rodando. Downloads não terminados continuam de onde pararam quando o app abre de novo. Se o PC desligar no meio, o Capta abre na bandeja no próximo login para continuar. Dá para desligar isso em Ajustes.
## Funções

**Baixar**
- Cole um ou vários links (um por linha), arraste um link para a janela ou use "Colar".
- Download direto de vídeo ou MP3 em um clique, sem passar pela análise.
- Monitor da área de transferência: um link copiado em qualquer lugar é analisado automaticamente.
- Prévia com capa, canal, duração e as resoluções realmente disponíveis.
- Playlists e canais: selecione os itens um por um, filtre por nome ou baixe tudo como uma tarefa só.

**Formatos**
- Vídeo: melhor qualidade disponível, ou 4K / 2K / 1080p / 720p / 480p / 360p. Contêiner MP4, MKV ou WEBM. Codec automático (prefere H.264 na mesma resolução), H.264, VP9 ou AV1.
- Áudio: MP3, M4A, OPUS, FLAC, WAV ou AAC, de 128 a 320 kbps.
- Capa, metadados e capítulos embutidos no arquivo.
- Legendas por idioma (`pt.*,en.*`), inclusive as automáticas, embutidas no vídeo.

**🤖 Legendas por IA em pt-BR**
- Ative em Ajustes → "Legendas por IA", ou por download no campo "🤖 Legenda IA".
- **Só se não tiver legenda PT:** o Capta tenta primeiro a legenda oficial em português. A IA só roda se ela não existir.
- **Sempre:** gera a legenda por IA mesmo que já exista uma oficial.
- O botão 🤖 na fila ou no histórico gera a legenda para um vídeo que já foi baixado.
- Precisa do pacote opcional "Legendas por IA" (veja "Instalar").
- A transcrição usa [faster-whisper](https://github.com/SYSTRAN/faster-whisper) e roda no seu PC, na CPU. O modelo `small` é o recomendado. Os modelos ficam em `%APPDATA%\Capta\models` e são baixados na primeira vez.
- Fala em português é transcrita direto. Fala em outro idioma é transcrita e depois traduzida para pt-BR, pelo Google (online, melhor qualidade) ou por um tradutor offline (Argos, com ajustes de pt-PT para pt-BR). Se o Google falhar, o tradutor offline assume.
- O resultado vira uma faixa "Português (IA)" embutida no vídeo e também um arquivo `.pt-BR.srt` ao lado.

**Biblioteca e player**
- Grade com miniaturas e prévia animada ao passar o mouse.
- Player próprio com barra de controles completa, miniaturas na barra de progresso, legendas, velocidade, miniplayer e tela cheia. Continua de onde você parou.
- MKV, HEVC e outros formatos que o navegador não toca são convertidos na hora pelo `ffmpeg`. Quando o vídeo já é H.264, ele só troca o contêiner, sem recodificar.
- **Busca nas falas:** com "Nas falas" marcado, procura uma frase dentro das legendas e abre o vídeo no ponto exato.

**Inscrições**
- Acompanhe canais e playlists. O Capta confere a cada X minutos e baixa só os vídeos novos, numa subpasta com o nome do canal.
- Cada inscrição tem o próprio modo (vídeo ou áudio), qualidade e legenda por IA.
- Na hora de se inscrever, dá para baixar também os últimos N vídeos do canal.

**Bandeja e sistema**
- Ícone perto do relógio com as opções Abrir, Pausar/Retomar tudo, Pasta e Sair. Fechar a janela deixa o Capta na bandeja, e as inscrições continuam funcionando.
- Opção de iniciar com o Windows, já minimizado na bandeja.
- Ajustes → Dependências mostra o que falta (ffmpeg, Node, curl_cffi, IA) e instala com um clique.

**Recursos extras**
- Cortar um trecho (início e fim em mm:ss).
- Agendar o início do download para data e hora.
- Remover patrocínios, intros e pedidos de inscrição com SponsorBlock.
- Gravar lives desde o início.
- Downloads simultâneos e fragmentos paralelos configuráveis, para mais velocidade.
- Limite de velocidade e proxy.
- Cookies do navegador (Chrome, Edge, Firefox, Brave, Opera, Vivaldi) ou um arquivo `cookies.txt`, para vídeos privados, com restrição de idade ou só para membros.
- Pular vídeos que já foram baixados (arquivo de registro).
- Modelo de nome de arquivo personalizável. Playlists vão para uma subpasta numerada.
- Busca no YouTube e no SoundCloud dentro do app.
- Fila com pausar, retomar (continua de onde parou), tentar de novo, reordenar e ações em lote.
- Histórico com filtro, "abrir arquivo", "mostrar na pasta" e "baixar de novo".
- Notificação ao terminar e velocidade total na barra lateral.
- Botão para atualizar o yt-dlp. Os sites mudam com frequência, então atualize quando algum link parar de funcionar.
- Campo de argumentos extras para passar qualquer opção do yt-dlp.

## Onde ficam os dados

Tudo fica em `%APPDATA%\Capta\`:
- `settings.json`: ajustes
- `history.json`: histórico
- `queue.json`: fila pendente
- `archive.txt`: registro de vídeos já baixados

## Estrutura

```
capta/engine.py     fila, processos do yt-dlp, progresso, histórico
capta/server.py     API HTTP e SSE, janela do app, desligamento automático
capta/updater.py    procura versão nova nas Releases e instala
web/                interface (HTML, CSS, JS, sem build)
android/            app Android (Kotlin + Jetpack Compose)
instalador/         roteiro do instalador do Windows (Inno Setup)
empacotar.ps1       gera dist\CaptaSetup-<versão>.exe
publicar.ps1        gera o .exe e os .apk e publica uma Release no GitHub
```

## Publicar uma versão nova

1. Suba `__version__` em `capta/__init__.py`. O Android usa o mesmo número.
2. Faça commit e push das mudanças.
3. Rode `publicar.ps1 -Notas "o que mudou"`.

Os apps já instalados avisam os usuários na próxima vez que abrirem.

O APK precisa ser assinado sempre com a mesma chave, que fica fora do repositório. Sem ela, o Android não aceita a atualização.

## Licenças

- O app de Windows usa a licença MIT (`LICENSE`).
- O app Android usa a GPL-3.0 (`android/LICENSE`), porque usa a biblioteca youtubedl-android.
- Os componentes de terceiros e as licenças de cada um estão em `TERCEIROS.md`.

O Capta é um projeto independente. Não tem relação com o YouTube nem com nenhum outro site, serviço ou aplicativo citado aqui. Os nomes dos sites aparecem só para indicar compatibilidade.

## Aviso legal e uso responsável

O Capta é uma ferramenta de uso geral, como um navegador ou um gravador.

- Ele não hospeda, não indexa e não distribui nenhum conteúdo.
- Ele não contorna DRM (proteção contra cópia).
- Ele baixa só o que o site já entrega ao seu navegador.

Quem usa é o único responsável pelo que baixa e pelo que faz com os arquivos. Isso inclui respeitar os direitos autorais, as leis do seu país e os termos de uso de cada site. Baixe só conteúdo que você tem direito de baixar:
- o que é seu;
- o que é de domínio público;
- o que tem licença livre;
- o que é para uso pessoal, onde a lei permite.

O software é fornecido "no estado em que se encontra", sem garantias, conforme as licenças acima. Os autores não se responsabilizam pelo uso que terceiros fazem dele.