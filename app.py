"""Ponto de entrada e configuração principal do DragonServiceManeger."""
import os
import shutil
import sqlite3
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from dotenv import load_dotenv
from flask import Flask, render_template, redirect, url_for, abort, request
from flask_login import current_user, logout_user
from sqlalchemy import and_, event, inspect, or_, text

from extensions import db, login_manager, csrf
from models import User, Sale, OperationalNotification
from services.authorization import has_permission
from migrations.multi_branch import backup_multi_branch_database, apply_multi_branch_foundation
from migrations.finance_attribution import apply_finance_attribution_migration
from migrations.role_permissions import apply_role_permissions
from migrations.service_catalog import backup_service_catalog_database, apply_service_catalog_migration
from migrations.sales_workflow import apply_sales_workflow_migration
from migrations.data_integrity import apply_data_integrity_migration, enable_sqlite_foreign_keys
from migrations.monthly_goals import apply_monthly_goals_migration
from migrations.monthly_goal_overrides import apply_monthly_goal_overrides_migration
from migrations.goal_dashboard_permissions import apply_goal_dashboard_permissions_migration
from migrations.recalculate_monthly_goal_service_totals import apply_monthly_goal_service_totals_migration
from routes.auth import bp as auth_bp
from routes.profile import bp as profile_bp
from routes.dashboard import bp as dashboard_bp
from routes.customers import bp as customers_bp
from routes.sales import bp as sales_bp
from routes.finance import bp as finance_bp
from routes.admin import bp as admin_bp

BASE_DIR = Path(__file__).resolve().parent


def resolve_data_dir():
    """Resolve a pasta de dados para um local FORA da pasta do código.

    Por padrão, cria uma pasta irmã do projeto: ../DragonServiceManeger-Dados.
    DATA_DIR no .env pode apontar para outro caminho absoluto ou relativo ao projeto.
    """
    configured_path = os.getenv("DATA_DIR", "../DragonServiceManeger-Dados").strip()
    if not configured_path:
        raise RuntimeError("DATA_DIR está vazia. Configure a pasta externa de dados no .env.")

    data_dir = Path(configured_path).expanduser()
    if not data_dir.is_absolute():
        data_dir = (BASE_DIR / data_dir).resolve()
    else:
        data_dir = data_dir.resolve()

    # Impede que alguém configure, sem perceber, o banco dentro do repositório.
    if data_dir == BASE_DIR or BASE_DIR in data_dir.parents:
        raise RuntimeError(
            "DATA_DIR precisa ficar fora da pasta do projeto/Git. "
            "Use, por exemplo, ../DragonServiceManeger-Dados."
        )
    return data_dir


def copy_missing_files(source_dir, destination_dir):
    """Copia arquivos de uma pasta antiga, sem sobrescrever dados externos."""
    source_dir = Path(source_dir)
    destination_dir = Path(destination_dir)
    if not source_dir.exists():
        return 0

    copied = 0
    for source_file in source_dir.rglob("*"):
        if not source_file.is_file():
            continue
        relative_path = source_file.relative_to(source_dir)
        destination_file = destination_dir / relative_path
        if destination_file.exists():
            continue
        destination_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_file, destination_file)
        copied += 1
    return copied


