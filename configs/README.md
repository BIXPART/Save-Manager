# Configurações locais

Esta pasta guarda arquivos de configuração locais. Nenhuma credencial real deve ser versionada.

## Google Drive

A integração usa OAuth 2.0 para aplicativo desktop (Desktop app) e o escopo `drive.file`, suficiente para criar e acessar apenas os arquivos do próprio Save Manager.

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

Na primeira operação de SAVE ou LOAD, o navegador abre para o consentimento. Depois disso o aplicativo reutiliza o refresh token em silêncio; só é preciso autorizar de novo se o acesso for revogado, se a tela de consentimento estiver em modo de teste (o Google expira o token em cerca de 7 dias) ou se o token for apagado.

`credentials.json` já está no `.gitignore` e nunca deve ser enviado ao repositório. Os tokens de acesso e refresh não ficam nesta pasta: são guardados no Windows Credential Manager/DPAPI ou no keyring do Linux. Se nenhum armazenamento seguro estiver disponível, o aplicativo avisa e usa um arquivo local com permissões restritas.
