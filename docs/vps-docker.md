# VPS Docker Compose 운영 가이드

이 단계는 backend + n8n + postgres를 VPS에서 24시간 운영하기 위한 Docker Compose 기반만 준비합니다. n8n workflow 구현과 YouTube 업로드 실행은 다음 단계에서 진행합니다.

## 디렉터리 구조

VPS 프로젝트 루트 기준:

```text
.
├── docker-compose.yml
├── .env
├── .env.example
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── app/
├── docker/
│   └── initdb/
│       └── 01-create-databases.sh
├── outputs/
├── logs/
│   ├── backend/
│   └── n8n/
├── secrets/
│   ├── client_secret.json
│   └── token.json
├── postgres-data/
└── n8n-data/
```

## Secrets 구조

실제 secret 파일은 commit하지 않습니다.

필요 파일:

```text
secrets/client_secret.json
secrets/token.json
```

주의:

- `client_secret.json`은 Google Cloud Console에서 받은 OAuth client secret입니다.
- `token.json`은 YouTube OAuth 인증 후 생성되는 token입니다.
- `client_secret.json`은 read-only mount 가능합니다.
- `token.json`은 refresh token 갱신 때문에 writable mount여야 합니다.

Compose mount:

```yaml
- ./secrets/client_secret.json:/app/secrets/client_secret.json:ro
- ./secrets/token.json:/app/secrets/token.json
```

처음 시작 전 빈 token 파일이 필요하면:

```bash
mkdir -p secrets outputs logs/backend logs/n8n
[ -f secrets/token.json ] || touch secrets/token.json
```

단, 빈 token으로는 업로드가 되지 않습니다. YouTube OAuth 인증은 Step 2에서 VPS redirect URI 환경변수화 후 진행합니다.

## Volumes

| Host path | Container path | 목적 |
|---|---|---|
| `./outputs` | `/app/outputs` | 영상, 이미지, audio, ASS, QA report |
| `./logs/backend` | `/app/logs` | backend 로그용 |
| `./logs/n8n` | `/logs` | n8n 로그용 |
| `./secrets/client_secret.json` | `/app/secrets/client_secret.json` | YouTube OAuth client secret |
| `./secrets/token.json` | `/app/secrets/token.json` | YouTube OAuth token |
| `./postgres-data` | `/var/lib/postgresql/data` | PostgreSQL 영속 데이터 |
| `./n8n-data` | `/home/node/.n8n` | n8n 영속 데이터 |

## PostgreSQL DB 분리

초기 init script는 하나의 postgres container 안에 두 DB를 생성합니다.

- backend용 DB: `shorts`
- n8n용 DB: `n8n`

사용자:

- backend DB user: `shorts`
- n8n DB user: `n8n`

비밀번호:

- `POSTGRES_PASSWORD`
- `N8N_POSTGRES_PASSWORD`

주의: `docker-entrypoint-initdb.d` script는 `postgres-data`가 비어 있는 최초 초기화 시에만 실행됩니다. DB를 다시 초기화하려면 `postgres-data`를 백업 후 삭제해야 합니다.

## 실행 명령

```bash
cp .env.example .env
# .env 값을 VPS 환경에 맞게 수정

mkdir -p outputs logs/backend logs/n8n secrets postgres-data n8n-data
[ -f secrets/token.json ] || touch secrets/token.json
# secrets/client_secret.json은 Step 2에서 배치

docker compose build
docker compose up -d
docker compose ps
docker compose logs -f backend
curl http://localhost:8000/health
```

## 검증 명령

Backend health:

```bash
curl http://localhost:8000/health
```

Backend container 내부 FFmpeg 확인:

```bash
docker compose exec backend ffmpeg -version
```

Backend container 내부 libass 확인:

```bash
docker compose exec backend ffmpeg -filters | grep subtitles
```

한글 폰트 확인:

```bash
docker compose exec backend fc-list | grep -Ei "Noto|Nanum|CJK|Korean"
```

n8n 접속:

```text
http://<VPS-IP>:5678
```

Postgres health:

```bash
docker compose ps postgres
docker compose exec postgres pg_isready -U shorts -d shorts
docker compose exec postgres pg_isready -U n8n -d n8n
```

PostgreSQL은 기본적으로 host port에 공개하지 않습니다. backend와 n8n은 Compose 내부 네트워크에서 `postgres:5432`로 접속합니다. VPS에서 직접 DB 접속이 필요할 때만 임시로 `5432:5432` 포트를 추가하세요.

## 이번 단계 완료 기준

- `docker compose build` 성공
- `docker compose up -d` 성공
- backend `/health` 응답 성공
- n8n web UI 접속 가능
- postgres healthcheck 통과
- backend container 안에서 `ffmpeg -version` 확인 가능
- backend container 안에서 `fc-list`로 한글 폰트 확인 가능
- `outputs`, `logs`, `secrets` volume path가 정상 mount됨

## 다음 단계에서 할 일

Step 2에서 진행 예정:

- YouTube OAuth redirect URI 환경변수화
- `YOUTUBE_CLIENT_SECRET_PATH`, `YOUTUBE_TOKEN_PATH` 실제 적용
- `final.mp4` / `final_with_bgm.mp4` fallback 정리
- duplicate upload 방지 강화
- VPS domain/reverse proxy 기준 OAuth 인증 검증