def migrate_legacy_data(data_dir):
    """Move a instalação antiga para a pasta externa na primeira inicialização.

    O banco é copiado com a API de backup do SQLite, que lida melhor com arquivos
    em uso/WAL do que copiar apenas o arquivo .db. O banco antigo não é apagado.
    """
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    external_database = data_dir / "autoservice.db"
    legacy_database = BASE_DIR / "instance" / "autoservice.db"

    if not external_database.exists() and legacy_database.exists():
        # Usa um nome temporário exclusivo por processo para evitar colisão caso
        # duas janelas tentem iniciar o sistema ao mesmo tempo.
        temporary_database = data_dir / f"autoservice.migration-{os.getpid()}.tmp"
        try:
            # ATENÇÃO: `with sqlite3.connect(...)` faz commit/rollback, mas não
            # fecha automaticamente a conexão. No Windows, isso mantém o arquivo
            # bloqueado e impede Path.replace(). Por isso fechamos explicitamente
            # as duas conexões ANTES de renomear o arquivo temporário.
            source_connection = sqlite3.connect(str(legacy_database))
            try:
                destination_connection = sqlite3.connect(str(temporary_database))
                try:
                    source_connection.backup(destination_connection)
                    destination_connection.commit()
                finally:
                    destination_connection.close()
            finally:
                source_connection.close()

            # Só substitui/move o arquivo depois que SQLite liberou os handles.
            temporary_database.replace(external_database)
            print(f"Banco antigo copiado com segurança para: {external_database}")
        except Exception:
            # Não apaga o banco antigo. Tenta remover somente o temporário criado
            # por esta execução; se o Windows ainda o mantiver bloqueado, informa.
            if temporary_database.exists():
                try:
                    temporary_database.unlink()
                except OSError as cleanup_error:
                    print(
                        "Aviso: não foi possível remover o arquivo temporário "
                        f"{temporary_database}: {cleanup_error}"
                    )
            raise

    # Preserva também fotos de perfil e documentos que ainda estejam no projeto antigo.
    copied_photos = copy_missing_files(
        BASE_DIR / "static" / "uploads" / "profiles",
        data_dir / "uploads" / "profiles",
    )
    copied_documents = copy_missing_files(
        BASE_DIR / "instance" / "documents",
        data_dir / "documents",
    )
    if copied_photos or copied_documents:
        print(f"Arquivos antigos migrados: {copied_photos} foto(s), {copied_documents} documento(s).")


