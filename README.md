# Save Manager

Aplicativo desktop para Windows e Linux que faz backup manual dos saves de jogos no Google Drive e permite restaurá-los em outro computador.

As regras de projeto, arquitetura e segurança estão em [AGENTS.md](AGENTS.md). Leia antes de alterar o código.

## Estado atual

**Etapas 1 e 2 — Fundação e interface concluídas:**

- Banco SQLite com migrações versionadas (`PRAGMA user_version`), incluindo os IDs das pastas do Drive.
- Modelo de regras por sistema operacional (`save_roots`, `include`, `purge`). Cada arquivo do backup é restaurado automaticamente para o mesmo caminho relativo ao diretório base; mapas manuais de destinos de backups antigos continuam sendo respeitados apenas como reserva.
- Cadastro de jogos com UUID permanente e configurações isoladas.
- Módulo de segurança de caminhos (variáveis de ambiente, contenção por componente, zip-slip e links simbólicos).
- Janela principal azul, bandeja superior, menu hambúrguer, cadastro e configurações individuais.
- Editor de regras com seletores de pasta/arquivo e digitação manual. No cadastro, por padrão o `purge` usa a mesma lista do `include`; uma opção permite configurar uma lista de exclusão separada.
- `purge` aceita os mesmos caminhos, pastas e padrões do `include` (por exemplo, `Saves/*.sav`).

**Etapas 3, 4 e 5 — SAVE, LOAD, Google Drive e Recovery implementados:**

- SAVE coleta os arquivos de `include`, copia para área temporária, compacta ZIP, calcula SHA-256 e envia para `SaveManager/<UUID>/Recovery/backup_NNNN.zip`.
- Depois da validação no Drive, o SAVE também guarda uma cópia local do ZIP na pasta `backups/<nome do jogo> [UUID]/saves` e aplica a mesma retenção local configurada para o jogo.
- Upload validado por tamanho, MD5 e SHA-256 antes de atualizar o `index.json`.
- Número de backups mantidos por jogo entre 5 e 20 (padrão 10), sem renumerar; a versão antiga só é removida depois da validação da nova.
- `game.json` e `index.json` são a fonte da verdade no Drive; o SQLite mantém cache e histórico.
- LOAD baixa e valida o ZIP, cria snapshot local com hash na pasta `backups/<nome do jogo> [UUID]/safety`, executa `purge`, restaura com escrita segura e verifica todos os arquivos. Falhas após modificações disparam rollback verificado.
- Autenticação OAuth 2.0 para aplicativo desktop com escopo `drive.file`. O primeiro consentimento abre o navegador; os próximos acessos usam o refresh token em silêncio.
- Tokens ficam no keyring do sistema ou no DPAPI do Windows (arquivo protegido como último recurso) e nunca são gravados em logs.
- Prévia do plano de LOAD com confirmação antes de qualquer alteração.
- Importação de jogos a partir do `game.json` do Drive no botão de importar da bandeja.

**Pendente:** testes manuais em Linux e distribuição (Etapas 6 e 7).

## Requisitos

- Python 3.11 ou superior (testado com 3.14).
- PySide6, bibliotecas do Google (Drive/OAuth) e `keyring` (instalados via `requirements.txt`).

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux:   source .venv/bin/activate
pip install -r requirements.txt
```

## Executar

```bash
python main.py
```

Na primeira execução o banco é criado em `%LOCALAPPDATA%\SaveManager` (Windows) ou `~/.local/share/SaveManager` (Linux). A variável `SAVE_MANAGER_DATA_DIR` sobrescreve esse diretório.

## Iniciar com um clique

- **Windows:** dê dois cliques em `iniciar.bat`.
- **Linux:** execute `./iniciar.sh` (ou dê dois cliques, se o gerenciador de arquivos permitir executar o arquivo). Se aparecer “permissão negada”, rode `chmod +x iniciar.sh` uma vez.

Os scripts procuram uma versão compatível do Python, criam a pasta `.venv` na primeira execução e instalam as dependências de `requirements.txt`. Se der erro, a janela do Windows permanece aberta para leitura da mensagem. No Linux, execute pelo terminal para ver o erro.

## Testes

```bash
python -m unittest discover -s tests -v
```

Os testes usam um Drive falso em memória e não dependem de rede, credenciais ou de uma conta real. Os testes de interface rodam em modo offscreen.

## Dados locais

- Windows: `%LOCALAPPDATA%\SaveManager`
- Linux: `$XDG_DATA_HOME/SaveManager` ou `~/.local/share/SaveManager`
- Sobrescrita para testes: variável `SAVE_MANAGER_DATA_DIR`

## Backups locais

A pasta `backups/` fica ao lado do `main.py` na execução pelo código-fonte, ou ao lado do executável na distribuição. Cada jogo cadastrado ou importado ganha uma subpasta própria, por exemplo:

```text
backups/
└── Hollow Knight Silksong [1a2b3c4d]/
    ├── saves/
    │   ├── backup_0001.zip
    │   └── backup_0002.zip
    └── safety/
        └── 20261212T150000Z-aaaaaaaa/
            ├── files/
            └── snapshot.json
```

- `saves/` contém cópias locais dos backups já validados no Google Drive, com o mesmo limite de backups configurado para o jogo. O Drive continua sendo a fonte da verdade; se a cópia local falhar, o SAVE no Drive não é desfeito e o aplicativo avisa.
- `safety/` contém os snapshots locais criados antes de cada LOAD para permitir rollback verificado.
- O nome da pasta é definido no cadastro e inclui os oito primeiros caracteres do UUID para não colidir com outro jogo de mesmo nome. Renomear o jogo não move os backups existentes.
- Jogos cadastrados antes desta versão recebem a pasta automaticamente na próxima abertura.
- Em instalações somente leitura, defina `SAVE_MANAGER_BACKUPS_DIR` para uma pasta gravável. O aplicativo não move backups silenciosamente.
- A pasta `backups/` está no `.gitignore` e nunca deve ser versionada.

## Estrutura

```text
core/       regras de jogo, SAVE/LOAD, snapshots, trava e segurança de caminhos
cloud/      autenticação e integração com o Google Drive (game.json, index.json, backups)
database/   SQLite, modelos e migrações
ui/         interface PySide6
tests/      testes automatizados com Drive falso
configs/    configurações locais; credenciais nunca são versionadas
```

## Segurança

- A credencial OAuth do Google Drive deve ficar em `configs/credentials.json` (instruções em `configs/README.md`).
- Credenciais e tokens nunca entram no repositório (ver `.gitignore`).
- Nenhuma operação destrutiva deve ocorrer fora dos `save_roots` configurados.
- O Drive é a fonte da verdade das versões; o SQLite é cache e histórico local.
