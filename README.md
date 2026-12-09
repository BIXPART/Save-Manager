# Save Manager

Aplicativo desktop para Windows e Linux que faz backup manual dos saves de jogos no Google Drive e permite restaurá-los em outro computador.

As regras de projeto, arquitetura e segurança estão em [AGENTS.md](AGENTS.md). Leia antes de alterar o código.

## Estado atual

**Etapa 1 — Fundação concluída:**

- Banco SQLite com migrações versionadas (`PRAGMA user_version`).
- Modelo de regras por sistema operacional (`save_roots`, `include`, `purge`, `restore_map`).
- Cadastro de jogos com UUID permanente e configurações isoladas.
- Módulo de segurança de caminhos (variáveis de ambiente, contenção por componente, zip-slip e links simbólicos).
- Testes automatizados sem dependência de rede.

**Etapa 2 — Interface concluída:**

- Janela principal azul com bandeja superior azul-escura.
- Menu hambúrguer que recolhe a bandeja deixando só o jogo selecionado.
- Seleção de jogos, destaque do selecionado e ícones apagados para os demais.
- Cadastro e configurações individuais (nome, ícone e regras por Windows/Linux), com validação.
- Datas de último backup na nuvem e último registro local.
- SAVE e LOAD visíveis, mas ainda avisam que a operação não está implementada.

**Pendente:** manipulação local de arquivos (Etapa 3), Google Drive (Etapa 4), Recovery (Etapa 5), testes multiplataforma (Etapa 6) e distribuição (Etapa 7).

## Requisitos

- Python 3.11 ou superior (testado com 3.14).
- PySide6 e bibliotecas do Google apenas para as etapas seguintes.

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

Os testes atuais não usam rede, Google Drive nem interface gráfica.

## Dados locais

- Windows: `%LOCALAPPDATA%\SaveManager`
- Linux: `$XDG_DATA_HOME/SaveManager` ou `~/.local/share/SaveManager`
- Sobrescrita para testes: variável `SAVE_MANAGER_DATA_DIR`

## Estrutura

```text
core/       regras de jogo, caminhos e (futuro) SAVE/LOAD
cloud/      integração com o Google Drive (pendente)
database/   SQLite, modelos e migrações
ui/         interface PySide6
tests/      testes automatizados
configs/    configurações locais; credenciais nunca são versionadas
```

## Segurança

- A credencial OAuth do Google Drive deve ficar em `configs/credentials.json` (instruções em `configs/README.md`).
- Credenciais e tokens nunca entram no repositório (ver `.gitignore`).
- Nenhuma operação destrutiva deve ocorrer fora dos `save_roots` configurados.
- O Drive é a fonte da verdade das versões; o SQLite é cache e histórico local.
