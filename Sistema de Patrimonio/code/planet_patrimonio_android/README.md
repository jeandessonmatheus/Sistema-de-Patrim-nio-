# Planet Patrimonio Android

Projeto Android separado para acessar o sistema de patrimonio existente sem alterar o backend Flask atual.

## O que foi adicionado nesta versao

- Splash screen nativa (Android 12+ e fallback para versoes anteriores)
- Icone adaptativo do app
- Barra superior com acoes: Inicio, Atualizar, Abrir no navegador
- Pull-to-refresh
- Barra de progresso durante carregamento de paginas
- Alertas com cache local e tratamento de sessão expirada
- Camada de autenticação API com refresh automático de token
- Listas nativas de Ativos e OS (paginação e filtros)
- Telas nativas de detalhes de Ativo e OS (resumo, histórico/checklist, anexos, laudo)
- Estados de UX: carregando, vazio, erro com retry
- Release configurado para HTTPS obrigatório, sem cleartext/HTTP

## Como rodar

1. Suba o backend Flask atual:

```powershell
cd code/planet_patrimonio
python app.py
```

2. Abra `code/planet_patrimonio_android` no Android Studio.

3. Sincronize o Gradle e execute:
- `debug` no emulador (usa `APP_URL_DEBUG`)
- `release` para produção (usa `APP_URL_RELEASE` com HTTPS obrigatório)

## Configuracao de URL

Arquivo: `code/planet_patrimonio_android/gradle.properties`

- `APP_URL_DEBUG=http://10.0.2.2:5000/login`
- `APP_URL_RELEASE=https://SEU_DOMINIO/login`

Para testes locais em celular físico, use build `debug`. Build `release` deve apontar para domínio HTTPS válido.
O Gradle falha o build se `APP_URL_RELEASE` começar com `http://`.

## APK

Depois do build no Android Studio:

- Debug APK: `app/build/outputs/apk/debug/app-debug.apk`
- Release APK: `app/build/outputs/apk/release/app-release.apk`

## Observacoes

- `cleartext` (HTTP) é permitido somente no `debug`.
- Upload simples de imagem via seletor de arquivos esta habilitado no WebView.
- `release` bloqueia URL HTTP e exige HTTPS.
