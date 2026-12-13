# AGENTS.md — SAVE MANAGER

## 1. Identidade do projeto

Você é o agente de desenvolvimento responsável por criar o **Save Manager**, um aplicativo desktop multiplataforma para gerenciamento de saves de jogos.

O objetivo é permitir que usuários façam backup dos arquivos de salvamento de seus jogos no Google Drive e restaurem esses arquivos em outros computadores.

O aplicativo deverá funcionar em:

- Windows
- Linux

O funcionamento será totalmente manual. Nenhum backup, download ou sincronização deverá acontecer automaticamente.

**IMPORTANTE:** Antes de implementar qualquer funcionalidade, leia este documento inteiro. Ele contém os requisitos e as decisões de arquitetura do projeto.

---

## 2. Tecnologias obrigatórias

Utilize:

- Python como linguagem principal.
- PySide6 para a interface gráfica.
- SQLite para armazenamento local.
- Google Drive API para armazenamento na nuvem.
- ZIP para compactação dos backups.
- SHA-256 para verificação de integridade.

Priorize bibliotecas estáveis, código organizado e facilidade de manutenção.

Não introduza frameworks ou tecnologias adicionais sem necessidade.

---

## 3. Interface gráfica

### 3.1. Direção visual

A interface deve ser extremamente simples e minimalista.

**Não crie um dashboard complexo.**

Não adicione:
- Gráficos.
- Estatísticas.
- Painéis desnecessários.
- Animações exageradas.
- Informações que não tenham utilidade direta.
- Elementos decorativos em excesso.

A interface deve permitir que o usuário escolha um jogo e execute SAVE ou LOAD rapidamente.

### 3.2. Aparência

Utilize:

- Fundo azul.
- Bandeja superior azul-escura.
- Botão SAVE vermelho.
- Botão LOAD verde.
- Textos simples e legíveis.

### 3.3. Bandeja superior

A parte superior deverá conter os jogos cadastrados.

Deverá possuir um botão de menu representado por três linhas horizontais (hambúrguer).

Comportamento:

**Fechada:**
- Mostrar somente o ícone do jogo selecionado.

**Aberta:**
- Mostrar os ícones de todos os jogos.
- Destacar o jogo selecionado.
- Deixar os demais ícones parcialmente apagados.
- Apresentar uma opção para adicionar jogos.

Ao clicar em um ícone, o jogo correspondente deverá ser selecionado.

### 3.4. Menu de contexto

Ao clicar com o botão direito em um jogo, apresentar uma opção chamada "Configurações".

Ao clicar, abrir uma janela de configuração individual daquele jogo.

### 3.5. Tela principal

Mostrar somente:

- Jogo selecionado.
- Data do último backup na nuvem.
- Data do último registro local.
- Botão SAVE.
- Botão LOAD.

Definições:

- **Último backup na nuvem:** data e hora da versão mais recente presente no Drive, obtida do índice remoto (seção 6.1).
- **Último registro local:** data e hora da última operação local concluída com sucesso — SAVE finalizado ou snapshot de segurança do LOAD (seção 8.2, Etapa 2). Operações com falha não atualizam esse valor.

Não complicar a tela principal.

### 3.6. Estados, progresso e erros

- SAVE e LOAD devem exibir a etapa atual e bloquear uma nova operação enquanto houver outra em andamento para o mesmo jogo.
- Toda falha deve abrir uma janela com o log da operação, identificando a etapa e o caminho envolvido.
- Nenhuma janela de erro pode expor tokens, credenciais ou conteúdo dos arquivos.

---

## 4. Cadastro de jogos

O aplicativo não deverá possuir uma lista fixa de jogos.

O usuário poderá cadastrar qualquer jogo manualmente.

Cada jogo deverá receber um UUID permanente, gerado no cadastro.

O UUID não poderá mudar quando o usuário alterar o nome do jogo.

O cadastro deverá permitir configurações específicas para cada sistema operacional (Windows e Linux).

### 4.1. Modelo de regras

