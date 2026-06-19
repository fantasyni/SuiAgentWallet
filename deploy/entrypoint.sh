#!/bin/bash
# =============================================================================
# SuiAgent Entrypoint — SQLite-only container (no external DB / Redis / Milvus)
# =============================================================================

set -e

export SUIAGENT_WORKERS=${SUIAGENT_WORKERS:-1}
export SUIAGENT_HOST=${SUIAGENT_HOST:-0.0.0.0}
export SUIAGENT_PORT=${SUIAGENT_PORT:-8000}
export SUIAGENT_LOG_LEVEL=${SUIAGENT_LOG_LEVEL:-INFO}

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

log_info()    { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[SUCCESS]${NC} $1"; }
log_warning() { echo -e "${YELLOW}[WARNING]${NC} $1"; }
log_error()   { echo -e "${RED}[ERROR]${NC} $1"; }

init_directories() {
    log_info "Initializing directories..."
    mkdir -p /app/data /app/logs /app/uploads /app/cache /app/tmp
    mkdir -p /app/data/working/uploads /app/data/working/tmp /app/data/secrets 2>/dev/null || true
    log_success "Directories initialized"
}

run_migrations() {
    log_info "Running database migrations..."
    if [ "${SUIAGENT_RUN_MIGRATIONS:-true}" = "false" ]; then
        log_warning "Database migrations disabled by SUIAGENT_RUN_MIGRATIONS=false"
        return 0
    fi
    if [ -f "/app/alembic.ini" ]; then
        cd /app
        if python -m suiagent.scripts.run_migrations; then
            log_success "Database migrations completed"
        elif [ "${SUIAGENT_MIGRATIONS_REQUIRED:-true}" = "false" ]; then
            log_warning "Database migrations failed (non-fatal)"
        else
            log_error "Database migrations failed"
            return 1
        fi
    else
        log_warning "alembic.ini not found, skipping migrations"
    fi
}

health_check() {
    local max_attempts=60 attempt=1
    log_info "Performing health check..."
    while [ $attempt -le $max_attempts ]; do
        if curl -sf "http://localhost:${SUIAGENT_PORT}/health" > /dev/null 2>&1; then
            log_success "Health check passed"
            return 0
        fi
        sleep 1
        attempt=$((attempt + 1))
    done
    log_error "Health check failed after $max_attempts attempts"
    return 1
}

start_server() {
    log_info "Starting SuiAgent (gunicorn + uvicorn workers)..."
    log_info "Workers: $SUIAGENT_WORKERS | Host: $SUIAGENT_HOST | Port: $SUIAGENT_PORT"
    exec gunicorn suiagent.main:app \
        --bind "${SUIAGENT_HOST}:${SUIAGENT_PORT}" \
        --workers "$SUIAGENT_WORKERS" \
        --worker-class uvicorn.workers.UvicornWorker \
        --timeout 300 \
        --graceful-timeout 30 \
        --keep-alive 5 \
        --max-requests 10000 \
        --max-requests-jitter 1000 \
        --access-logfile - \
        --error-logfile - \
        --capture-output \
        --enable-stdio-inheritance
}

start_server_dev() {
    log_info "Starting SuiAgent (uvicorn --reload)..."
    exec uvicorn suiagent.main:app \
        --host "$SUIAGENT_HOST" \
        --port "$SUIAGENT_PORT" \
        --reload \
        --reload-dir /app/suiagent \
        --log-level debug
}

start_supervisor() {
    log_info "Starting SuiAgent with Supervisor..."
    exec supervisord -c /etc/supervisor/conf.d/suiagent.conf
}

main() {
    local command="${1:-server}"
    echo "=============================================="
    echo "  SuiAgent"
    echo "  Command: $command"
    echo "=============================================="

    init_directories

    case "$command" in
        server)
            run_migrations
            start_server
            ;;
        server-dev|dev)
            run_migrations
            start_server_dev
            ;;
        supervisor)
            run_migrations
            start_supervisor
            ;;
        migrate)
            run_migrations
            ;;
        shell)
            exec /bin/bash
            ;;
        worker)
            log_info "Starting background worker..."
            exec python -m suiagent.cli.main worker
            ;;
        scheduler)
            log_info "Starting scheduler..."
            exec python -m suiagent.cli.main scheduler
            ;;
        health)
            health_check
            ;;
        *)
            log_info "Executing custom command: $*"
            exec "$@"
            ;;
    esac
}

main "$@"
