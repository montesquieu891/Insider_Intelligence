# T7 — Guía de despliegue (Vercel + GitHub Actions + alertas) · USD 0/mes

Flujo de `.github/workflows/live_sync_deploy.yml`: **sync EDGAR incremental → export estático (`dist/`) → deploy a Vercel → alertas de clusters primarios**. Corre en días hábiles a las 08:45 ET (pre-market) y a las 21:30/22:30 ET (post-cierre), y también a mano desde *Actions › live-sync-deploy › Run workflow*.

Nada sensible vive en el repo: los secrets se cargan en GitHub (*Settings › Secrets and variables › Actions*). `data/live/` y `dist/` están en `.gitignore`.

## 1. Requisito: `SEC_USER_AGENT` (obligatorio)

1. *Settings › Secrets and variables › Actions › New repository secret*.
2. Nombre `SEC_USER_AGENT`, valor `Nombre Apellido email@dominio.com` (política Fair Access de la SEC).

Sin este secret el job falla en el paso **Check SEC_USER_AGENT** antes de emitir cualquier request.

## 2. Vercel (opcional; sin esto `dist/` se sube como *artifact* del run)

1. Creá y vinculá el proyecto una sola vez, desde la raíz del repo, con un `dist/` ya exportado (sección 5):
   ```powershell
   npx vercel@latest login
   ```
   ```powershell
   npx vercel@latest link --cwd dist
   ```
   Respondé que **no** a vincular un proyecto existente y poné un nombre (p. ej. `insider-intelligence`): Vercel lo crea. En *Project Settings › Build & Development* dejá *Framework Preset* = **Other** y *Build Command* / *Output Directory* / *Root Directory* vacíos: el workflow sube `dist/` ya construido (`vercel deploy dist --prod`) y Vercel no compila nada.
2. **`VERCEL_ORG_ID`** y **`VERCEL_PROJECT_ID`**:
   ```powershell
   Get-Content dist\.vercel\project.json
   ```
   `orgId` → `VERCEL_ORG_ID`, `projectId` → `VERCEL_PROJECT_ID` (también en *Project Settings › General*). `dist/` está ignorado por Git, así que ese `.vercel/` nunca se commitea; cada export regenera `dist/` pero conserva `dist/.vercel/` (y borra el `.env.local` que deja `vercel link`, que no hace falta para desplegar).
3. **`VERCEL_TOKEN`**: *Account Settings › Tokens › Create Token* (scope: tu cuenta o team; expiración a elección).
4. Cargá los tres como *repository secrets* en GitHub.
5. Plan Hobby de Vercel: gratis para uso personal/no comercial; ~3 deploys por día hábil quedan muy por debajo del límite diario.

`dist/vercel.json` (generado) fija `Cache-Control: no-cache, must-revalidate` para `/`, `/index.html` y `/data/**` (siempre el último sync), `max-age=300` para `/static/**`, y `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`.

## 3. URL pública (opcional)

*Settings › Secrets and variables › Actions › Variables › New repository variable*: `PUBLIC_APP_URL` = `https://<tu-proyecto>.vercel.app`. Sólo agrega el link al dossier en cada alerta.

## 4. Alertas (opcionales, 100 % opt-in)

Sólo `primary_cluster`, con doble protección anti-spam: deduplicación en `data/live/state/sent_alerts.json` (persistido en la caché de Actions) **y** ventana de frescura de 36 h sobre `trigger_acceptance_utc` (aunque se pierda la caché, nunca reenvía clusters viejos). Un canal se marca como enviado sólo si respondió HTTP 2xx.

**Telegram**
1. Hablá con `@BotFather` → `/newbot` → copiá el token → secret `TELEGRAM_BOT_TOKEN`.
2. Mandale un mensaje a tu bot (o agregalo a un grupo/canal) y abrí `https://api.telegram.org/bot<TOKEN>/getUpdates` en el navegador: `chat.id` → secret `TELEGRAM_CHAT_ID` (en grupos/canales es negativo, p. ej. `-100…`).

**Webhook genérico (Discord / Slack / Make / Zapier)**
- Secret `ALERT_WEBHOOK_URL` (debe ser `https://`). El JSON enviado es `{"text": …, "content": …, "alert": {…}}`: Slack usa `text`, Discord `content`, Make/Zapier el objeto estructurado `alert`.

Sin ningún canal configurado el paso registra `No alert channels configured; skipping delivery` y termina en 0. Para no enviar en una corrida manual: input `send_alerts = false`.

Probar el formato en local (no envía nada ni toca el estado):
```powershell
.venv\Scripts\python.exe -m insider_intel.live.alerts --serving-dir data/live/serving --state-file data/live/state/sent_alerts.json --dry-run --max-age-hours 500
```

## 5. Verificar el sitio estático en local

```powershell
.venv\Scripts\python.exe -m insider_intel.live.export_static --serving-dir data/live/serving --web-dir web --out-dir dist
```
```powershell
.venv\Scripts\python.exe -m http.server 3000 --directory dist
```
Abrí `http://localhost:3000`. El `dist/index.html` lleva `<meta name="insider-data-mode" content="static">`: la SPA lee `data/*.json` y aplica en el navegador los mismos filtros, orden y paginación que la API. Para desarrollo con la API sigue valiendo `uvicorn insider_intel.api.app:app --port 8000`.

## 6. Costos y límites

- GitHub Actions (repo privado): ~66 corridas/mes × ~3–5 min ≈ 200–330 min de los 2.000 gratuitos.
- Caché de Actions: `data/live/raw`, `indexes`, `submissions` y `state` (≈ 80 MB). El workflow poda archivos de filings e índices más viejos que la ventana + 31 días para que no crezca sin límite.
- Sin base de datos, sin servidor: Vercel sirve archivos estáticos.