def migrate_legacy_database():
    """Adiciona colunas novas ao banco das etapas anteriores sem apagar dados."""
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    if "user" in tables:
        columns = {c["name"] for c in inspector.get_columns("user")}
        with db.engine.begin() as connection:
            if "role" not in columns:
                connection.execute(text("ALTER TABLE user ADD COLUMN role VARCHAR(20) NOT NULL DEFAULT 'vendedor'"))
                connection.execute(text("UPDATE user SET role='admin' WHERE id=(SELECT MIN(id) FROM user)"))
            if "active" not in columns:
                connection.execute(text("ALTER TABLE user ADD COLUMN active BOOLEAN NOT NULL DEFAULT 1"))
            if "can_manage_reopens" not in columns:
                connection.execute(text("ALTER TABLE user ADD COLUMN can_manage_reopens BOOLEAN NOT NULL DEFAULT 0"))
            if "must_change_password" not in columns:
                connection.execute(text("ALTER TABLE user ADD COLUMN must_change_password BOOLEAN NOT NULL DEFAULT 0"))
            if "profile_photo" not in columns:
                connection.execute(text("ALTER TABLE user ADD COLUMN profile_photo VARCHAR(255)"))
            if "full_name" not in columns:
                connection.execute(text("ALTER TABLE user ADD COLUMN full_name VARCHAR(160)"))
            # Contas do antigo setor operacional são desativadas sem apagar usuários,
            # vínculos com pedidos ou registros históricos.
            connection.execute(text("UPDATE user SET active=0 WHERE role='operador'"))
            if "phone" not in columns:
                connection.execute(text("ALTER TABLE user ADD COLUMN phone VARCHAR(30)"))
            if "email" not in columns:
                connection.execute(text("ALTER TABLE user ADD COLUMN email VARCHAR(160)"))
            if "cpf" not in columns:
                connection.execute(text("ALTER TABLE user ADD COLUMN cpf VARCHAR(20)"))
            connection.execute(text("UPDATE user SET full_name=username WHERE full_name IS NULL OR full_name=''"))
            # Converte a antiga permissão de gerência para o novo cargo, uma única vez.
            connection.execute(text("UPDATE user SET role='gerencia', can_manage_reopens=0 WHERE can_manage_reopens=1 AND role='vendedor'"))

    if "sale" in tables:
        sale_columns = {c["name"] for c in inspector.get_columns("sale")}
        with db.engine.begin() as connection:
            # Pedidos antigos já representavam vendas confirmadas; preservamos seu histórico.
            if "status" not in sale_columns:
                connection.execute(text("ALTER TABLE sale ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'sold'"))
            if "sold_at" not in sale_columns:
                connection.execute(text("ALTER TABLE sale ADD COLUMN sold_at DATETIME"))
            if "cancelled_at" not in sale_columns:
                connection.execute(text("ALTER TABLE sale ADD COLUMN cancelled_at DATETIME"))
            if "cancel_reason" not in sale_columns:
                connection.execute(text("ALTER TABLE sale ADD COLUMN cancel_reason TEXT"))
            if "payment_confirmed" not in sale_columns:
                connection.execute(text("ALTER TABLE sale ADD COLUMN payment_confirmed BOOLEAN NOT NULL DEFAULT 0"))
                # Backfill executado somente na criação da coluna. Em reinicializações
                # futuras, não reativa a confirmação de pedidos que foram reabertos.
                connection.execute(text("UPDATE sale SET payment_confirmed=1 WHERE payment_status='paid'"))

    if "sale_reopen_request" in tables:
        reopen_columns = {c["name"] for c in inspector.get_columns("sale_reopen_request")}
        missing_reopen_columns = []
        if "was_delivered" not in reopen_columns:
            missing_reopen_columns.append(("was_delivered", "BOOLEAN NOT NULL DEFAULT 0"))
        payment_history_column_added = "was_payment_confirmed" not in reopen_columns
        if payment_history_column_added:
            missing_reopen_columns.append(("was_payment_confirmed", "BOOLEAN NOT NULL DEFAULT 0"))
        if missing_reopen_columns:
            with db.engine.begin() as connection:
                for column_name, definition in missing_reopen_columns:
                    connection.execute(text(
                        f"ALTER TABLE sale_reopen_request ADD COLUMN {column_name} {definition}"
                    ))
                if payment_history_column_added:
                    connection.execute(text("""
                        UPDATE sale_reopen_request
                        SET was_payment_confirmed=1
                        WHERE status='approved'
                          AND sale_id IN (SELECT id FROM sale WHERE payment_status='paid')
                    """))
                # Autorizações aprovadas na versão anterior reabriam a venda sem
                # retornar o pedido para rascunho. Autorizações antigas que não
                # cumpriam pagamento + entrega são encerradas sem apagar o histórico.
                connection.execute(text("""
                    UPDATE sale_reopen_request
                    SET status='rejected',
                        decision_note=COALESCE(
                            decision_note,
                            'Autorização anterior encerrada: o pedido não atendia às novas regras de pagamento e entrega.'
                        ),
                        reviewed_at=COALESCE(reviewed_at, CURRENT_TIMESTAMP)
                    WHERE status='approved' AND applied_at IS NULL
                      AND (
                        was_delivered=0 OR was_payment_confirmed=0
                        OR sale_id IN (SELECT id FROM sale WHERE commission_paid=1)
                      )
                """))
                if "sale_commission_history" in tables:
                    connection.execute(text("""
                        INSERT INTO sale_commission_history
                            (sale_id, created_by_id, reason, commission_rate,
                             previous_total, new_total, previous_amount, new_amount, created_at)
                        SELECT s.id, r.reviewed_by_id,
                               'Migração: comissão aguardando nova confirmação após reabertura.',
                               s.commission_rate, s.total, s.total,
                               s.commission_amount, 0, CURRENT_TIMESTAMP
                        FROM sale AS s
                        JOIN sale_reopen_request AS r ON r.sale_id=s.id
                        WHERE r.status='approved' AND r.applied_at IS NULL
                          AND s.status='sold' AND s.delivered=1
                          AND s.payment_confirmed=1 AND s.commission_paid=0
                          AND s.commission_amount > 0
                    """))
                connection.execute(text("""
                    UPDATE sale
                    SET status='open', delivered=0, payment_confirmed=0,
                        commission_amount=0
                    WHERE status='sold' AND delivered=1
                      AND payment_confirmed=1 AND commission_paid=0
                      AND id IN (
                        SELECT sale_id FROM sale_reopen_request
                        WHERE status='approved' AND applied_at IS NULL
                      )
                """))

    # CPF é opcional; quando informado, deve ser único. O índice parcial ignora nulos/vazios.
    if "user" in tables:
        with db.engine.begin() as connection:
            connection.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_cpf_nonempty "
                "ON user(cpf) WHERE cpf IS NOT NULL AND cpf <> ''"
            ))