As regras de um jogo são definidas **por sistema operacional** e usam um modelo único, para evitar sobreposição entre "apagar", "substituir" e "destino":

- **`save_roots`** — diretórios base autorizados. Toda regra abaixo é relativa a um destes diretórios. Nenhuma operação pode sair deles.
- **`include`** — arquivos, pastas e padrões (ex.: `*.sav`) copiados para o ZIP durante o SAVE.
- **`purge`** — arquivos e pastas removidos do disco antes da restauração durante o LOAD.
- **Restauração automática** — cada membro do ZIP é restaurado para o mesmo caminho relativo ao `save_root` correspondente. A lista de membros de cada versão é gravada no `index.json`. O campo legado `restore_map` permanece apenas como reserva para backups antigos sem essa lista.

Regras:

- "Substituir" não é uma lista independente: substituir significa que o destino automático já existe e será sobrescrito.
- A interseção entre `purge` e os arquivos restaurados é permitida e equivale a "apagar e depois restaurar".
- Arquivos existentes no destino que não estão no backup nem no `purge` não são alterados.
- O plano completo de LOAD é calculado antes de qualquer modificação e é exatamente o que a prévia da seção 8.1 exibe.

### 4.2. Dados do cadastro

- Nome do jogo.
- Ícone (PNG, SVG ou ICO; cópia própria guardada na pasta de dados do aplicativo, nunca apenas um caminho externo).
- Regras por sistema operacional (`save_roots`, `include`, `purge`) e número de backups mantidos (5 a 20, padrão 10).

O cadastro é armazenado no SQLite (seção 10) e espelhado no Drive em `game.json` (seção 6.1), para permitir restauração em outro computador.

---

## 5. Configurações individuais

Cada jogo deverá possuir sua própria janela de configurações.

O usuário deverá conseguir modificar:

1. Nome.
2. Ícone.
3. Caminhos base do Windows (`save_roots`).
4. Caminhos base do Linux (`save_roots`).
5. Arquivos e pastas incluídos no SAVE (`include`).
6. Arquivos e pastas excluídos durante LOAD (`purge`).
7. Arquivos e pastas substituídos durante LOAD (destinos automáticos, iguais aos caminhos relativos do backup).
8. Número de backups mantidos (`retention_limit`, entre 5 e 20).

As configurações deverão ser armazenadas no SQLite e espelhadas no `game.json` do Drive.

Alterações nas configurações de um jogo não poderão modificar as configurações de outros jogos.

As regras de exclusão e substituição deverão ser explícitas e editáveis pelo usuário.

Toda alteração de configuração deve ser registrada no histórico de operações.

---

## 6. Integração com Google Drive

### 6.1. Estrutura de armazenamento e metadados

Meu Drive/
└── SaveManager/
    ├── UUID_DO_JOGO_1/
    │   ├── game.json
    │   └── Recovery/
    │       ├── index.json
    │       ├── backup_0001.zip
    │       ├── backup_0002.zip
    │       └── ...
    └── UUID_DO_JOGO_2/
        ├── game.json
        └── Recovery/

- `game.json` — configuração portátil do jogo (nome, ícone, regras por sistema operacional, `schema_version`, `updated_at`). Permite importar o jogo em outro computador.
- `index.json` — índice das versões daquele jogo: `version`, nome do arquivo, tamanho, SHA-256, `created_at` e `app_version`.
- Cada backup é enviado com propriedades customizadas (`appProperties`) contendo ao menos SHA-256, versão e data, para verificação e diagnóstico.
- O Drive é a **fonte da verdade** das versões. O SQLite guarda apenas cache e histórico local.
- O aplicativo deverá criar as pastas necessárias automaticamente durante o cadastro ou a primeira operação de SAVE.
- O `index.json` só pode ser atualizado depois que o ZIP estiver enviado e validado no Drive.
- Se o `index.json` estiver ausente ou inválido, o aplicativo deve reconstruí-lo a partir dos arquivos da pasta Recovery.

Cada jogo deverá possuir uma pasta independente.

O UUID será utilizado para identificar a pasta do jogo, evitando problemas caso seu nome seja alterado.

