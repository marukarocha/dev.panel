<<<<<<< HEAD
# DevPanel

Painel nativo para Linux (GTK4 + libadwaita) que controla os servidores npm dos seus
projetos web: iniciar, pausar, reiniciar, parar e ver a saída em tempo real — tudo em
uma janela só, com visual Adwaita.

![Janela principal](screenshots/main.png)

## O que faz

- **Lista de serviços** com status ao vivo (No ar, Iniciando, Pausado, Parado, Falhou),
  porta/URL detectada e tempo no ar.
- **Iniciar / Parar** — o app roda `npm run <script>` (ou pnpm/yarn/bun, detectado por
  lockfile) em um grupo de processos próprio e encerra o grupo inteiro ao parar.
- **Pausar / Retomar** — `SIGSTOP` / `SIGCONT`: o processo congela de verdade e volta
  exatamente de onde estava (a porta continua reservada enquanto pausado).
- **Reiniciar** — para e sobe de novo, útil depois de mexer no código.
- **Logs ao vivo** por serviço, com botões de copiar e limpar. As URLs que aparecem na
  saída viram um botão para abrir no navegador.
- **Adicionar projeto existente**: escolhe a pasta, lê os scripts do `package.json`,
  detecta o gerenciador e sugere nome/porta.
- **Comando personalizado**: controla qualquer processo (CLIs, servidores que não são
  npm) com pasta de trabalho, porta opcional e os mesmos botões de iniciar/pausar.
- **Criar do zero**: gera um projeto Node mínimo (`package.json`, `server.js`,
  `page.html`) já registrado no painel, sem dependências e sem internet.
- **Detectar projetos**: varre uma pasta (até 3 níveis, ignorando `node_modules` e
  pastas ocultas) e adiciona os selecionados de uma vez.
- **Remover** do painel com confirmação — a pasta do projeto nunca é apagada.
- Tudo persistido em `~/.config/vertica-devpanel/services.json`.

![Adicionar projeto](screenshots/editor.png)

![Detectar projetos](screenshots/detect.png)

## Requisitos

- Linux com GTK 4.14+ e libadwaita 1.5+ (Ubuntu 24.04+, Fedora 40+, etc.)
- Python 3.10+ com PyGObject (`python3-gi`)
- Node.js + npm (pnpm/yarn/bun também funcionam se o projeto usar)

No Ubuntu/Debian:

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
```

## Rodar

```bash
./run.sh
```

O app procura o npm no `PATH`, no nvm (`~/.nvm/versions/node/*/bin`) e em caminhos
comuns — funciona mesmo abrindo pelo menu, onde o `PATH` costuma vir reduzido.

## Instalar no menu

```bash
./install.sh          # cria ~/.local/bin/devpanel, ícone e atalho no menu
./install.sh --uninstall
```

Depois é só procurar por **DevPanel** no menu ou rodar `devpanel`.

## Como usar

1. Clique em **Novo serviço** e escolha **Projeto existente** (ou **Criar do zero**).
2. Selecione a pasta e o script (`dev`, `start`, ...). A porta é opcional: quando
   preenchida, vai como `PORT` para o processo e, em projetos Vite, é passada como
   `--port`; com 0 o próprio projeto decide.
3. Use os botões do cartão: iniciar/parar, pausar/retomar, reiniciar, abrir no
   navegador e o console (`>_`). O menu `⋮` tem editar, copiar comando e remover.

Atalhos: `Ctrl+N` novo serviço · `Ctrl+D` detectar · `Ctrl+Q` sair.

### Exemplo: DeepSeek Harness (DSH)

![Aba de comando personalizado](screenshots/command.png)

![DeepSeek Harness rodando pelo painel](screenshots/dsh.png)

O script [`scripts/dsh-web.sh`](scripts/dsh-web.sh) encontra o `dsh` no `PATH` ou no
cache do npx e sobe a interface web com `--no-open` em uma porta livre. Para usar:

1. **Novo serviço → Comando**
2. Nome: `DeepSeek Harness`
3. Pasta de trabalho: a pasta que o DSH deve usar como workspace
4. Comando: `/caminho/para/devpanel/scripts/dsh-web.sh`
5. Porta: `0` (deixa o DSH escolher; evita conflito com um DSH já rodando na 3080)

O painel lê a URL (com o token) na saída, mostra `host:porta` e habilita o botão de
abrir no navegador. Sem o script, o comando pode ser `dsh web --port 0 --no-open`
desde que o `dsh` esteja no `PATH`.

![Confirmação de remoção](screenshots/remover.png)

## Notas de comportamento

- **Sair com serviços no ar** pergunta se você quer pará-los ou deixá-los rodando em
  segundo plano. Deixando rodando, o painel perde a referência deles ao fechar.
- **Pausar** usa `SIGSTOP` no grupo de processos: o servidor para de responder mas
  mantém a porta e o estado em memória.
- Serviços com erro aparecem como **Falhou**, com o código de saída na linha de apoio
  e o erro completo no console.
- Porta já ocupada gera um aviso, mas o serviço é iniciado mesmo assim.
- Cada serviço roda com `stdin` fechado: scripts que pedem entrada no terminal não
  funcionam.

![Estado vazio](screenshots/empty.png)

## Estrutura

```
devpanel/
├── devpanel.py          # ponto de entrada
├── core/
│   ├── store.py         # configuração persistida (JSON)
│   ├── npm.py           # npm/pnpm/yarn/bun, scripts, URLs, portas
│   ├── runner.py        # ciclo de vida do processo (start/pause/stop)
│   ├── discover.py      # varredura de projetos
│   └── scaffold.py      # criação de projeto Node mínimo
├── ui/
│   ├── app.py           # aplicação Adw
│   ├── window.py        # janela principal e ações
│   ├── cards.py         # cartão de serviço + console
│   ├── dialogs.py       # adicionar/editar e detectar
│   └── style.css        # visual
├── scripts/
│   └── dsh-web.sh       # sobe o DeepSeek Harness para o painel
├── icons/               # ícone do app
├── screenshots/
└── tests/
```

## Testes

```bash
python3 -m unittest discover -s tests -v
```

Cobrem configuração, detecção de gerenciador/scripts, extração de URL, varredura de
projetos, criação do scaffold e o ciclo completo do runner com um servidor Node real
(iniciar, pausar, retomar, reiniciar e parar).
=======
# dev.panel
>>>>>>> 06057e2449bdef418fc20565690060024c88243a