def migrate_sale_responsible_schema():
    """Cria o responsável atual do pedido sem alterar vendedor ou comissões históricas."""
    inspector = inspect(db.engine)
    if "sale" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("sale")}
    if "responsible_id" in columns:
        return

    if db.engine.dialect.name == "sqlite" and db.engine.url.database not in (None, "", ":memory:"):
        database_path = Path(db.engine.url.database)
        backup_dir = database_path.parent / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
        backup_path = backup_dir / f"pre-sale-responsible-{stamp}.db"
        source = sqlite3.connect(str(database_path))
        destination = sqlite3.connect(str(backup_path))
        try:
            source.backup(destination)
            destination.commit()
        finally:
            destination.close()
            source.close()
        print(f"Backup anterior à separação de responsável criado em: {backup_path}")

    with db.engine.begin() as connection:
        connection.execute(text("ALTER TABLE sale ADD COLUMN responsible_id INTEGER"))
        connection.execute(text("UPDATE sale SET responsible_id=seller_id WHERE responsible_id IS NULL"))
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_sale_responsible_id ON sale(responsible_id)"
        ))


def migrate_operational_schema():
    """Adiciona vínculo ao catálogo preservando uma cópia do banco antes da alteração."""
    inspector = inspect(db.engine)
    if "extra_service_request" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("extra_service_request")}
    if "service_id" in columns:
        return

    database_path = Path(db.engine.url.database)
    backup_dir = database_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = backup_dir / f"pre-operational-catalog-{stamp}.db"
    source = sqlite3.connect(str(database_path))
    destination = sqlite3.connect(str(backup_path))
    try:
        source.backup(destination)
        destination.commit()
    finally:
        destination.close()
        source.close()

    with db.engine.begin() as connection:
        connection.execute(text(
            "ALTER TABLE extra_service_request ADD COLUMN service_id INTEGER"
        ))
    print(f"Backup anterior à migração operacional criado em: {backup_path}")



def migrate_courtesy_schema():
    """Adiciona campos de cortesia sem alterar linhas ou valores históricos."""
    inspector = inspect(db.engine)
    if "sale_item" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("sale_item")}
    missing = []
    if "is_courtesy" not in columns:
        missing.append(("is_courtesy", "BOOLEAN NOT NULL DEFAULT 0"))
    if "courtesy_reason" not in columns:
        missing.append(("courtesy_reason", "TEXT"))
    if not missing:
        return
    database_path = Path(db.engine.url.database)
    backup_dir = database_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = backup_dir / f"pre-courtesy-schema-{stamp}.db"
    source = sqlite3.connect(str(database_path))
    destination = sqlite3.connect(str(backup_path))
    try:
        source.backup(destination)
        destination.commit()
    finally:
        destination.close()
        source.close()
    with db.engine.begin() as connection:
        for column_name, definition in missing:
            connection.execute(text(f"ALTER TABLE sale_item ADD COLUMN {column_name} {definition}"))
    print(f"Backup anterior à migração de cortesias criado em: {backup_path}")


def migrate_payment_cycle_schema():
    """Separa os lançamentos de cada reabertura sem apagar o histórico financeiro."""
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    if "sale" not in tables:
        return

    sale_columns = {column["name"] for column in inspector.get_columns("sale")}
    payment_columns = (
        {column["name"] for column in inspector.get_columns("sale_payment")}
        if "sale_payment" in tables else set()
    )
    refund_columns = (
        {column["name"] for column in inspector.get_columns("sale_refund")}
        if "sale_refund" in tables else set()
    )
    sale_cycle_added = "payment_cycle" not in sale_columns
    with db.engine.begin() as connection:
        if sale_cycle_added:
            connection.execute(text(
                "ALTER TABLE sale ADD COLUMN payment_cycle INTEGER NOT NULL DEFAULT 1"
            ))
            if "sale_reopen_request" in tables:
                connection.execute(text("""
                    UPDATE sale
                    SET payment_cycle = 1 + (
                        SELECT COUNT(*) FROM sale_reopen_request
                        WHERE sale_reopen_request.sale_id=sale.id
                          AND sale_reopen_request.status='approved'
                    )
                    WHERE id IN (
                        SELECT sale_id FROM sale_reopen_request
                        WHERE status='approved'
                    )
                """))
        if "sale_payment" in tables and "payment_cycle" not in payment_columns:
            connection.execute(text(
                "ALTER TABLE sale_payment ADD COLUMN payment_cycle INTEGER NOT NULL DEFAULT 1"
            ))
        if "sale_refund" in tables and "payment_cycle" not in refund_columns:
            connection.execute(text(
                "ALTER TABLE sale_refund ADD COLUMN payment_cycle INTEGER NOT NULL DEFAULT 1"
            ))


