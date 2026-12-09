# Configurações locais

Esta pasta guarda arquivos de configuração locais. Nenhuma credencial real deve ser versionada.

## Google Drive

A integração com o Google Drive ainda não está implementada (Etapa 4). Quando estiver, o aplicativo usará:

```text
configs/credentials.json
```

Esse arquivo é o JSON de cliente OAuth 2.0 do tipo **App para computador** (Desktop app), baixado do Google Cloud Console. Ele contém o `client_id` e o `client_secret` do aplicativo.

Passos para obtê-lo:

1. Criar um projeto no Google Cloud Console.
2. Ativar a **Google Drive API**.
3. Configurar a tela de consentimento OAuth.
4. Criar uma credencial **OAuth client ID** do tipo **Desktop app**.
5. Baixar o JSON e salvar como `configs/credentials.json`.

O escopo usado será apenas `drive.file`, suficiente para criar e acessar os arquivos do próprio Save Manager.

`credentials.json` já está no `.gitignore` e nunca deve ser enviado ao repositório. Os tokens de acesso e refresh não ficam nesta pasta: serão guardados no Windows Credential Manager/DPAPI ou no keyring do Linux.
