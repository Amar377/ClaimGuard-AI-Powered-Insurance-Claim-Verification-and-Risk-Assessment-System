# ByteXL Nimbus deployment checklist

Nimbus workspace, service names, exposed-port workflow and secret manager vary by cohort/account. Use the platform's current deployment instructions; this repo cannot create the deployment or know your Nimbus credentials.

1. Push this project to your approved Git repository. Do not commit `.env`, API keys, uploaded claims or real personal data.
2. Provision PostgreSQL in Nimbus and create `claimguard_db`. Copy its internal connection string.
3. Deploy `backend/` as a Python 3.11 service. Build: `pip install -r requirements.txt`. Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT` (if Nimbus injects `PORT`; otherwise use its assigned port).
4. Add backend environment secrets: `DATABASE_URL`, provider keys, model names, budget, `FRONTEND_ORIGINS` set to the deployed frontend origin, upload directory and size. Never put provider keys in Vite variables.
5. Ensure upload storage is persistent or replace local disk with private object storage. Set API health check `/api/health`.
6. Deploy `frontend/` as a Node 22 build or static site. Build: `npm install && npm run build`; publish `dist`. Set `VITE_API_BASE_URL` to the public backend `/api` URL at build time.
7. Set `ENVIRONMENT=production`, `AUTH_ENABLED=true`, a strong `AUTH_TOKEN_SECRET` and PBKDF2-hashed `AUTH_USERS_JSON` accounts. Configure HTTPS, CORS, managed secrets, durable private storage, malware scanning and distributed rate limiting. Never use the development `X-Actor` header as production authentication.
8. Verify deployed frontend → API → PostgreSQL → each configured LLM provider. Test create/list/update, upload, analysis, verification, reviewer rule blocking and audit logs.
9. Run all 10 evaluation tasks against deployed services. Capture deployed frontend URL, screenshots, logs and database evidence for the report.
10. Put the exact working frontend URL in the final report. Deployment is not complete until this is verified.