### 6.2. Autenticação e credenciais

- Utilizar a autenticação oficial do Google Drive API (OAuth 2.0 para aplicativo desktop).
- Escopo mínimo necessário: `drive.file` (acesso apenas a arquivos criados pelo próprio aplicativo). Não solicitar acesso amplo ao Drive.
- O ID de cliente OAuth e eventuais segredos ficam em arquivo de configuração local não versionado (ex.: `configs/credentials.json`, coberto pelo `.gitignore`) ou são informados pelo usuário. Nunca no código-fonte nem no repositório.
- Tokens de acesso e refresh são guardados no armazenamento seguro do sistema operacional (Windows Credential Manager/DPAPI; Linux Secret Service/keyring). Se não houver armazenamento seguro disponível, usar arquivo criptografado e avisar o usuário.
- Tokens, códigos de autorização e conteúdo de arquivos nunca devem aparecer em logs, mensagens de erro ou histórico do SQLite.
- O aplicativo deve tratar explicitamente: usuário não autenticado, token expirado ou revogado, falta de rede e cota excedida.

Não implementar sincronização automática.

---

## 7. Sistema SAVE

O SAVE será responsável por enviar os arquivos locais para o Google Drive.

Fluxo obrigatório:

1. Identificar os arquivos configurados para aquele jogo (`include` dentro dos `save_roots` do sistema operacional atual).
2. Verificar se os arquivos necessários existem, são legíveis e se há espaço livre suficiente na área temporária.
3. Copiar os arquivos selecionados para uma área temporária, garantindo um snapshot consistente durante a compactação.
4. Compactar os arquivos em ZIP, preservando os caminhos relativos aos `save_roots`.
5. Calcular o SHA-256 do pacote.
6. Enviar o pacote para a pasta Recovery daquele jogo, com `appProperties` (SHA-256, versão, data).
7. Verificar se o upload foi concluído: tamanho e `md5Checksum` retornados pelo Drive devem corresponder ao arquivo local.
8. Validar a integridade do arquivo enviado conforme a seção 6.1.
9. Registrar a nova versão no `index.json` do Drive e no histórico local.
10. Aplicar a política de retenção configurada para o jogo (5 a 20 versões).

Regras adicionais:

- Se nenhum arquivo for encontrado, o SAVE deve falhar. Não criar backup vazio.
- Antes do SAVE, validar que todos os caminhos resolvidos permanecem dentro dos `save_roots` (seção 8.4).
- Apenas uma operação por jogo pode estar em andamento por vez (lock local e verificação no Drive).
- A área temporária só pode ser apagada depois que o backup estiver validado no Drive.

### Regra de segurança do SAVE

**Nunca excluir um backup antigo antes de confirmar que o novo backup foi enviado e validado.**

Se o upload falhar:

- Preservar todos os backups anteriores.
- Não registrar o novo backup como válido.
- Informar o erro ao usuário.
- Preservar informações suficientes para diagnóstico.
- Remover o ZIP parcial do Drive quando identificável; se não for possível, registrar o arquivo órfão no log.

Se o limite configurado for ultrapassado, remover somente a versão mais antiga, depois da validação do novo backup.

---

## 8. Sistema LOAD

O LOAD será responsável por restaurar uma versão escolhida pelo usuário.

### 8.1. Seleção do backup

Ao clicar em LOAD:

1. Consultar as versões disponíveis no Google Drive (`index.json`; se ausente ou inválido, listar a pasta Recovery).
2. Apresentar o histórico de backups.
3. Mostrar data, horário, tamanho e versão de cada backup.
4. Permitir selecionar uma versão.
5. Calcular o plano de LOAD a partir do `game.json` e das configurações locais: arquivos baixados, destinos, arquivos que serão apagados e arquivos que serão sobrescritos.
6. Mostrar uma prévia dos arquivos que serão modificados, com os destinos resolvidos.
7. Solicitar confirmação inequívoca antes de iniciar.
8. Se o jogo não existir localmente, oferecer a importação a partir do `game.json` do Drive antes de continuar.

