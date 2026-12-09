# Save Manager

Aplicativo desktop para Windows e Linux que faz backup manual dos saves de jogos no Google Drive e permite restaurá-los em outro computador.

As regras de projeto, arquitetura e segurança estão em [AGENTS.md](AGENTS.md). Leia antes de alterar o código.

## Estado atual

**Etapas 1 e 2 — Fundação e interface concluídas:**

- Banco SQLite com migrações versionadas (`PRAGMA user_version`), incluindo os IDs das pastas do Drive.
- Modelo de regras por sistema operacional (`save_roots`, `include`, `purge`, `restore_map`).
- Cadastro de jogos com UUID permanente e configurações isoladas.
- Módulo de segurança de caminhos (variáveis de ambiente, contenção por componente, zip-slip e links simbólicos).
- Janela principal azul, bandeja superior, menu hambúrguer, cadastro e configurações individuais.

**Etapas 3, 4 e 5 — SAVE, LOAD, Google Drive e Recovery implementados:**

- SAVE coleta os arquivos de `include`, copia para área temporária, compacta ZIP, calcula SHA-256 e envia para `SaveManager/<UUID>/Recovery/backup_NNNN.zip`.
- Upload validado por tamanho, MD5 e SHA-256 antes de atualizar o `index.json`.
- Retenção de dez versões, sem renumerar; a versão antiga só é removida depois da validação da nova.
- `game.json` e `index.json` são a fonte da verdade no Drive; o SQLite mantém cache e histórico.
- LOAD baixa e valida o ZIP, cria snapshot local com hash, executa `purge`, restaura com escrita segura e verifica todos os arquivos. Falhas após modificações disparam rollback verificado.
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