def migrate_financial_ledger():
    """Cria lançamentos iniciais e converte categorias antigas sem duplicar dados."""
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    if "sale" not in tables:
        return

    # Snapshot automático do SQLite antes da primeira migração financeira.
    # A cópia usa a API de backup do próprio SQLite para incluir dados em WAL.
    migration_marker = "migration_v1_4_financial_complete"
    migration_done = False
    if "app_setting" in tables:
        with db.engine.connect() as connection:
            migration_done = connection.execute(
                text("SELECT 1 FROM app_setting WHERE key=:key LIMIT 1"),
                {"key": migration_marker},
            ).first() is not None

    if not migration_done:
        database_path = Path(db.engine.url.database)
        backup_dir = Path(db.engine.url.database).parent / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
        backup_path = backup_dir / f"pre-v1.4-financial-{stamp}.db"
        source_connection = sqlite3.connect(str(database_path))
        destination_connection = sqlite3.connect(str(backup_path))
        try:
            source_connection.backup(destination_connection)
            destination_connection.commit()
        except Exception:
            destination_connection.close()
            source_connection.close()
            if backup_path.exists():
                backup_path.unlink()
            raise
        else:
            destination_connection.close()
            source_connection.close()
        print(f"Backup anterior à migração financeira criado em: {backup_path}")

    sale_columns = {column["name"] for column in inspector.get_columns("sale")}
    with db.engine.begin() as connection:
        if "customer_type" in sale_columns:
            connection.execute(text(
                "UPDATE sale SET customer_type='ETR' WHERE lower(customer_type)='street'"
            ))
            connection.execute(text(
                "UPDATE sale SET customer_type='ETN' WHERE lower(customer_type)='dealership'"
            ))

        # Copia as taxas antigas apenas quando a configuração nova ainda não existe.
        if "app_setting" in tables:
            settings = connection.execute(text(
                "SELECT key, value FROM app_setting WHERE key IN "
                "('commission_street', 'commission_dealership', 'commission_etr', 'commission_etn')"
            )).mappings().all()
            values = {row["key"]: row["value"] for row in settings}
            if "commission_etr" not in values and "commission_street" in values:
                connection.execute(text(
                    "INSERT INTO app_setting (key, value) VALUES ('commission_etr', :value)"
                ), {"value": values["commission_street"]})
            if "commission_etn" not in values and "commission_dealership" in values:
                connection.execute(text(
                    "INSERT INTO app_setting (key, value) VALUES ('commission_etn', :value)"
                ), {"value": values["commission_dealership"]})
            connection.execute(text(
                "DELETE FROM app_setting WHERE key IN ('commission_street', 'commission_dealership')"
            ))

        # Registra um único lançamento para cada pedido antigo marcado como pago.
        if "sale_payment" in tables:
            connection.execute(text("""
                INSERT INTO sale_payment
                    (sale_id, amount, method, credit_installments, paid_at, notes, created_by_id, created_at)
                SELECT s.id, s.total, s.payment_method, s.credit_installments,
                       COALESCE(s.paid_at, s.sold_at, datetime(s.purchase_date)),
                       'Migração do registro de pagamento anterior à versão 1.4.',
                       NULL,
                       COALESCE(s.paid_at, s.sold_at, datetime(s.purchase_date))
                FROM sale AS s
                WHERE s.payment_status='paid'
                  AND s.total > 0
                  AND NOT EXISTS (
                      SELECT 1 FROM sale_payment AS p WHERE p.sale_id=s.id
                  )
            """))

            # Recalcula a comissão uma única vez durante a migração inicial.
            # Não repetir nas próximas inicializações: estornos posteriores podem
            # tornar o saldo pendente sem desfazer uma comissão já adquirida.
            if not migration_done:
                connection.execute(text("""
                    UPDATE sale
                    SET commission_amount = CASE
                        WHEN payment_status='paid'
                        THEN ROUND(total * commission_rate / 100.0, 2)
                        ELSE 0
                    END
                    WHERE commission_paid=0
                       OR payment_status='paid'
                """))

        if "app_setting" in tables and not migration_done:
            connection.execute(text(
                "INSERT INTO app_setting (key, value) VALUES (:key, :value)"
            ), {
                "key": migration_marker,
                "value": datetime.utcnow().isoformat(timespec="seconds"),
            })