### 8.2. Fluxo obrigatório de restauração

A ordem deverá ser exatamente esta:

**ETAPA 1 — DOWNLOAD**

Baixar o backup escolhido para uma área temporária.

Validar a estrutura do ZIP e seu SHA-256 contra o `index.json` antes de continuar.

**ETAPA 2 — BACKUP LOCAL**

Criar um backup de segurança dos arquivos locais que poderão ser modificados, incluindo os que serão apagados pelo `purge`.

Guardar o snapshot com hash, em pasta de dados do aplicativo, fora dos `save_roots`.

Não prosseguir caso o backup de segurança não tenha sido criado, gravado e verificado.

**ETAPA 3 — EXCLUSÃO**

Apagar somente os caminhos do `purge`, depois de validar que cada caminho resolvido está dentro dos `save_roots`.

**ETAPA 4 — RESTAURAÇÃO**

Copiar os arquivos baixados para os destinos automáticos (mesmo caminho relativo ao `save_root`), usando escrita segura (arquivo temporário + renomeação) quando possível.

**ETAPA 5 — FINALIZAÇÃO**

Verificar que todos os arquivos do plano existem nos destinos e que os hashes conferem.

Registrar a data, horário, resultado, etapa e hashes no histórico.

Remover a área temporária somente após a verificação final.

### 8.3. Regras de segurança do LOAD

Se qualquer etapa falhar:

- Interromper imediatamente a operação.
- Não executar as etapas seguintes.
- Mostrar uma janela com o log do erro.
- Identificar a etapa em que ocorreu a falha.

Se a falha acontecer depois do início das modificações locais, tentar recuperar o estado anterior utilizando o backup de segurança criado na etapa 2.

A recuperação deverá incluir os arquivos removidos, substituídos e demais alterações realizadas pela operação.

A recuperação só pode ser considerada concluída depois de verificar que os arquivos restaurados existem e conferem com os hashes do snapshot. Se a verificação falhar, registrar o estado, preservar o snapshot e informar o usuário.

Não considerar uma restauração concluída enquanto a verificação final não tiver sido realizada.

### 8.4. Proteção dos diretórios

O aplicativo nunca deverá permitir exclusões fora dos caminhos autorizados nas configurações do jogo (`save_roots`).

Regras de caminho:

- Caminhos podem conter variáveis de ambiente suportadas: `%APPDATA%`, `%USERPROFILE%`, `%LOCALAPPDATA%` (Windows); `~`, `$HOME`, `$XDG_DATA_HOME` (Linux).
- Cada caminho é expandido, normalizado para absoluto e convertido para caminho real (`realpath`) antes de qualquer comparação.
- O caminho real precisa estar contido no caminho real de um `save_root`. A comparação deve ser por componente de caminho, não por prefixo de texto.
- No Windows, a comparação ignora maiúsculas/minúsculas e deve tratar junções e caminhos longos (acima de 260 caracteres).
- Links simbólicos, junções e atalhos que escapem de um `save_root` devem ser rejeitados.
- Membros do ZIP com caminho absoluto, com `..`, com unidade de disco ou que sejam links simbólicos devem ser rejeitados (proteção contra zip-slip).
- O aplicativo não deve confiar no caminho informado pelo usuário nem no caminho encontrado dentro do ZIP.
- Toda rejeição de caminho deve ser registrada no log com o motivo.

---

## 9. Backup Recovery

Cada jogo terá seu próprio histórico de versões.

O limite será configurável por jogo, entre 5 e 20 backups (padrão 10).

Funcionamento:

- Cada SAVE cria uma nova versão.
- As versões anteriores permanecem disponíveis.
- O nome segue `backup_NNNN.zip`, com numeração monotônica por jogo. Versões removidas pela retenção não são renumeradas.
- Ao ultrapassar o limite configurado, remover a mais antiga.
- A remoção só poderá acontecer depois da validação da nova versão e da atualização do `index.json`.
- Se a remoção da versão mais antiga falhar, manter o excesso temporariamente, registrar o erro e informar o usuário; nunca remover a versão recém-criada.
- A ordenação das versões usa `created_at` do `index.json`; em empate, o número da versão.

