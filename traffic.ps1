<#
Хранилище данных о ДТП в России: команды развёртывания и эксплуатации для Windows (аналог Makefile).
Нужен только Docker Desktop. Запуск из папки проекта:  .\traffic.cmd <команда>   (или  .\traffic.ps1 <команда>)
Первый запуск:  env (если нет .env) -> init -> up -> load -> (дождаться загрузки, status) -> dashboards
Справка:  .\traffic.cmd help
Совместим с Windows PowerShell 5.1 и PowerShell 7.
#>
param(
    [Parameter(Position = 0)][string]$Command = 'help',
    [Parameter(Position = 1)][string]$Arg = ''
)
$ErrorActionPreference = 'Continue'
$utf8 = New-Object System.Text.UTF8Encoding $false
[Console]::OutputEncoding = $utf8
$OutputEncoding = $utf8
Set-Location -LiteralPath $PSScriptRoot

$PG = 'traffic_dwh_postgres'
$SCHEDULER = 'traffic_dwh_airflow_scheduler'
$WEBSERVER = 'traffic_dwh_airflow_webserver'
$SUPERSET = 'traffic_dwh_superset'
$DAG = 'traffic_dwh_etl'

function Fail([string]$Message) {
    Write-Host "ОШИБКА: $Message" -ForegroundColor Red
    exit 1
}

# Запуск внешней программы с проверкой кода возврата
function Run {
    $exe = $args[0]
    $rest = @($args | Select-Object -Skip 1)
    & $exe @rest
    if ($LASTEXITCODE -ne 0) { Fail "команда завершилась с кодом ${LASTEXITCODE}: $($args -join ' ')" }
}

function Read-Env {
    if (-not (Test-Path -LiteralPath '.env')) { Fail 'нет файла .env. Создайте его командой  .\traffic.cmd env' }
    $h = @{}
    foreach ($line in Get-Content -LiteralPath '.env' -Encoding UTF8) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$') { $h[$Matches[1]] = $Matches[2].Trim('"', "'") }
    }
    return $h
}