def migrate_commission_schema():
    """Adiciona campos de competência e resolução sem apagar dados existentes."""
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    sale_columns = {column["name"] for column in inspector.get_columns("sale")} if "sale" in tables else set()
    notification_columns = (
        {column["name"] for column in inspector.get_columns("operational_notification")}
        if "operational_notification" in tables else set()
    )
    needs_migration = (
        ("sale" in tables and (
            "commission_earned_at" not in sale_columns
            or "commission_user_id" not in sale_columns
            or "commission_finalized_at" not in sale_columns
        ))
        or ("operational_notification" in tables and "resolved_at" not in notification_columns)
    )
    if needs_migration and db.engine.dialect.name == "sqlite":
        database_path = Path(db.engine.url.database)
        backup_dir = database_path.parent / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
        backup_path = backup_dir / f"pre-commission-schema-{stamp}.db"
        source = sqlite3.connect(str(database_path))
        destination = sqlite3.connect(str(backup_path))
        try:
            source.backup(destination)
            destination.commit()
        finally:
            destination.close()
            source.close()
        print(f"Backup anterior à migração de comissões criado em: {backup_path}")

    with db.engine.begin() as connection:
        if "sale" in tables:
            sale_columns = {column["name"] for column in inspector.get_columns("sale")}
            if "commission_earned_at" not in sale_columns:
                connection.execute(text("ALTER TABLE sale ADD COLUMN commission_earned_at DATETIME"))
                connection.execute(text("""
                    UPDATE sale
                    SET commission_earned_at = COALESCE(paid_at, sold_at, created_at)
                    WHERE commission_amount > 0 AND commission_earned_at IS NULL
                """))
            if "commission_user_id" not in sale_columns:
                connection.execute(text(
                    "ALTER TABLE sale ADD COLUMN commission_user_id INTEGER REFERENCES user(id) ON DELETE SET NULL"
                ))
            if "commission_finalized_at" not in sale_columns:
                connection.execute(text(
                    "ALTER TABLE sale ADD COLUMN commission_finalized_at DATETIME"
                ))
            # Preserva integralmente as comissões já registradas antes desta regra.
            # A atribuição histórica continua vinculada ao vendedor que o sistema
            # registrava como titular da comissão; novos pedidos usam o responsável.
            connection.execute(text("""
                UPDATE sale
                SET commission_user_id = seller_id,
                    commission_finalized_at = COALESCE(
                        commission_earned_at, paid_confirmed_at, paid_at, sold_at, created_at
                    )
                WHERE (commission_amount > 0 OR commission_paid = 1)
                  AND commission_user_id IS NULL
            """))
            # Pedidos antigos já concluídos sem comissão também ficam congelados:
            # uma transferência posterior não pode criar direito retroativo.
            connection.execute(text("""
                UPDATE sale
                SET commission_finalized_at = COALESCE(
                    paid_confirmed_at, paid_at, sold_at, created_at
                )
                WHERE status='sold' AND delivered=1 AND payment_confirmed=1
                  AND commission_finalized_at IS NULL
            """))
        if "operational_notification" in tables:
            notification_columns = {column["name"] for column in inspector.get_columns("operational_notification")}
            if "resolved_at" not in notification_columns:
                connection.execute(text("ALTER TABLE operational_notification ADD COLUMN resolved_at DATETIME"))