O usuário poderá selecionar qualquer uma das versões disponíveis para executar LOAD.

O Recovery não deverá misturar backups de jogos diferentes.

Os snapshots locais de segurança (seção 8.2) não fazem parte do Recovery e não contam para o limite configurado.

---

## 10. Banco de dados SQLite

Utilizar SQLite para armazenar:

- Cadastro dos jogos.
- UUID dos jogos.
- Nomes e ícones.
- Regras por sistema operacional (`save_roots`, `include`, `purge`) e número de backups mantidos (5 a 20, padrão 10).
- Identificadores das pastas no Google Drive.
- Cache do índice de versões (`version`, nome do arquivo, tamanho, SHA-256, `created_at`).
- Histórico de operações locais (etapa, resultado, erro).
- Datas dos últimos backups.
- Resultados e erros das operações.
- Snapshots locais de segurança (caminho, hash, data, operação de origem).

O SQLite é cache e histórico local. A fonte da verdade das versões e da configuração portátil é o Drive (`game.json` e `index.json`).

Organizar o banco de maneira que permita futuras alterações sem perder os cadastros existentes.

Utilizar migrações versionadas quando a estrutura do banco precisar ser modificada, com `schema_version` explícita.

---

## 11. Organização do código

Utilizar uma arquitetura modular.

Estrutura inicial sugerida:

SaveManager/
│
├── main.py
├── requirements.txt
├── README.md
├── AGENTS.md
│
├── core/
│   ├── game_manager.py
│   ├── backup_manager.py
│   ├── restore_manager.py
│   ├── recovery_manager.py
│   ├── file_manager.py
│   └── path_safety.py
│
├── cloud/
│   ├── google_drive.py
│   └── manifest.py
│
├── database/
│   ├── database.py
│   ├── models.py
│   └── migrations/
│
├── ui/
│   ├── main_window.py
│   ├── game_editor.py
│   ├── game_settings.py
│   ├── save_page.py
│   ├── load_page.py
│   └── recovery_page.py
│
├── configs/
│
└── tests/

A estrutura poderá ser aprimorada conforme a necessidade, mas mantenha cada responsabilidade separada.

A interface não deverá conter toda a lógica de manipulação dos arquivos.

O módulo `core/path_safety.py` é transversal: SAVE, LOAD e Recovery devem usá-lo para validar caminhos.

O diretório `configs/` não pode conter credenciais reais versionadas. Credenciais e tokens ficam fora do repositório (seção 6.2).

---

## 12. Confiabilidade e tratamento de erros

Todas as operações importantes deverão possuir tratamento de exceções.

Requisitos:

- Não perder backups existentes por falhas de upload.
- Não excluir arquivos locais sem backup de segurança.
- Não restaurar arquivos sem validar o pacote.
- Não permitir operações fora dos diretórios autorizados.
- Não criar backup vazio.
- Validar ZIP contra zip-slip, limites de descompressão e nomes malformados.
- Verificar espaço livre antes de copiar, compactar ou baixar.
- Impedir operações concorrentes no mesmo jogo.
- Registrar erros e etapas das operações.
- Limpar arquivos temporários somente quando for seguro.
- Preservar informações de operações interrompidas.
- Não considerar uma operação concluída sem verificar seu resultado.
- Nunca registrar tokens ou credenciais em logs.

Utilizar operações de escrita seguras e mecanismos de recuperação quando necessário.

Não prometer rollback bem-sucedido sem verificar que os arquivos anteriores foram efetivamente recuperados.

---

## 13. Desenvolvimento e testes

O desenvolvimento deverá ser dividido em etapas.

Uma etapa só é considerada concluída quando seus critérios de aceite e testes passarem. Testes que dependem do Drive devem usar uma implementação falsa ou uma conta de teste isolada.

### Etapa 1 — Fundação
- Estrutura do projeto.
- Configuração do ambiente Python.
- Banco SQLite com migrações.
- Módulo de segurança de caminhos.
- Cadastro de jogos.