# SQL в хранилище через стандартный ввод psql (без проблем с кавычками в аргументах)
function Invoke-DwhSql([string]$Sql) {
    $out = $Sql | docker exec -i -e "PGPASSWORD=$($E.DWH_PASSWORD)" $PG `
        psql -h 127.0.0.1 -U $E.DWH_USER -d $E.DWH_DB -v ON_ERROR_STOP=1 -q -At
    if ($LASTEXITCODE -ne 0) { Fail 'ошибка выполнения SQL (см. сообщение выше)' }
    return $out
}

function Show-Urls {
    Write-Host "Airflow:  http://127.0.0.1:$($E.AIRFLOW_PORT)   Superset: http://127.0.0.1:$($E.SUPERSET_PORT)" -ForegroundColor Green
}

function New-RandomString([int]$Bytes) {
    $b = New-Object byte[] $Bytes
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    return [Convert]::ToBase64String($b).Replace('+', '-').Replace('/', '_')
}

function Ensure-DocsDir { New-Item -ItemType Directory -Force -Path 'docs\ml' | Out-Null }

$HELP = @'
Команды (запуск:  .\traffic.cmd <команда>):

  Развёртывание
    env          создать .env из шаблона со случайными паролями и ключами
    init         первый запуск: сборка образов, роли и служебные БД Airflow и Superset
    up           запустить PostgreSQL, Airflow и Superset
    down         остановить сервисы (данные сохраняются)
    restart      перезапустить сервисы
    status       состояние сервисов, последние запуски DAG и пакеты
    logs         журналы сервисов (Ctrl+C - выход)

  Данные
    load         первичная загрузка: 4 суточных пакета = весь набор, DAG включается
    etl          внеочередной запуск загрузки за сегодня
    dashboards   создать или пересоздать 5 досок Superset
    migrate      применить миграции схемы хранилища (sql\migrations)
    ml-report    полный анализ модели МО: рисунки и метрики в docs\ml
    psql         консоль SQL хранилища (выход: \q)

  Обслуживание
    backup             резервная копия хранилища и служебных БД в папку backups
    restore <папка>    восстановить хранилище из копии, например: restore backups\20261217_0600
    destroy            ВНИМАНИЕ: удалить контейнеры и ВСЕ данные хранилища
'@

if ($Command -in @('help', '-h', '--help', '/?')) { Write-Host $HELP; exit 0 }

if ($Command -eq 'env') {
    if (Test-Path -LiteralPath '.env') { Fail '.env уже существует. Чтобы создать новый, переименуйте старый файл' }
    $lines = foreach ($line in Get-Content -LiteralPath '.env.example' -Encoding UTF8) {
        if ($line -match '^([A-Z0-9_]+)=change_me\s*$') {
            $key = $Matches[1]
            if ($key -eq 'AIRFLOW_FERNET_KEY') { $value = New-RandomString 32 }                 # 44 символа base64url
            elseif ($key -like '*SECRET_KEY') { $value = (New-RandomString 48).TrimEnd('=') }
            else { $value = New-RandomString 18 }                                                 # 24 символа
            "$key=$value"
        }
        else { $line }
    }
    [System.IO.File]::WriteAllText((Join-Path $PSScriptRoot '.env'), (($lines -join "`n") + "`n"), $utf8)
    Write-Host 'Создан .env со случайными паролями. Не передавайте его и не добавляйте в Git.' -ForegroundColor Green
    exit 0
}

$E = Read-Env

switch ($Command) {
    'init' {
        Ensure-DocsDir
        Run docker compose build
        Run docker compose up -d dwh-postgres
        Write-Host 'Ожидание PostgreSQL…'
        $deadline = (Get-Date).AddMinutes(10)
        do {
            Start-Sleep -Seconds 2
            docker exec $PG pg_isready -h 127.0.0.1 -U $E.DWH_USER -d $E.DWH_DB *> $null
            if ((Get-Date) -gt $deadline) { Fail 'PostgreSQL не запустился за 10 минут: docker logs traffic_dwh_postgres' }
        } until ($LASTEXITCODE -eq 0)

        $roleSql = @'
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '@ROLE@') THEN
        CREATE ROLE "@ROLE@" LOGIN;
    END IF;
END $$;
ALTER ROLE "@ROLE@" PASSWORD '@PASSWORD@';
'@
        foreach ($pair in @(@($E.BI_READER_USER, $E.BI_READER_PASSWORD),
                            @($E.AIRFLOW_DB_USER, $E.AIRFLOW_DB_PASSWORD),
                            @($E.SUPERSET_DB_USER, $E.SUPERSET_DB_PASSWORD))) {
            Invoke-DwhSql ($roleSql.Replace('@ROLE@', $pair[0]).Replace('@PASSWORD@', $pair[1])) | Out-Null
        }
        foreach ($pair in @(@($E.AIRFLOW_DB, $E.AIRFLOW_DB_USER), @($E.SUPERSET_DB, $E.SUPERSET_DB_USER))) {
            $exists = Invoke-DwhSql "SELECT 1 FROM pg_database WHERE datname = '$($pair[0])';"
            if (-not $exists) {
                Invoke-DwhSql "CREATE DATABASE `"$($pair[0])`" OWNER `"$($pair[1])`";" | Out-Null
                Write-Host "создана БД $($pair[0])"
            }
        }
        # Права bi_reader: при первом создании БД роли ещё не было, поэтому DDL прав выполняется повторно.
        Invoke-DwhSql (Get-Content -LiteralPath 'sql\06_bi_reader.sql' -Raw -Encoding UTF8) | Out-Null
        Write-Host "Роли и служебные БД готовы: $($E.BI_READER_USER), $($E.AIRFLOW_DB), $($E.SUPERSET_DB)" -ForegroundColor Green
    }
    'up' {
        Ensure-DocsDir
        Run docker compose up -d
        Show-Urls
    }
    'down' { Run docker compose stop }
    'restart' { Run docker compose restart }
    'status' {
        docker compose ps --format 'table {{.Name}}\t{{.Status}}'
        docker exec $SCHEDULER airflow dags list-runs -d $DAG -o table 2>$null | Select-Object -First 12
        docker exec $PG psql -U $E.DWH_USER -d $E.DWH_DB -c 'SELECT batch_id, package_date, status, files, finished_at - started_at AS duration FROM meta.batch ORDER BY batch_id DESC LIMIT 8'
    }
    'logs' { docker compose logs -f --tail 50 }
    'load' {
        Run docker exec $SCHEDULER airflow dags unpause $DAG
        foreach ($i in 3, 2, 1, 0) {
            $d = (Get-Date).ToUniversalTime().Date.AddDays(-$i).ToString('yyyy-MM-dd')
            docker exec $SCHEDULER airflow dags trigger $DAG -e "${d}T00:00:00+00:00" | Out-Null
            if ($LASTEXITCODE -ne 0) { Fail "не удалось запустить пакет $d" }
            Write-Host "запущен пакет $d"
        }
        Write-Host "Ход загрузки: .\traffic.cmd status или Airflow http://127.0.0.1:$($E.AIRFLOW_PORT)"
    }
    'etl' { Run docker exec $SCHEDULER airflow dags trigger $DAG }
    'dashboards' { Run docker exec $SUPERSET /app/.venv/bin/python /app/build_dashboards.py }
    'migrate' { Run docker exec -w /opt/project $SCHEDULER python scripts/migrate.py }
    'ml-report' {
        Ensure-DocsDir
        Run docker exec -w /opt/project $SCHEDULER python -m ml.risk_model
    }
    'psql' { docker exec -it $PG psql -U $E.DWH_USER -d $E.DWH_DB }
    'backup' {
        $stamp = Get-Date -Format 'yyyyMMdd_HHmm'
        $dir = Join-Path 'backups' $stamp
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        foreach ($db in @($E.DWH_DB, $E.AIRFLOW_DB, $E.SUPERSET_DB)) {
            # pg_dump пишет файл внутри контейнера, затем docker cp: перенаправление > в PowerShell портит двоичные файлы
            Run docker exec $PG pg_dump -U $E.DWH_USER -d $db -Fc --no-owner -f "/tmp/$db.dump"
            Run docker cp "${PG}:/tmp/$db.dump" (Join-Path $dir "$db.dump")
            docker exec $PG rm -f "/tmp/$db.dump" | Out-Null
            $mb = [math]::Round((Get-Item -LiteralPath (Join-Path $dir "$db.dump")).Length / 1MB, 1)
            Write-Host "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ${db}: $mb МБ"
        }
        if ($E.BACKUP_S3_BUCKET) {
            $abs = (Resolve-Path -LiteralPath $dir).Path
            Run docker run --rm -v "${abs}:/backup:ro" `
                -e "AWS_ACCESS_KEY_ID=$($E.BACKUP_S3_KEY_ID)" -e "AWS_SECRET_ACCESS_KEY=$($E.BACKUP_S3_SECRET)" `
                amazon/aws-cli --endpoint-url=https://storage.yandexcloud.net `
                s3 cp /backup "s3://$($E.BACKUP_S3_BUCKET)/traffic-dwh/$stamp/" --recursive
        }
        $keep = 7
        if ($E.BACKUP_KEEP_DAYS) { $keep = [int]$E.BACKUP_KEEP_DAYS }
        Get-ChildItem -LiteralPath 'backups' -Directory |
            Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$keep) } |
            Remove-Item -Recurse -Force
        Write-Host "Копия: $dir" -ForegroundColor Green
    }
    'restore' {
        if (-not $Arg) {
            Write-Host 'Укажите папку копии, например:  .\traffic.cmd restore backups\20261217_0600'
            if (Test-Path -LiteralPath 'backups') { Get-ChildItem -LiteralPath 'backups' -Directory | Select-Object -ExpandProperty Name }
            exit 1
        }
        $file = Join-Path $Arg "$($E.DWH_DB).dump"
        if (-not (Test-Path -LiteralPath $file)) { Fail "нет файла $file" }
        $a = Read-Host "Хранилище будет заменено данными из $Arg. Введите yes"
        if ($a -ne 'yes') { Write-Host 'Отменено'; exit 1 }
        Run docker stop $SCHEDULER $WEBSERVER $SUPERSET
        Run docker cp $file "${PG}:/tmp/restore.dump"
        # Пустая база и восстановление без --clean: --clean не умеет удалять секционированные таблицы фактов
        Run docker exec $PG psql -U $E.DWH_USER -d postgres -v ON_ERROR_STOP=1 -q -c "DROP DATABASE IF EXISTS $($E.DWH_DB) WITH (FORCE)"
        Run docker exec $PG psql -U $E.DWH_USER -d postgres -v ON_ERROR_STOP=1 -q -c "CREATE DATABASE $($E.DWH_DB)"
        docker exec $PG pg_restore -U $E.DWH_USER -d $E.DWH_DB --no-owner --exit-on-error /tmp/restore.dump
        $code = $LASTEXITCODE
        docker exec $PG rm -f /tmp/restore.dump | Out-Null
        Run docker compose up -d
        if ($code -ne 0) { Write-Host "pg_restore завершился с кодом ${code}: проверьте сообщения выше" -ForegroundColor Yellow }
        else { Write-Host 'Хранилище восстановлено' -ForegroundColor Green }
    }
    'destroy' {
        $a = Read-Host 'Удалить контейнеры и все данные хранилища? Введите yes'
        if ($a -ne 'yes') { Write-Host 'Отменено'; exit 1 }
        Run docker compose down -v
    }
    default { Write-Host "Неизвестная команда: $Command`n"; Write-Host $HELP; exit 1 }
}