def ensure_pending_etr_commission_notifications():
    """Garante lembretes para comissões ETR pendentes já existentes no banco."""
    recipients = User.query.filter(
        User.active.is_(True),
        or_(User.role.in_(("admin", "gerencia")), User.can_manage_reopens.is_(True)),
    ).all()
    if not recipients:
        return
    pending_sales = Sale.query.filter(
        Sale.customer_type == "ETR",
        Sale.commission_paid.is_(False),
        Sale.commission_amount > 0,
        Sale.payment_confirmed.is_(True),
    ).all()
    for sale in pending_sales:
        existing = OperationalNotification.query.filter_by(
            sale_id=sale.id,
            kind="etr_commission_pending",
            resolved_at=None,
        ).first()
        if existing:
            continue
        for recipient in recipients:
            db.session.add(OperationalNotification(
                recipient_id=recipient.id,
                sale_id=sale.id,
                title="ETR aguardando comissão",
                message=f"A comissão do serviço ETR no pedido #{sale.id} está pendente de pagamento.",
                kind="etr_commission_pending",
            ))
    db.session.commit()



def create_app():
    load_dotenv(BASE_DIR / ".env")
    app = Flask(__name__)

    # A chave secreta precisa estar configurada. Não existe mais uma chave padrão
    # conhecida, pois isso deixaria as sessões vulneráveis se o .env fosse esquecido.
    secret_key = os.getenv("SECRET_KEY", "").strip()
    if (
        not secret_key
        or secret_key == "COLOQUE_AQUI_UMA_CHAVE_LONGA_E_ALEATORIA"
        or len(secret_key) < 32
    ):
        raise RuntimeError(
            "SECRET_KEY não configurada. Copie .env.example para .env e gere uma chave "
            "com o comando: python -c 'import secrets; print(secrets.token_hex(32))'"
        )

    data_dir = resolve_data_dir()
    database_path = data_dir / "autoservice.db"
    profile_upload_dir = data_dir / "uploads" / "profiles"
    documents_dir = data_dir / "documents"
    backups_dir = data_dir / "backups"

    # Na primeira inicialização, migra banco/fotos/documentos da estrutura antiga.
    migrate_legacy_data(data_dir)

    # Pastas privadas fora do diretório sincronizado pelo GitHub.
    for folder in (data_dir, profile_upload_dir, documents_dir, backups_dir):
        folder.mkdir(parents=True, exist_ok=True)

    app.config.update(
        SECRET_KEY=secret_key,
        DATA_DIR=str(data_dir),
        DATABASE_PATH=str(database_path),
        PROFILE_UPLOAD_DIR=str(profile_upload_dir),
        DOCUMENTS_DIR=str(documents_dir),
        BACKUPS_DIR=str(backups_dir),
        SQLALCHEMY_DATABASE_URI="sqlite:///" + database_path.resolve().as_posix(),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("FLASK_ENV", "development").lower() == "production",
        MAX_CONTENT_LENGTH=3 * 1024 * 1024,
    )

    db.init_app(app)
    with app.app_context():
        if db.engine.dialect.name == "sqlite":
            event.listen(db.engine, "connect", enable_sqlite_foreign_keys)
            with db.engine.connect() as connection:
                if connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() != 1:
                    raise RuntimeError("Não foi possível ativar as chaves estrangeiras do SQLite.")
    login_manager.init_app(app)
    csrf.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Faça login para acessar o sistema."
    login_manager.login_message_category = "warning"

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    app.register_blueprint(auth_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(customers_bp)
    app.register_blueprint(sales_bp)
    app.register_blueprint(finance_bp)
    app.register_blueprint(admin_bp)

    print(f"Pasta externa de dados: {data_dir}")
    print(f"Banco de dados: {database_path}")
    print(f"Fotos de perfil: {profile_upload_dir}")
    print(f"Backups: {backups_dir}")

    @app.before_request
    def force_first_password_change():
        """Usuário criado/resetado com senha temporária só acessa troca de senha."""
        if current_user.is_authenticated and not current_user.is_active:
            logout_user()
            return redirect(url_for("auth.login"))
        if current_user.is_authenticated and current_user.must_change_password:
            allowed = {"profile.change_password", "profile.profile_photo", "auth.logout", "static"}
            if request.endpoint not in allowed:
                return redirect(url_for("profile.change_password"))

    @app.context_processor
    def inject_globals():
        unread_reopen_notification_count = 0
        unresolved_etr_commission_notification_count = 0
        if current_user.is_authenticated:
            unread_reopen_notification_count = OperationalNotification.query.filter(
                OperationalNotification.recipient_id == current_user.id,
                or_(
                    and_(OperationalNotification.kind.in_((
                        "reopen_approved", "reopen_requested", "responsibility_transferred",
                        "branch_transfer_requested", "branch_transfer_approved", "branch_transfer_rejected"
                    )), OperationalNotification.read_at.is_(None)),
                    and_(OperationalNotification.kind.in_(("responsibility_requested", "branch_transfer_requested")), OperationalNotification.resolved_at.is_(None)),
                ),
            ).count()
            unresolved_etr_commission_notification_count = OperationalNotification.query.filter(
                OperationalNotification.recipient_id == current_user.id,
                OperationalNotification.kind == "etr_commission_pending",
                OperationalNotification.resolved_at.is_(None),
            ).count()
            latest_notification_id = OperationalNotification.query.filter_by(
                recipient_id=current_user.id
            ).with_entities(OperationalNotification.id).order_by(
                OperationalNotification.id.desc()
            ).limit(1).scalar() or 0
        else:
            latest_notification_id = 0
        return {
            "current_year": __import__("datetime").date.today().year,
            "unread_reopen_notification_count": unread_reopen_notification_count,
            "unresolved_etr_commission_notification_count": unresolved_etr_commission_notification_count,
            "latest_notification_id": latest_notification_id,
            "has_permission": has_permission,
        }

    @app.template_filter("brl")
    def brl_filter(value):
        number = float(value or 0)
        return "R$ {:,.2f}".format(number).replace(",", "X").replace(".", ",").replace("X", ".")

    @app.template_filter("date_br")
    def date_br(value):
        return value.strftime("%d/%m/%Y") if value else "—"

    @app.template_filter("month_br")
    def month_br(value):
        if not value:
            return "—"
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        value = value.astimezone(ZoneInfo("America/Sao_Paulo"))
        months = (
            "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
            "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
        )
        return f"{months[value.month - 1]}/{value.year}"

    @app.template_filter("datetime_br")
    def datetime_br(value):
        if not value:
            return "—"
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M")

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("403.html"), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("404.html"), 404

    @app.errorhandler(413)
    def file_too_large(_error):
        return "A imagem excede o limite de 3 MB.", 413

    with app.app_context():
        # Snapshot anterior às alterações estruturais da fundação multi-filial.
        backup_multi_branch_database()
        backup_service_catalog_database()
        migrate_legacy_database()
        db.create_all()
        apply_monthly_goals_migration()
        migrate_sale_responsible_schema()
        migrate_operational_schema()
        migrate_courtesy_schema()
        migrate_financial_ledger()
        migrate_payment_cycle_schema()
        migrate_commission_schema()
        apply_multi_branch_foundation()
        apply_finance_attribution_migration()
        apply_service_catalog_migration()
        apply_role_permissions()
        apply_monthly_goal_overrides_migration()
        apply_goal_dashboard_permissions_migration()
        apply_monthly_goal_service_totals_migration()
        apply_sales_workflow_migration()
        apply_data_integrity_migration()
        ensure_pending_etr_commission_notifications()
        # Índice parcial: CPF é opcional, mas não pode ser repetido quando informado.
        with db.engine.begin() as connection:
            connection.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_cpf_nonempty "
                "ON user(cpf) WHERE cpf IS NOT NULL AND cpf <> ''"
            ))

    return app


app = create_app()

if __name__ == "__main__":
    # Waitress atende celulares/tablets na mesma rede local com o computador servidor.
    # Para acessar de outros aparelhos, use o IPv4 deste computador e a porta 5000.
    from waitress import serve
    print("DragonServiceManeger disponível na porta 5000.")
    serve(app, host="0.0.0.0", port=5000)