### Etapa 2 — Interface
- Janela principal.
- Bandeja superior.
- Menu hambúrguer.
- Seleção de jogos.
- Cadastro e configurações individuais.
- Botões SAVE e LOAD.

### Etapa 3 — Manipulação local
- Identificação dos arquivos.
- Compactação ZIP com validação de segurança.
- Cálculo SHA-256.
- Backup local de segurança.
- Exclusão e restauração controladas.

### Etapa 4 — Google Drive
- Autenticação.
- Criação de pastas.
- Metadados (`game.json` e `index.json`).
- Upload.
- Download.
- Consulta de versões.
- Validação dos arquivos.
- Importação de jogo em outro computador.

### Etapa 5 — Recovery
- Histórico.
- Limite configurável de versões (5 a 20).
- Exclusão segura das versões antigas.
- Consistência entre `index.json` e a pasta Recovery.

### Etapa 6 — Testes
- Testes no Windows.
- Testes no Linux.
- Testes de falhas de conexão.
- Testes de ZIP corrompido.
- Testes de falhas durante LOAD.
- Testes de recuperação local.
- Testes de segurança de caminhos.
- Testes com implementação falsa do Drive (sem rede).

### Etapa 7 — Distribuição
- Preparar executável para Windows.
- Preparar distribuição para Linux.
- Documentar instalação e utilização.

---

## 14. Regras de trabalho para o agente

Estas regras são obrigatórias durante todo o desenvolvimento:

1. Leia este AGENTS.md antes de começar qualquer tarefa.
2. Respeite os requisitos definidos neste documento.
3. Não transforme a interface em um dashboard complexo.
4. Não adicione funcionalidades que não foram solicitadas.
5. Não altere regras de SAVE e LOAD sem necessidade e justificativa.
6. Não remova funcionalidades já implementadas sem autorização.
7. Antes de modificar arquivos importantes, entenda como o código existente funciona.
8. Preserve a compatibilidade com Windows e Linux.
9. Separe interface, banco de dados, manipulação de arquivos e integração com a nuvem.
10. Teste as funcionalidades antes de considerá-las concluídas.
11. Não utilize dados fictícios como se fossem backups reais.
12. Não exponha credenciais do Google Drive.
13. Não execute operações destrutivas durante testes sem utilizar dados de teste isolados.
14. Documente alterações importantes.
15. Informe claramente o que foi implementado, o que foi testado e o que ainda está pendente.
16. Trate o Drive como fonte da verdade: mantenha `game.json` e `index.json` atualizados e recuperáveis; o SQLite é cache e histórico local.

---

## 15. Decisões de arquitetura fechadas

Estas decisões não devem ser reabertas sem justificativa explícita:

1. O Drive é a fonte da verdade das versões e da configuração portátil; o SQLite é cache e histórico local.
2. Hash e metadados das versões vivem no Drive (`index.json` + `appProperties`).
3. A configuração portátil do jogo vive em `game.json`, permitindo restauração em outro computador.
4. O modelo de regras é único por sistema operacional: `save_roots`, `include`, `purge`; a restauração é automática para o mesmo caminho relativo.
5. Caminhos usam variáveis de ambiente, são normalizados para caminho real e validados por componente.
6. O escopo OAuth é o mínimo necessário (`drive.file`) e credenciais ficam fora do repositório.
7. A numeração das versões é monotônica (`backup_NNNN.zip`) e não é renumerada pela retenção.
8. As operações são manuais e no máximo uma por jogo por vez.

### Regra final

A prioridade do Save Manager é:

**SEGURANÇA DOS SAVES > CONFIABILIDADE > FUNCIONALIDADE > APARÊNCIA.**

A interface deve continuar simples, enquanto a implementação interna deve ser robusta.

O resultado esperado é um aplicativo leve, confiável, multiplataforma e fácil de utilizar, permitindo que qualquer pessoa gerencie os saves de seus jogos sem precisar manipular manualmente seus arquivos.
